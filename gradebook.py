"""Independent assignments and evaluations, scoped to teacher, class and subject.

Existing course homework keeps its ID and grades. Its class/subject scope is
copied once, so deleting or moving a timetable lesson cannot delete a grade.
"""
from contextlib import closing
import json
from datetime import date

from flask import render_template, request

from planning import PlanningError
from planning_portal import _identity_scope
import subject_catalog
import grade_averages
import trainer_tools


def ensure_gradebook_schema(conn):
    # Serialize first-run ALTERs and the one-time scope copy across workers.
    # The caller owns commit/rollback, including when already in a transaction.
    if not conn.in_transaction:
        conn.execute('BEGIN IMMEDIATE')
    columns = {row['name'] for row in conn.execute('PRAGMA table_info(teaching_homework)')}
    for name, definition in [('kind', "TEXT NOT NULL DEFAULT 'homework'"),
                             ('evaluation_date', "TEXT NOT NULL DEFAULT ''"),
                             ('scope_migrated', 'INTEGER NOT NULL DEFAULT 0')]:
        if name not in columns:
            conn.execute('ALTER TABLE teaching_homework ADD COLUMN '+name+' '+definition)
    conn.execute('''CREATE TABLE IF NOT EXISTS teaching_homework_groups(
        homework_id TEXT NOT NULL,promotion_id TEXT NOT NULL,subject_id TEXT NOT NULL,
        PRIMARY KEY(homework_id,promotion_id,subject_id))''')
    conn.execute('CREATE INDEX IF NOT EXISTS teaching_homework_groups_promotion ON teaching_homework_groups(promotion_id,homework_id)')
    conn.execute('CREATE INDEX IF NOT EXISTS teaching_homework_trainer ON teaching_homework(trainer_id,evaluation_date)')
    for row in conn.execute('SELECT id FROM teaching_homework WHERE scope_migrated=0').fetchall():
        migrate_homework_scope(conn, row['id'])


def migrate_homework_scope(conn, homework_id):
    row = conn.execute('SELECT course_id,scope_migrated,due_date FROM teaching_homework WHERE id=?', (homework_id,)).fetchone()
    if not row or row['scope_migrated'] or not row['course_id']:
        return
    conn.execute('''INSERT OR IGNORE INTO teaching_homework_groups(homework_id,promotion_id,subject_id)
        SELECT ?,g.promotion_id,l.subject_id FROM planning_course_groups g
        JOIN planning_subject_catalog_links l ON l.planning_subject_id=g.subject_id WHERE g.course_id=?''',
        (homework_id, row['course_id']))
    course = conn.execute('SELECT date FROM planning_courses WHERE id=?', (row['course_id'],)).fetchone()
    conn.execute('UPDATE teaching_homework SET scope_migrated=1,evaluation_date=? WHERE id=?',
                 (course['date'] if course else row['due_date'], homework_id))


def teaching_rights(conn, trainer_id):
    """Match the actual annual allocations, never the whole diploma catalogue."""
    return [dict(row) for row in conn.execute("""
        SELECT DISTINCT l.subject_id AS id, cat.name, a.promotion_id, y.id AS period_id, y.start_date, y.end_date
        FROM planning_subjects a
        JOIN trainers t ON t.id=a.trainer_id AND t.active=1
        JOIN promotions p ON p.id=a.promotion_id AND p.active=1
        JOIN trainer_promotions tp ON tp.trainer_id=a.trainer_id AND tp.promotion_id=p.id
        JOIN planning_subject_catalog_links l ON l.planning_subject_id=a.id
        JOIN planning_subject_catalog cat ON cat.id=l.subject_id
        JOIN planning_subject_diplomas d ON d.subject_id=l.subject_id AND d.diploma_code=p.bts
        JOIN planning_subject_periods sp ON sp.subject_id=a.id
        JOIN planning_periods y ON y.id=sp.period_id AND y.promotion_id=p.id
        WHERE a.trainer_id=? AND y.start_date>=p.date_debut AND y.end_date<=p.date_fin
        ORDER BY cat.name, y.start_date""",(trainer_id,))]


