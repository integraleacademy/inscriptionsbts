"""Private live marks and explicitly approved, immutable semester reports."""
from contextlib import closing
from dataclasses import asdict, replace
import hashlib
import json
import unicodedata
from urllib.parse import quote

from flask import abort, redirect, render_template, request, url_for

import gradebook
from campus_rules import employer_records_start
from planning import _has_table


def schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS report_publications(
        promotion_id TEXT NOT NULL, year_start TEXT NOT NULL, semester INTEGER NOT NULL,
        candidate_id TEXT NOT NULL, issued TEXT NOT NULL, digest TEXT NOT NULL,
        snapshot TEXT NOT NULL, company_id TEXT,
        PRIMARY KEY(promotion_id, year_start, semester, candidate_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS report_publication_log(
        id INTEGER PRIMARY KEY, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        action TEXT NOT NULL, promotion_id TEXT NOT NULL, year_start TEXT NOT NULL,
        semester INTEGER NOT NULL, candidate_id TEXT NOT NULL, digest TEXT NOT NULL)""")


def scope(report):
    term = report['term']
    return report['promotion']['id'], term.year_start, term.number


def _snapshot(report, person):
    # Store only one student's approved copy. No database rows, class list or private AI prompts.
    head = {k:report[k] for k in ('program', 'average', 'excluded', 'provisional', 'shared_u4')}
    head['promotion'] = {k:report['promotion'][k] for k in ('id','bts','nom','date_debut','date_fin')}
    head['term'] = asdict(report['term'])
    person = {k:person[k] for k in ('id','name','eligible','average','count','overall','units','subjects')}
    return json.dumps([head,person], default=str, sort_keys=True, ensure_ascii=False, separators=(',',':'))


def _digest(obj):
    return hashlib.sha256(obj.encode()).hexdigest()


def review(conn, report, selected):
    key = scope(report)
    old = {r['candidate_id']:r for r in conn.execute(
        'SELECT candidate_id,issued,digest FROM report_publications WHERE promotion_id=? AND year_start=? AND semester=?',key)}
    companies = {}
    if _has_table(conn,'company_students'):
        companies = {r['candidate_id']:r for r in conn.execute("""SELECT s.*, c.name FROM company_students s
            JOIN companies c ON s.company_id=c.id AND c.active=1
            JOIN student_promotions p ON p.candidate_id=s.candidate_id
            WHERE p.promotion_id=? AND s.start_date<=? AND (s.end_date IS NULL OR s.end_date>=?)""",
            (key[0],report['today'],report['today']))}
    targets = [selected] if selected else report['students']
    publishable, withdrawn, check = [], [], []
    for person in targets:
        cid = person['id']
        previous = old.get(cid)
        person['issued'] = previous['issued'] if previous else None
        if previous:
            withdrawn.append((cid,previous['digest']))
        company = companies.get(cid)
        # An approved bulletin is indivisible. Do not share out-of-contract marks.
        if company and any(g['day'] < company['start_date'] or
                (company['end_date'] and g['day'] > company['end_date']) for g in person['grades']):
            company = None
        employer = company['company_id'] if company else None
        person['recipient'] = company['name'] if company else None
        data = _snapshot(report, person)
        digest = _digest(json.dumps([data,employer,person['recipient']],ensure_ascii=False))
        person['revised'] = bool(previous and previous['digest'] != digest)
        if person['eligible']:
            publishable.append((cid,digest,data,employer))
        check.append([cid,digest,previous['digest'] if previous else None])
    return dict(token=_digest(json.dumps([key,check])), entries=publishable, revoke=withdrawn,
                targets=targets, employers=sum(bool(p[3]) for p in publishable))


def publish(conn, report, selected, action):
    state = review(conn,report,selected)
    if request.form.get('validation') != 'oui' or request.form.get('empreinte') != state['token']:
        abort(409, 'La sélection a changé ou la validation manque. Actualisez puis vérifiez les bulletins.')
    key = scope(report)
    if action == 'publier':
        changes = state['entries']
        if not changes:
            abort(400)
        for cid, digest, snapshot, employer in changes:
            conn.execute("""INSERT INTO report_publications VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(promotion_id,year_start,semester,candidate_id) DO UPDATE SET
                issued=excluded.issued,digest=excluded.digest,snapshot=excluded.snapshot,company_id=excluded.company_id""",
                (*key,cid,report['today'],digest,snapshot,employer))
    else:
        changes = state['revoke']
        if not changes:
            abort(400)
        conn.executemany("""DELETE FROM report_publications
            WHERE promotion_id=? AND year_start=? AND semester=? AND candidate_id=?""",
            [(*key,cid) for cid,_ in changes])
    conn.executemany("""INSERT INTO report_publication_log(action,promotion_id,year_start,semester,candidate_id,digest)
                      VALUES(?,?,?,?,?,?)""", [(action,*key,item[0],item[1]) for item in changes])
    return ('Bulletins publiés' if action == 'publier' else 'Publications retirées') + f' ({len(changes)}).'


def _approved(conn, group, term, cid, grant, company_id):
    from report_cards import Term
    saved = conn.execute("""SELECT * FROM report_publications WHERE promotion_id=? AND year_start=?
                AND semester=? AND candidate_id=?""",(group['id'],term.year_start,term.number,cid)).fetchone()
    if not saved or (grant and saved['company_id'] != company_id):
        return None
    head, student = json.loads(saved['snapshot'])
    head.update(term=Term(**head['term']), today=saved['issued'], approved=True)
    if head['term'] != term or head['promotion']['bts'] != group['bts']:
        return None
    if grant:
        first,last = grant['start_date'],grant['end_date'] or '9999-12-31'
        if not first <= saved['issued'] <= last or any(not first<=g['day']<=last
                for row in student['subjects'] for g in row['grades']):
            return None
    # Original publications already include every mark inside its subject.
    # Rebuild the chronological view only from the signed-off snapshot.
    student['grades'] = sorted((g for row in student['subjects'] for g in row['grades']),
                               key=lambda g: (g['day'],g['title']))
    return dict(report=head, student=student, date=saved['issued'],
                comments={s['subject']['id']:s['comment'] for s in student['subjects']})


def default_term(terms,today):
    return next((t for t in terms if today <= t.end),terms[-1] if terms else None)


def mark_url(terms, homework_id, day):
    """Use the same evaluation date and semester boundaries as the averages."""
    term = next((part for part in terms if part.start <= day <= part.end), None)
    if term:
        return f'/espace/resultats?semestre={term.number}#note-' + quote(homework_id, safe='')


def _student_subjects(person, approved):
    """Show current marks independently of the signed semester documents."""
    comments = approved['comments'] if approved else {}
    rows = []
    for row in person['subjects']:
        marks = [g for g in row['grades'] if g['counted'] or g['status'] in ('absent', 'exempt') or g['comment']]
        if marks or comments.get(row['subject']['id']):
            rows.append(dict(row, grades=sorted(marks, key=lambda g: g['day'], reverse=True)))

    def subject_name(row):
        name = unicodedata.normalize('NFKD', row['subject']['name'].casefold())
        return ''.join(c for c in name if not unicodedata.combining(c))

    return sorted(rows, key=subject_name)


def personal(conn, cid, today, *, grant=None, company_id=None, student_portal=False):
    """Call after authentication. The company grant is always resolved by the server."""
    import report_cards as rc
    semester = request.args.get('semestre')
    document = request.args.get('document')
    if document is not None and (document not in ('releve.pdf','bulletin.pdf') or not semester):
        abort(400)
    if (grant is None) != (company_id is None):
        abort(404)
    start, end = '0001-01-01', '9999-12-31'
    if company_id is not None:
        if not grant or grant['id'] != cid:
            abort(404)
        start = employer_records_start(grant, today)
        if start is None:
            abort(404)
        end = grant['end_date'] or end
    include_history = student_portal or company_id is not None
    groups=gradebook.student_groups(conn,cid)
    if len(groups) != 1:
        if semester or document:
            abort(404)
        return None
    group=groups[0]
    terms=[t for t in rc.semesters(conn,group) if t.start <= end and t.end >= start]
    term = next((t for t in terms if str(t.number)==semester),None) if semester is not None else default_term(terms,today)
    if not term:
        if semester is not None or document:
            abort(404)
        return None
    if document == 'releve.pdf':
        # The transcript follows the published gradebook, within the same
        # academic window as the screen, even after bulletin withdrawal.
        period = replace(term, start=max(term.start, start), end=min(term.end, end))
        live = rc.build_report(conn, group, period, today, candidate_id=cid, include_history=include_history)
        if len(live['students']) != 1 or not live['students'][0]['eligible']:
            abort(404)
        student = live['students'][0]
        student['grades'] = [g for g in student['grades']
                             if g['counted'] or g['status'] in ('absent', 'exempt')]
        return rc._download(live, student, document)
    approved = _approved(conn,group,term,cid,grant,company_id)
    if document == 'bulletin.pdf':
        if not approved:
            abort(404)
        return rc._download(approved['report'],approved['student'],document)
    trend=[]
    for part in terms:
        period=replace(part,start=max(part.start,start),end=min(part.end,end))
        data=rc.build_report(conn,group,period,today,candidate_id=cid,include_history=include_history)
        if len(data['students'])!=1:
            abort(404)
        student=data['students'][0]
        if part==term:
            current,person=data,student
        trend.append(dict(term=part,average=student['average'],count=student['count']))
    return dict(report=current, person=person, term=term, trend=trend, approved=approved,
                subjects=person['subjects'] if grant else _student_subjects(person, approved),
                clipped=term!=current['term'], number=rc.number,
                before_contract=bool(grant and current['term'].start < grant['start_date']),
                has_detail=person['eligible'] or any(g['comment'] for g in person['grades']))


def register_student_results(app,db_connect):
    from candidate_access import get_authenticated_student
    import report_cards as rc

    @app.get('/espace/resultats')
    def student_results():
        who=get_authenticated_student(app,db_connect)
        if not who:
            return redirect('/espace/connexion')
        if set(request.args)-{'semestre','document'} or any(len(v)!=1 for _,v in request.args.lists()):
            abort(400)
        with closing(db_connect()) as conn:
            rc.ensure_schema(conn)
            conn.execute('BEGIN')
            results=personal(conn,who['candidate_id'],rc.teaching.now_paris().date().isoformat(),
                             student_portal=True)
            if request.args.get('document'):
                return results
        return render_template('student_results.html',title='Mes résultats · Intégrale Academy',
                               results=results,results_url=url_for('student_results'))
