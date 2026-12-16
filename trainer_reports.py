"""One subject at a time in the trainer portal, backed by the school gradebook."""
from contextlib import closing
import json

from flask import flash, render_template, request, url_for

import gradebook
from planning import PlanningError
import report_cards as reports
import teaching


def _scope(conn, tid, today, write):
    pid, sid, semester = (request.args.get(field) for field in ('promotion', 'matiere', 'semestre'))
    if write and not (pid and sid and semester):
        raise PlanningError('Sélectionnez une promotion, un semestre et une matière.')
    rights = gradebook.teaching_rights(conn, tid)
    by_year = {}
    for right in rights:
        by_year.setdefault(right['period_id'], []).append(right)
    allowed = {r['promotion_id'] for r in rights}
    current = {r['promotion_id'] for r in rights if r['start_date'] <= today <= r['end_date']}
    promotions = [dict(p) for p in conn.execute('SELECT * FROM promotions WHERE active=1 ORDER BY nom')
                  if p['id'] in allowed]
    promotions.sort(key=lambda p: p['id'] not in current)
    if not promotions and not any((pid, sid, semester, request.args.get('evaluation'))):
        return None
    promo = next((p for p in promotions if pid is None or p['id'] == pid), None)
    if not promo:
        raise PlanningError('Cette promotion ne fait pas partie de vos affectations.', status=403)
    terms = [t for t in reports.semesters(conn, promo) if t.period_id in by_year]
    if semester is None and terms:
        term = next((t for t in terms if today <= t.end), terms[-1])
    else:
        term = next((t for t in terms if str(t.number) == semester), None)
    if not term:
        raise PlanningError('Vous n’enseignez pas dans cette promotion pour ce semestre.', status=403)
    subjects = by_year[term.period_id]
    subject = next((s for s in subjects if sid is None or s['id'] == sid), None)
    if not subject or subject['promotion_id'] != promo['id']:
        raise PlanningError('Cette matière ne vous est pas attribuée pour ce semestre.', status=403)
    same_subject = {r['period_id'] for r in rights
                    if r['promotion_id'] == promo['id'] and r['id'] == subject['id']}
    return dict(promotions=promotions, promotion=promo, terms=terms, term=term, same_subject=same_subject,
                subjects=subjects, subject=subject, start=max(term.start, subject['start_date']),
                end=min(term.end, subject['end_date']))


def _assessments(conn, tid, pid, sid, start, end):
    # Multi-class evaluations use the original editor with the complete roster.
    return [dict(row) for row in conn.execute("""
        SELECT h.id,h.evaluation_date,h.title,h.published,h.scale,h.coefficient,h.version
        FROM teaching_homework_groups g JOIN teaching_homework h ON h.id=g.homework_id
        WHERE h.trainer_id=? AND g.promotion_id=? AND g.subject_id=?
          AND h.evaluation_date BETWEEN ? AND ?
          AND (SELECT COUNT(*) FROM teaching_homework_groups a WHERE a.homework_id=h.id)=1
        ORDER BY h.evaluation_date DESC,h.created_at DESC""",(tid,pid,sid,start,end))]


def _write_comments(conn, tid, pid, term, sid, roster, changes):
    if not isinstance(changes, list) or len(changes) > len(roster):
        raise PlanningError('Vérifiez la liste des appréciations.')
    updated = set()
    for change in changes:
        cid = change.get('id') if isinstance(change, dict) else None
        if not isinstance(cid, str) or cid not in roster or cid in updated:
            raise PlanningError('La liste des étudiants a changé. Rechargez la page.', status=409)
        text = teaching.text_field(change.get('text'), 'l’appréciation du semestre', 500)
        if any(ord(c) < 32 and c not in '\r\n\t' for c in text):
            raise PlanningError('Vérifiez les caractères de l’appréciation.')
        key = (pid, term.year_start, term.number, cid)
        row = conn.execute("""SELECT subjects FROM report_card_comments WHERE promotion_id=?
            AND year_start=? AND semester=? AND candidate_id=?""", key).fetchone()
        subjects = json.loads(row['subjects']) if row else {}
        # Compare only this cell. A colleague can save another subject at the same time.
        original = subjects.get(sid, '').replace('\r\n', '\n').replace('\r', '\n')
        if change.get('initial') != original:
            raise PlanningError('Une appréciation a changé. Copiez votre texte puis rechargez la page.', status=409)
        subjects[sid] = text
        conn.execute("""INSERT INTO report_card_comments
            (promotion_id,year_start,semester,candidate_id,overall,subjects,version)
            VALUES(?,?,?,?,'',?,1) ON CONFLICT(promotion_id,year_start,semester,candidate_id)
            DO UPDATE SET subjects=excluded.subjects,version=version+1""", (*key,json.dumps(subjects)))
        updated.add(cid)
    if updated:
        teaching.audit(conn, '', tid, 'semester_comments', dict(promotion_id=pid, subject_id=sid,
            year_start=term.year_start, semester=term.number, candidates=sorted(updated)))
    return len(updated)