def check_subjects(conn, trainer_id, groups, day, *, course=False, rights=None):
    """An assignment to a class or a substitute lesson alone does not grant grading rights."""
    if rights is None:
        rights = teaching_rights(conn, trainer_id)
    if not groups or not day:
        raise PlanningError('Aucune matière affectée à cette date.', status=403)
    for group in groups:
        sid, pid = group['subject_id'], group['promotion_id']
        if course:
            row = conn.execute("""SELECT l.subject_id FROM planning_subject_catalog_links l
                JOIN planning_subjects a ON a.id=l.planning_subject_id
                WHERE a.id=? AND a.trainer_id=? AND a.promotion_id=?""",(sid,trainer_id,pid)).fetchone()
            sid = row[0] if row else None
        if not any(r['id']==sid and r['promotion_id']==pid and r['start_date']<=day<=r['end_date']
                   for r in rights):
            raise PlanningError('Vous ne pouvez noter que vos matières pour cette promotion à la date choisie.', status=403)


def student_groups(conn, candidate_id):
    """Match the intake used for grading, including imported second-year classes."""
    from planning_portal import STUDENT_STATUSES
    from promotions import placement_year
    rows = conn.execute("""SELECT p.*,COALESCE(c.rentree_annee,2026) AS intake FROM candidats c
        JOIN student_promotions sp ON sp.candidate_id=c.id
        JOIN promotions p ON p.id=sp.promotion_id
        WHERE c.id=? AND p.active=1 AND upper(trim(c.bts))=p.bts
          AND lower(trim(c.statut)) IN (?,?,?)""", (candidate_id, *STUDENT_STATUSES))
    return [dict(row) for row in rows if row['intake'] == placement_year(row)]


def groups_for(conn, homework_id, role, identity_id):
    scope = student_groups(conn, identity_id) if role == 'student' else _identity_scope(conn, role, identity_id)['promotions']
    allowed = {p['id'] for p in scope}
    groups = []
    for row in conn.execute('''SELECT g.promotion_id,g.subject_id,p.nom,p.bts,s.name,d.data
        FROM teaching_homework_groups g JOIN promotions p ON p.id=g.promotion_id
        JOIN planning_subject_catalog s ON s.id=g.subject_id
        LEFT JOIN planning_subject_diplomas d ON d.subject_id=g.subject_id AND d.diploma_code=p.bts
        WHERE g.homework_id=? ORDER BY p.nom,s.name''', (homework_id,)):
        if row['promotion_id'] in allowed:
            group = dict(row)
            details = json.loads(group.pop('data') or '{}')
            rule = grade_averages.subject_rule(details, row['bts'], row['name'])
            group['subject_coefficient'] = None if rule['provisional'] else float(rule['coefficient'])
            if rule['shared_unit']:
                group['shared_unit'] = rule['shared_unit']
            groups.append(group)
    return groups


def access(conn, homework_id, role, identity_id):
    row = conn.execute('SELECT * FROM teaching_homework WHERE id=?', (homework_id,)).fetchone()
    if not row or (role == 'trainer' and row['trainer_id'] != identity_id) or (role == 'student' and not row['published']):
        raise PlanningError('Évaluation introuvable dans votre espace.', status=404)
    groups = groups_for(conn, homework_id, role, identity_id)
    if not groups:
        raise PlanningError('Évaluation introuvable dans votre espace.', status=404)
    if role=='trainer':
        # No partial edits on a shared assignment after any of its grants is revoked.
        count = conn.execute('SELECT COUNT(*) FROM teaching_homework_groups WHERE homework_id=?',(homework_id,)).fetchone()[0]
        if count != len(groups):
            raise PlanningError('Une affectation a changé. Contactez l’école.', status=403)
        check_subjects(conn,identity_id,groups,row['evaluation_date'])
    return dict(row, groups=groups, subject_name=' · '.join(dict.fromkeys(g['name'] for g in groups)),
                promotion_names=' · '.join(dict.fromkeys(g['nom'] for g in groups)))


