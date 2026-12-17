"""Semester appraisals for the assigned subject, with read-only published grades."""
from contextlib import closing
import json

from flask import flash, redirect, render_template, request, url_for

import gradebook
from planning import PlanningError
import report_cards as reports
import teaching
import trainer_tools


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
    if not promotions and not any((pid, sid, semester)):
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
                subjects=subjects, subject=subject)


def _write_comments(conn, tid, pid, term, sid, roster, changes, *, draft=False):
    if not isinstance(changes, list) or len(changes) > len(roster):
        raise PlanningError('Vérifiez la liste des appréciations.')
    updated = set()
    for change in changes:
        if not isinstance(change, dict) or set(change) != {'id', 'text', 'initial'}:
            raise PlanningError('Vérifiez la liste des appréciations.')
        cid = change['id']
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
        updated.add(cid)
        if draft:
            continue
        subjects[sid] = text
        conn.execute("""INSERT INTO report_card_comments
            (promotion_id,year_start,semester,candidate_id,overall,subjects,version)
            VALUES(?,?,?,?,'',?,1) ON CONFLICT(promotion_id,year_start,semester,candidate_id)
            DO UPDATE SET subjects=excluded.subjects,version=version+1""", (*key,json.dumps(subjects)))
    if updated and not draft:
        teaching.audit(conn, '', tid, 'semester_comments', dict(promotion_id=pid, subject_id=sid,
            year_start=term.year_start, semester=term.number, candidates=sorted(updated)))
    return len(updated)


def register_trainer_reports(app, *, connect, person, guard, check_csrf, csrf, secure, result, payload):
    @app.get('/formateur/devoirs-notes/bulletins')
    @guard
    def legacy_trainer_reports():
        person('trainer')
        if request.args.get('evaluation'):
            return secure(redirect('/formateur/devoirs-notes'))
        filters = {k: request.args.get(k) for k in ('promotion', 'semestre', 'matiere')}
        return secure(redirect(url_for('trainer_reports', **filters)))

    @app.post('/formateur/appreciations/proposer')
    @app.post('/formateur/appreciations/brouillon')
    @app.route('/formateur/appreciations', methods=['GET', 'POST'])
    @guard
    def trainer_reports():
        who, tid = person('trainer')
        write = request.method == 'POST'
        if write:
            check_csrf()
            data = payload()
            allowed = {'id','text','consent'} if request.path.endswith('/proposer') else {'appreciations','revision'}
            if 'evaluation' in request.args or set(data) - {'debut', 'fin'} - allowed:
                raise PlanningError('Saisissez les notes dans « Devoirs et notes ».')
        today = teaching.now_paris().date().isoformat()
        with closing(connect()) as conn:
            reports.ensure_schema(conn)
            conn.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            teaching.assert_trainer_session(conn, tid)
            scope = _scope(conn, tid, today, write)
            if not scope:
                return secure(app.make_response(render_template('trainer_reports.html', trainer=who,
                    title='Appréciations du semestre · Intégrale Academy', scope=None)))
            pid, term, sid = scope['promotion']['id'], scope['term'], scope['subject']['id']
            args = dict(promotion=pid, semestre=term.number, matiere=sid)
            draft_key = json.dumps(['appreciations',pid,term.start,term.end,term.number,sid])
            if write:
                if (data.get('debut'), data.get('fin')) != (term.start, term.end):
                    raise PlanningError('Les dates du semestre ont changé. Rechargez la page.', status=409)
                if not term.appraisals_open(today):
                    raise PlanningError('Les appréciations sont ouvertes du '+term.appraisal_start[8:]+'/'+term.appraisal_start[5:7]+'/'+term.appraisal_start[:4]+' au '+term.end[8:]+'/'+term.end[5:7]+'/'+term.end[:4]+'.',status=403)
                roster = {s['id'] for s in teaching.roster(conn, {'groups':[{'promotion_id':pid}]}, grading=True)}
                if request.path.endswith('/proposer'):
                    return result(dict(ok=True,text=trainer_tools.propose(app,conn,tid,scope,today,data)))
                draft = request.path.endswith('/brouillon')
                count = _write_comments(conn, tid, pid, term, sid, roster, data.get('appreciations'),draft=draft)
                revision=trainer_tools.store_draft(conn,tid,draft_key,data.get('revision',''),data['appreciations'] if draft else [])
                if draft:
                    conn.commit()
                    return result(dict(ok=True,revision=revision))
                if not count:
                    raise PlanningError('Aucune modification à enregistrer.')
                conn.commit()
                flash('Appréciations du bulletin enregistrées.', 'success')
                return result(dict(ok=True, url=url_for('trainer_reports', **args)))

            report = reports.build_report(conn, scope['promotion'], term, today, subject_id=sid)
            students = []
            for student in report['students']:
                row = next((r for r in student['subjects'] if r['subject']['id']==sid), None)
                if not row:
                    raise PlanningError('Les matières ont changé. Rechargez la page.', status=409)
                # No overall appraisal or other subjects in the trainer template.
                students.append(dict(id=student['id'], name=student['name'], average=row['average'],
                    comment=row['comment'], marks=[g for g in row['grades'] if g['status']!='pending']))
            draft = trainer_tools.read_draft(conn,tid,draft_key,{s['id'] for s in students})
            completed = sum(bool(s['comment']) for s in students)
        return secure(app.make_response(render_template('trainer_reports.html', scope=scope, args=args,
            title='Appréciations du semestre · Intégrale Academy', trainer=who, csrf_token=csrf(),
            students=students, draft=draft, today=today,
            subject_info=report['subjects'][0] if report['subjects'] else None,
            completed=completed, average=report['average'], number=reports.number)))
