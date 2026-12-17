"""Private editing, teaching reminders and requests for the BTS office."""
import json
import secrets
import time

from urllib.parse import urlencode
from collections import defaultdict

from planning import PlanningError, _has_table


def schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS trainer_work_in_progress(
        trainer_id TEXT NOT NULL, scope TEXT NOT NULL, revision TEXT NOT NULL,
        body TEXT NOT NULL, updated REAL NOT NULL, PRIMARY KEY(trainer_id,scope))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS teaching_concerns(
        id TEXT PRIMARY KEY, trainer_id TEXT NOT NULL, candidate_id TEXT NOT NULL,
        promotion_id TEXT NOT NULL, category TEXT NOT NULL, content TEXT NOT NULL,
        created TEXT NOT NULL, resolved TEXT)""")


def private_scopes(conn, tid):
    from trainer_access import admin_trainer_preview
    if admin_trainer_preview() or not _has_table(conn,'trainer_work_in_progress'):
        return set()
    return {r[0] for r in conn.execute('SELECT scope FROM trainer_work_in_progress WHERE trainer_id=?',(tid,))}


def read_draft(conn, tid, scope, roster):
    from trainer_access import admin_trainer_preview
    if admin_trainer_preview():
        return None
    row=conn.execute('SELECT * FROM trainer_work_in_progress WHERE trainer_id=? AND scope=?',(tid,scope)).fetchone()
    if not row:
        return None
    return dict(revision=row['revision'],rows=[r for r in json.loads(row['body']) if r['id'] in roster])


def store_draft(conn,tid,scope,revision,rows):
    previous=conn.execute('SELECT revision FROM trainer_work_in_progress WHERE trainer_id=? AND scope=?',(tid,scope)).fetchone()
    if (previous[0] if previous else '') != revision:
        raise PlanningError('Le brouillon a changé dans un autre onglet. Copiez votre saisie puis rechargez la page.',status=409)
    if not rows:
        conn.execute('DELETE FROM trainer_work_in_progress WHERE trainer_id=? AND scope=?',(tid,scope))
        return ''
    token=secrets.token_urlsafe(16)
    conn.execute("""INSERT INTO trainer_work_in_progress VALUES(?,?,?,?,?)
        ON CONFLICT(trainer_id,scope) DO UPDATE SET revision=excluded.revision,body=excluded.body,updated=excluded.updated""",
        (tid,scope,token,json.dumps(rows,ensure_ascii=False),time.time()))
    return token


def grade_scope(item):
    return json.dumps(['notes',item['id'],item['version']])


def grade_draft(conn,tid,item,data):
    import teaching
    teaching.check_version(data,item['version'])
    roster={r['id'] for r in teaching.roster(conn,item,grading=True)}
    rows=data.get('rows')
    if not isinstance(rows,list) or len(rows)>len(roster):
        raise PlanningError('Vérifiez la liste des étudiants.')
    seen=set()
    for r in rows:
        if (not isinstance(r,dict) or set(r)!={'id','status','score','comment'}
                or not isinstance(r['id'],str) or r['id'] not in roster or r['id'] in seen
                or r['status'] not in ('graded','absent','pending','exempt')
                or not isinstance(r['score'],str) or len(r['score'])>24
                or not isinstance(r['comment'],str) or len(r['comment'])>2000):
            raise PlanningError('Vérifiez la saisie et la liste des étudiants.')
        seen.add(r['id'])
    return store_draft(conn,tid,grade_scope(item),data.get('revision',''),rows)


def propose(app,conn,tid,scope,today,data):
    import report_cards
    import report_appreciations as ai
    import subject_references
    import teaching
    if data.get('consent') is not True:
        raise PlanningError('Confirmez l’envoi à OpenAI pour cette proposition.',status=403)
    cid=data.get('id')
    if not isinstance(cid,str):
        raise PlanningError('Choisissez un étudiant.')
    result=report_cards.build_report(conn,scope['promotion'],scope['term'],today,
        subject_id=scope['subject']['id'],candidate_id=cid)
    if not result['students']:
        raise PlanningError('Cet étudiant ne fait pas partie de votre classe.',status=403)
    student=result['students'][0]
    student['subjects'][0]['comment']=teaching.text_field(data.get('text',''),'vos indications',500)
    evidence=ai.source(student)
    if not evidence:
        raise PlanningError('Ajoutez quelques observations ou publiez une première note.',status=422)
    key=subject_references.api_key(app,conn)
    teaching.charge_ai_request(conn,tid)
    conn.commit()
    return ai.generate(key,evidence,subject=True)


def tasks(conn,tid,today):
    import gradebook
    import report_cards
    import teaching
    from school_results import default_term
    if not all(_has_table(conn,t) for t in ('planning_subject_periods','teaching_homework_groups','teaching_grades')):
        return [],[]
    appraisals,marks=[],[]
    groups={p['id']:dict(p) for p in conn.execute("""SELECT p.* FROM promotions p JOIN trainer_promotions a
        ON a.promotion_id=p.id WHERE a.trainer_id=? AND p.active=1""",(tid,))}
    has_comments=_has_table(conn,'report_card_comments')
    rights=gradebook.teaching_rights(conn,tid)
    names = {r['id']: r['name'] for r in rights}
    rosters = {}
    def members(pid):
        if pid not in rosters:
            rosters[pid]={s['id'] for s in teaching.roster(conn,{'groups':[{'promotion_id':pid}]},grading=True)}
        return rosters[pid]
    for pid,group in groups.items():
        term=default_term(report_cards.semesters(conn,group),today)
        if not term or not term.appraisals_open(today):
            continue
        roster=members(pid)
        if not roster:
            continue
        comments={r['candidate_id']:json.loads(r['subjects']) for r in conn.execute(
            'SELECT * FROM report_card_comments WHERE promotion_id=? AND year_start=? AND semester=?',
            (pid,term.year_start,term.number))} if has_comments else {}
        for right in rights:
            if right['period_id']!=term.period_id or right['promotion_id']!=pid:
                continue
            sid=right['id']
            missing=sum(not comments.get(cid,{}).get(sid,'').strip() for cid in roster)
            if missing:
                appraisals.append(dict(name=right['name'],group=group['nom'],missing=missing,total=len(roster),
                    url='/formateur/appreciations?'+urlencode(dict(promotion=pid,semestre=term.number,matiere=sid))))
    # Resolve class membership once per cohort. Reuse annual rights for every task,
    # including shared assignments for which the teacher must retain all grants.
    drafts = private_scopes(conn,tid)
    assignments, scopes, done = {}, defaultdict(list), defaultdict(set)
    for row in conn.execute("""SELECT h.id,h.version,h.evaluation_date,h.due_date,h.published,h.title,
            g.promotion_id,g.subject_id FROM teaching_homework h
            JOIN teaching_homework_groups g ON g.homework_id=h.id
            WHERE h.trainer_id=? ORDER BY h.due_date DESC,h.created_at DESC""",(tid,)):
        assignments[row['id']]=row
        scopes[row['id']].append(row)
    for row in conn.execute("""SELECT g.homework_id,g.candidate_id FROM teaching_grades g
            JOIN teaching_homework h ON h.id=g.homework_id WHERE h.trainer_id=? AND g.status!='pending'""",(tid,)):
        done[row[0]].add(row[1])
    for hid,item in assignments.items():
        draft=grade_scope(item) in drafts
        if not draft and item['due_date']>today:
            continue
        try:
            gradebook.check_subjects(conn,tid,scopes[hid],item['evaluation_date'],rights=rights)
        except PlanningError:
            continue
        pids={g['promotion_id'] for g in scopes[hid]}
        if not pids.issubset(groups):
            continue
        roster=set().union(*(members(pid) for pid in pids))
        if roster and (draft or roster-done[hid] or not item['published']):
            marks.append(dict(title=item['title'],subject=' · '.join(sorted({names[g['subject_id']] for g in scopes[hid]})),
                              group=' · '.join(sorted(groups[pid]['nom'] for pid in pids)),
                              missing=len(roster-done[hid]),id=hid,draft=draft))
    return marks,appraisals