def snapshot(conn, item, trainer_id, include_roster=False):
    """Grading data is for the assigned trainer. Students use their personal results."""
    import teaching as t
    students = t.roster(conn, item, grading=True)
    allowed = {s['id'] for s in students}
    item['grades'] = [dict(row) for row in conn.execute("""SELECT candidate_id,score,status,comment
        FROM teaching_grades WHERE homework_id=?""", (item['id'],)) if row['candidate_id'] in allowed]
    item['graded_count'] = sum(g['status'] == 'graded' for g in item['grades'])
    if include_roster:
        item['students'] = students
        item['draft'] = trainer_tools.read_draft(conn,trainer_id,trainer_tools.grade_scope(item),allowed)
    return item


def _student_work(conn, groups, cid):
    import report_cards
    from school_results import mark_url
    if not groups:
        return []
    terms = report_cards.semesters(conn, groups[0]) if len(groups) == 1 else []
    ids = [g['id'] for g in groups]
    rows = conn.execute(f"""SELECT DISTINCT h.id, h.evaluation_date, h.created_at,
        (a.status IN ('graded','absent','exempt') OR COALESCE(a.comment,'')<>'') AS has_result
        FROM teaching_homework h JOIN teaching_homework_groups g ON g.homework_id=h.id
        LEFT JOIN teaching_grades a ON a.homework_id=h.id AND a.candidate_id=?
        WHERE h.published=1 AND g.promotion_id IN ({','.join('?'*len(ids))})
        ORDER BY h.evaluation_date DESC,h.created_at DESC""", [cid, *ids]).fetchall()
    items = []
    for row in rows:
        try:
            item = access(conn, row['id'], 'student', cid)
        except PlanningError:
            continue
        if row['has_result']:
            item['result_url'] = mark_url(terms, item['id'], item['evaluation_date'] or item['due_date'])
        items.append(item)
    return items


def selection(conn, trainer_id, promotion_id, subject_id):
    if not isinstance(promotion_id, str) or not isinstance(subject_id, str):
        raise PlanningError('Choisissez une promotion et une matière.')
    promotions = _identity_scope(conn, 'trainer', trainer_id)['promotions']
    promotion = next((p for p in promotions if p['id'] == promotion_id), None)
    if not promotion:
        raise PlanningError('Promotion introuvable dans votre espace.', status=404)
    subject = subject_catalog.available(conn, subject_id, promotion['bts'])
    return dict(promotion_id=promotion_id, subject_id=subject_id, nom=promotion['nom'], bts=promotion['bts'], name=subject['name'])


def save(conn, trainer_id, data):
    import teaching as t
    homework_id = data.get('id')
    if homework_id is not None and not isinstance(homework_id, str):
        raise PlanningError('Évaluation invalide.')
    old = access(conn, homework_id, 'trainer', trainer_id) if homework_id else None
    # Existing scope is immutable, including shared classes inherited from a lesson.
    # This keeps historical grades attached to the right class and subject.
    groups = old['groups'] if old else [selection(conn, trainer_id, data.get('promotion_id'), data.get('subject_id'))]
    kind = data.get('kind', old['kind'] if old else 'homework')
    if kind not in ('homework', 'evaluation'):
        raise PlanningError('Choisissez Devoir ou Évaluation.')
    try:
        evaluation_date = date.fromisoformat(data.get('evaluation_date', '')).isoformat()
        if not '1900-01-01' <= evaluation_date <= '2200-12-31':
            raise ValueError()
    except (TypeError, ValueError):
        raise PlanningError('Choisissez une date valide pour le devoir ou l’évaluation.') from None
    check_subjects(conn, trainer_id, groups, evaluation_date)
    metadata = dict(data, due_date=evaluation_date if kind == 'evaluation' else data.get('due_date'))
    course = dict(id=old['course_id'] if old else '', date='1900-01-01', groups=groups, from_gradebook=True)
    homework_id = t.save_homework(conn, course, trainer_id, metadata)
    if not old:
        conn.executemany('INSERT INTO teaching_homework_groups VALUES(?,?,?)',
            [(homework_id, g['promotion_id'], g['subject_id']) for g in groups])
    conn.execute('UPDATE teaching_homework SET kind=?,evaluation_date=?,scope_migrated=1 WHERE id=?',
                 (kind, evaluation_date, homework_id))
    return homework_id