def _write_grades(conn, tid, pid, sid, start, end, selected, new, data):
    if not isinstance(data, dict) or type(data.get('publish')) is not bool:
        raise PlanningError('Vérifiez les notes et le choix de publication.')
    if new:
        day = data.get('evaluation_date')
        if not isinstance(day, str) or not start <= day <= end:
            raise PlanningError('Choisissez une date du semestre où vous enseignez cette matière.')
        hid = gradebook.save(conn, tid, dict(kind='evaluation', promotion_id=pid, subject_id=sid,
            version=0, title=data.get('title'), evaluation_date=day, scale=data.get('scale'),
            coefficient=data.get('coefficient'), published=False))
        version = 1
    else:
        hid, version = selected['id'], data.get('version')
    item = gradebook.access(conn, hid, 'trainer', tid)
    if len(item['groups']) != 1 or (item['groups'][0]['promotion_id'], item['groups'][0]['subject_id']) != (pid, sid):
        raise PlanningError('Cette évaluation ne correspond plus à la matière sélectionnée.', status=409)
    if not start <= item['evaluation_date'] <= end:
        raise PlanningError('La date ne correspond pas au semestre.')
    if item['published'] and not data['publish']:
        raise PlanningError('Ces notes sont déjà publiées. Rechargez la page.', status=409)
    teaching.save_grades(conn, dict(id=item['course_id'], groups=item['groups']), tid,
                         dict(id=hid, version=version, students=data.get('students')))
    if data['publish'] and not item['published']:
        conn.execute('UPDATE teaching_homework SET published=1 WHERE id=?', (hid,))
        teaching.audit(conn, item['course_id'], tid, 'publish_grades', dict(id=hid))
    return hid


def register_trainer_reports(app, *, connect, person, guard, check_csrf, csrf, secure, result, payload):
    @app.route('/formateur/devoirs-notes/bulletins', methods=['GET', 'POST'])
    @guard
    def trainer_reports():
        who, tid = person('trainer')
        write = request.method == 'POST'
        if write:
            check_csrf()
            data = payload()
        today = teaching.now_paris().date().isoformat()
        with closing(connect()) as conn:
            reports.ensure_schema(conn)
            conn.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            teaching.assert_trainer_session(conn, tid)
            scope = _scope(conn, tid, today, write)
            if not scope:
                return secure(app.make_response(render_template('trainer_reports.html', trainer=who,
                    title='Notes et appréciations · Intégrale Academy', scope=None)))
            pid, term, sid = scope['promotion']['id'], scope['term'], scope['subject']['id']
            args = dict(promotion=pid, semestre=term.number, matiere=sid)
            start, end = scope['start'], scope['end']
            assessments = _assessments(conn, tid, pid, sid, start, end)
            chosen = request.args.get('evaluation', '')
            new = chosen == 'nouvelle'
            selected = next((a for a in assessments if a['id']==chosen), None)
            if chosen and not (new or selected):
                raise PlanningError('Cette évaluation ne fait pas partie de votre sélection.', status=404)
            if write:
                if (data.get('debut'), data.get('fin')) != (term.start, term.end):
                    raise PlanningError('Les dates du semestre ont changé. Rechargez la page.', status=409)
                roster = {s['id'] for s in teaching.roster(conn, {'groups':[{'promotion_id':pid}]}, grading=True)}
                count = _write_comments(conn, tid, pid, term, sid, roster, data.get('appreciations'))
                messages = ['Appréciations du bulletin enregistrées.'] if count else []
                evaluation = data.get('evaluation')
                if evaluation is not None:
                    if not chosen or not roster:
                        raise PlanningError('Choisissez une évaluation et une classe avec des étudiants.')
                    hid = _write_grades(conn, tid, pid, sid, start, end, selected, new, evaluation)
                    if evaluation['publish']:
                        messages.insert(0, 'Notes publiées. Les moyennes ont été mises à jour.')
                    else:
                        args['evaluation'] = hid
                        messages.insert(0, 'Notes enregistrées en brouillon. Elles restent privées.')
                if not messages:
                    raise PlanningError('Aucune modification à enregistrer.')
                conn.commit()
                flash(' '.join(messages), 'success')
                return result(dict(ok=True, url=url_for('trainer_reports', **args)))

            report = reports.build_report(conn, scope['promotion'], term, today, subject_id=sid)
            marks = {}
            if selected:
                assignment = gradebook.access(conn, chosen, 'trainer', tid)
                marks = {g['candidate_id']:g for g in gradebook.snapshot(conn, assignment, 'trainer', tid)['grades']}
            students = []
            for student in report['students']:
                row = next((r for r in student['subjects'] if r['subject']['id']==sid), None)
                if not row:
                    raise PlanningError('Les matières ont changé. Rechargez la page.', status=409)
                # No overall appraisal or other subjects in the trainer template.
                students.append(dict(id=student['id'], name=student['name'], average=row['average'],
                    comment=row['comment'], marks=[g for g in row['grades'] if g['status']!='pending'],
                    mark=marks.get(student['id'], {})))
            completed = sum(bool(s['comment']) for s in students)
        return secure(app.make_response(render_template('trainer_reports.html', scope=scope, args=args,
            title='Notes et appréciations · Intégrale Academy', trainer=who, csrf_token=csrf(),
            students=students, assessments=assessments, selected=selected, new=new, chosen=chosen,
            subject_info=report['subjects'][0] if report['subjects'] else None,
            completed=completed, average=report['average'], default_day=min(max(today,start),end),
            number=reports.number, compact=reports.compact)))