def register_gradebook(app, *, connect, person, guard, check_csrf, csrf, secure, result, payload):
    from trainer_reports import register_trainer_reports
    register_trainer_reports(app, connect=connect, person=person, guard=guard, check_csrf=check_csrf,
                             csrf=csrf, secure=secure, result=result, payload=payload)

    @app.get('/formateur/devoirs-notes')
    @app.get('/espace/devoirs-notes')
    @guard
    def gradebook_index():
        import teaching as t
        role = 'trainer' if request.path.startswith('/formateur') else 'student'
        who, identity_id = person(role)
        with closing(connect()) as conn:
            scope = _identity_scope(conn, role, identity_id) if role == 'trainer' else dict(promotions=student_groups(conn, identity_id))
            subjects = teaching_rights(conn,identity_id) if role=='trainer' else []
            if role=='trainer':
                eligible = {entry['promotion_id'] for entry in subjects}
                scope['promotions'] = [p for p in scope['promotions'] if p['id'] in eligible]
                rows = conn.execute("""SELECT id FROM teaching_homework WHERE trainer_id=?
                    ORDER BY evaluation_date DESC,created_at DESC""", (identity_id,)).fetchall()
                items = []
                drafts = trainer_tools.private_scopes(conn,identity_id)
                for row in rows:
                    try:
                        item = snapshot(conn, access(conn, row['id'], role, identity_id), identity_id)
                    except PlanningError:
                        continue
                    item['has_draft'] = trainer_tools.grade_scope(item) in drafts
                    items.append(item)
            else:
                items = _student_work(conn, scope['promotions'], identity_id)
            state = dict(role=role, items=items, promotions=scope['promotions'], subjects=subjects, today=t.now_paris().date().isoformat())
        return secure(app.make_response(render_template('gradebook.html', state=state, trainer=who,
            csrf_token=csrf(), title=('Devoirs et notes' if role == 'trainer' else 'Mes devoirs') + ' · Intégrale Academy')))

    @app.get('/formateur/devoirs-notes/<homework_id>/state')
    @guard
    def gradebook_state(homework_id):
        _, trainer_id = person('trainer')
        with closing(connect()) as conn:
            return result(dict(ok=True, item=snapshot(conn, access(conn, homework_id, 'trainer', trainer_id), trainer_id, True)))

    @app.post('/formateur/devoirs-notes/enregistrer')
    @guard
    def gradebook_save():
        import teaching as t
        _, trainer_id = person('trainer')
        check_csrf()
        data = payload()
        with closing(connect()) as conn:
            conn.execute('BEGIN IMMEDIATE')
            # Recheck the version-bound account and its permissions inside the transaction.
            t.assert_trainer_session(conn, trainer_id)
            homework_id = save(conn, trainer_id, data)
            item = snapshot(conn, access(conn, homework_id, 'trainer', trainer_id), trainer_id, True)
            conn.commit()
        return result(dict(ok=True, item=item))

    @app.post('/formateur/devoirs-notes/<homework_id>/brouillon')
    @app.post('/formateur/devoirs-notes/<homework_id>/notes')
    @guard
    def gradebook_grades(homework_id):
        import teaching as t
        _, trainer_id = person('trainer')
        check_csrf()
        data = payload()
        publish = data.get('publish', False)
        if type(publish) is not bool:
            raise PlanningError('Vérifiez le choix de publication.')
        with closing(connect()) as conn:
            conn.execute('BEGIN IMMEDIATE')
            t.assert_trainer_session(conn, trainer_id)
            item = access(conn, homework_id, 'trainer', trainer_id)
            if request.path.endswith('/brouillon'):
                revision=trainer_tools.grade_draft(conn,trainer_id,item,data)
                conn.commit()
                return result(dict(ok=True,revision=revision))
            trainer_tools.store_draft(conn,trainer_id,trainer_tools.grade_scope(item),data.get('revision',''),[])
            t.save_grades(conn, dict(id=item['course_id'], groups=item['groups']), trainer_id, dict(data, id=homework_id))
            if publish and not item['published']:
                conn.execute('UPDATE teaching_homework SET published=1 WHERE id=?', (homework_id,))
                t.audit(conn, item['course_id'], trainer_id, 'publish_grades', dict(id=homework_id))
            item = snapshot(conn, access(conn, homework_id, 'trainer', trainer_id), trainer_id, True)
            conn.commit()
        return result(dict(ok=True, item=item))
