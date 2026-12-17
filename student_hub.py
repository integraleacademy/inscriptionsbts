"""Private home view. Each query follows the same grants as the linked page."""
import campus_rules
import grade_averages
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from hmac import compare_digest
import json
import re
from urllib.parse import quote

from flask import abort, current_app, g, jsonify, request, session
import requests

import candidate_calendly
import planning_portal as portal
from candidate_access import get_authenticated_student
from planning import _has_table
from student_card_copies import card_reference
from student_course_details import promotion_room
from student_calendar import student_calendar
from student_documents import enrollment_message
from student_wallet import current_signer
from student_workspace import student_events

PARIS = portal.PARIS
CALENDLY = 'https://calendly.com/aurelie-integraleacademy/bts'
OFFERS = 'https://labonnealternance.apprentissage.beta.gouv.fr/recherche'
HOMEWORK = '/espace/devoirs-notes'
PLANNING = '/espace/planning'
ACTIONS = {'missing', 'unjustified', 'needs_info', 'rejected'}


def date_fr(value):
    try:
        return date.fromisoformat(value).strftime('%d/%m/%Y')
    except (TypeError, ValueError):
        return ''


def stamp(value):
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value, PARIS).date().isoformat()
        d = datetime.fromisoformat(value)
        return (d.astimezone(PARIS) if d.tzinfo else d).date().isoformat()
    except (ValueError, TypeError, OSError, OverflowError):
        return ''


def key(*parts):
    return sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:32]


def _range(group, today):
    if not group:
        return None
    try:
        start, end = [date.fromisoformat(group[k]) for k in ('date_debut','date_fin')]
    except (TypeError, ValueError):
        return None
    if end <= start:
        return None
    return max(0, min(100, round(100 * (today-start).days / (end-start).days)))


def _lessons(conn, groups, cid, first_day):
    if not groups:
        return []
    tables = all(_has_table(conn, name) for name in ('teaching_attendance', 'teaching_rollcalls'))
    attendance = 'a.status,r.completed_at' if tables else 'NULL status,NULL completed_at'
    joins = '''LEFT JOIN teaching_attendance a ON a.course_id=c.id AND a.candidate_id=?
               LEFT JOIN teaching_rollcalls r ON r.course_id=c.id''' if tables else ''
    ids = [g['id'] for g in groups]
    return conn.execute(f'''SELECT DISTINCT c.id,c.kind,c.date,c.start_min,c.end_min,c.title,
        c.room_id,rm.name AS room,c.updated_at,{attendance}
        FROM planning_courses c JOIN planning_course_groups cg ON cg.course_id=c.id
        LEFT JOIN planning_rooms rm ON rm.id=c.room_id {joins}
        WHERE cg.promotion_id IN ({','.join('?'*len(ids))}) AND c.date>=? ORDER BY c.date,c.start_min,c.id''',
        ([cid] if tables else []) + ids + [first_day]).fetchall()


def _progress(lessons, events, now):
    """Only ended lessons with a validated roll call count. Merge overlapping corrections."""
    today = now.date().isoformat()
    done = total = 0
    by_day = {}
    for event in events:
        by_day.setdefault(event['date'], []).append((event['start_min'], event['end_min']))
    for item in lessons:
        if (not campus_rules.tracked(item['date']) or item['kind'] != 'course' or not item['completed_at'] or not item['status']
                or (item['date'], item['end_min']) > (today, now.hour*60 + now.minute)):
            continue
        start, end = item['start_min'], item['end_min']
        missed = 0
        cursor = start
        for a,b in sorted(by_day.get(item['date'], ())):
            missed += max(0, min(end,b) - max(cursor,a))
            cursor = max(cursor,b)
        if item['status'] != 'present' and not missed:
            # A correction removed the entry. No evidence of actual presence remains.
            continue
        done += end - start - missed
        total += end - start
    return dict(minutes=done, recorded=total, percent=round(100*done/total,1) if total else None)


def _assignments(conn, groups, cid):
    if not groups or not _has_table(conn, 'teaching_homework_groups'):
        return []
    ids = [g['id'] for g in groups]
    return conn.execute(f'''SELECT h.id,h.kind,h.title,CASE WHEN h.kind='evaluation' AND h.evaluation_date<>'' THEN h.evaluation_date ELSE h.due_date END AS due_date,h.scale,h.coefficient,
        h.updated_at,h.version,a.score,a.status,a.updated_at AS graded_at,g.subject_id,COALESCE(NULLIF(h.evaluation_date,''),h.due_date) AS mark_day,s.name AS subject
        FROM teaching_homework h LEFT JOIN teaching_grades a ON a.homework_id=h.id AND a.candidate_id=?
        JOIN teaching_homework_groups g ON g.homework_id=h.id
        JOIN planning_subject_catalog s ON s.id=g.subject_id
        WHERE h.published=1 AND g.promotion_id IN ({','.join('?'*len(ids))})
        ORDER BY h.due_date,h.id''', [cid,*ids]).fetchall()


def _contract(conn, row, today):
    from opco_contracts import records_by_student
    current = []
    for item in records_by_student(conn,[row]).get(row['id'],[]):
        begin, end = item.get('contract_start'), item.get('contract_end')
        if (item.get('state') in ('accepted','completed') and not item.get('read_warning')
                and not item.get('contract_break_date') and date_fr(begin) and date_fr(end)
                and begin <= end and end >= today):
            current.append(dict(name=item.get('employer_name'), start=date_fr(begin), end=date_fr(end)))
    return current[0] if len(current)==1 else None


def _messages(conn, cid):
    if 'candidate_id' not in {r[1] for r in conn.execute('PRAGMA table_info(school_message_recipients)')}:
        return []
    return conn.execute("""SELECT m.id,m.channel,m.subject,m.body,r.updated_at FROM school_message_recipients r
        JOIN school_messages m ON m.id=r.message_id WHERE r.kind='Étudiant'
        AND r.candidate_id=? AND r.status='sent' ORDER BY r.updated_at DESC LIMIT 10""", (cid,)).fetchall()


def _schedule_updates(conn, cid, groups, lessons, now, persist):
    """Remember dates and fingerprints only. Reset on a group change, ignore elapsed days."""
    today = now.date().isoformat()
    scope = key(sorted(g['id'] for g in groups))
    current = {l['id']:[l['date'],key(l['date'],l['start_min'],l['end_min'],l['room_id'],l['room'])]
               for l in lessons if l['date']>=today}
    old, changes = None, []
    if _has_table(conn,'student_schedule_watch'):
        row = conn.execute('SELECT scope,snapshot,changes FROM student_schedule_watch WHERE cid=?',(cid,)).fetchone()
        if row and row['scope']==scope:
            old = json.loads(row['snapshot'])
            changes = [c for c in json.loads(row['changes']) if c['day']>=today]
    if old is not None and current != old:
        affected = {k for k in old.keys()|current.keys()
                    if current.get(k)!=old.get(k) and (k in current or old[k][0]>=today)}
        for day in sorted({(current.get(k) or old[k])[0] for k in affected}):
            changes = [c for c in changes if c['day']!=day]
            changes.append(dict(day=day, at=now.isoformat(), version=key(day,now.isoformat())))
    if persist and old!=current:
        conn.execute('''CREATE TABLE IF NOT EXISTS student_schedule_watch(
            cid TEXT PRIMARY KEY,scope TEXT NOT NULL,snapshot TEXT NOT NULL,changes TEXT NOT NULL)''')
        conn.execute('INSERT OR REPLACE INTO student_schedule_watch VALUES(?,?,?,?)',
                     (cid,scope,json.dumps(current),json.dumps(changes[-15:])))
    return changes[-15:]


def overview(conn, row, events, now=None, *, sync=False, details=False):
    now = now or portal._now_paris()
    cid = row['id']
    today = now.date().isoformat()
    since = (now.date()-timedelta(days=30)).isoformat()
    groups = portal.student_planning_promotions(conn,cid)
    lessons = _lessons(conn,groups,cid,'' if details else today)
    alerts, tasks, exams = [], [], []
    def notice(kind, ref, when, title, detail, href):
        if not when or when>=since:
            alerts.append(dict(id=key(kind,ref),title=title,detail=detail,href=href,when=when or today))
    for e in events:
        if not campus_rules.tracked(today) or not campus_rules.tracked(e['date']) or e['state'] not in ACTIONS:
            continue
        typ = 'absence' if e['kind']=='absence' else 'retard'
        action = 'Compléter mon justificatif' if e['state'] in ('needs_info','rejected') else 'Justifier mon '+typ
        href = '/espace/absences/'+quote(e['id'],safe='')
        detail = ('Retard' if typ=='retard' else 'Absence')+' du '+e['date_label']+' · '+e['start']+' – '+e['end']
        tasks.append(dict(title=action, detail=detail, href=href, icon='clock'))
        notice('attendance',(e['id'],e['state'],e['version']),stamp(e['updated_at']) or e['date'],action,detail,href)

    graded = 0
    from gradebook import student_groups
    school_groups = student_groups(conn,cid)
    assignments = _assignments(conn,school_groups,cid)
    from report_cards import semesters
    from school_results import default_term, mark_url
    terms = semesters(conn, school_groups[0]) if len(school_groups)==1 else []
    term = default_term(terms,today)
    current_marks = [a for a in assignments if term and term.start <= a['mark_day'] <= term.end]
    for hw in assignments:
        description = hw['subject'] + ' · ' + hw['title']
        if grade_averages.counted(hw):
            graded += int(bool(term and term.start <= hw['mark_day'] <= term.end))
            href = mark_url(terms, hw['id'], hw['mark_day']) or '/espace/resultats'
            notice('grade',(hw['id'],hw['graded_at'],hw['score']),stamp(hw['graded_at']),'Note publiée',description,href)
        elif hw['due_date']>=today and hw['status'] not in ('exempt','absent'):
            href = HOMEWORK+'#travail-'+quote(hw['id'],safe='')
            is_eval = hw['kind']=='evaluation'
            due = ('Évaluation le ' if is_eval else 'À rendre le ')+date_fr(hw['due_date'])
            tasks.append(dict(title=hw['title'],detail=hw['subject']+' · '+due,href=href,icon='book'))
            notice('homework',(hw['id'],hw['version']),stamp(hw['updated_at']),
                   'Évaluation programmée' if is_eval else 'Devoir publié',description+' · '+due,href)

    if groups and _has_table(conn,'teaching_documents'):
        ids = [g['id'] for g in groups]
        docs = conn.execute(f'''SELECT DISTINCT d.id,d.filename,d.course_id,d.created_at FROM teaching_documents d
            JOIN planning_course_groups g ON g.course_id=d.course_id JOIN planning_courses c ON c.id=d.course_id
            JOIN planning_subjects s ON s.id=g.subject_id
            WHERE g.promotion_id IN ({','.join('?'*len(ids))}) ORDER BY d.created_at DESC LIMIT 15''', ids)
        for doc in docs:
            notice('support',doc['id'],stamp(doc['created_at']),'Nouveau support de cours',doc['filename'],
                   '/espace/cours/'+quote(doc['course_id'],safe='')+'#documents')
    messages = []
    for msg in _messages(conn,cid):
        if stamp(msg['updated_at'])>=since:
            messages.append(dict(day=date_fr(stamp(msg['updated_at'])),subject=msg['subject'],body=msg['body']))
        sms = msg['channel']=='sms'
        notice('message',msg['id'],stamp(msg['updated_at']),'SMS de l’école' if sms else 'E-mail de l’école',
               msg['subject'] or ('Consulte tes SMS' if sms else 'Consulte ta messagerie'),
               '/espace/mon-dossier#messages')
    if row.get('commentaires'):
        notice('comment',row['commentaires'],None,'Message de l’équipe','Lire le message','/espace/mon-dossier#messages')
    for c in _schedule_updates(conn,cid,groups,lessons,now,sync):
        notice('planning',c['version'],stamp(c['at']),'Planning modifié',
               'Vérifie la journée du '+date_fr(c['day']),PLANNING+'?date='+c['day'])
    alerts.sort(key=lambda i:i['when'],reverse=True)
    alerts = alerts[:40]
    seen = set()
    if _has_table(conn,'student_alert_reads'):
        seen = {r[0] for r in conn.execute('SELECT token FROM student_alert_reads WHERE cid=?',(cid,))}
    for item in alerts:
        item['unread'] = item['id'] not in seen
    result = dict(tracking_open=campus_rules.tracked(today), alerts=alerts, tasks=tasks, unread=sum(a['unread'] for a in alerts))
    if not details:
        return result
    # Keep historical grades out of the task list, push notices and live roll calls.
    import school_history
    record = school_history.student_record(conn,cid,school_groups)
    if record:
        summary = school_history.student_attendance(record)
        result['attendance_history'] = summary['figures']
        if term:
            marks = [n for n in record['grades'] if term.start <= n['day'] <= term.end]
            current_marks.extend(marks)
            graded += sum(grade_averages.counted(n) for n in marks)
    for l in lessons:
        if (l['date']>=today and re.search(r'\b(?:examens?|épreuves?|ccf)\b',l['title'] or '',re.I)
                and not re.search(r'\b(?:préparation|révision[s]?|annul[ée])',l['title'],re.I)):
            exams.append(dict(title=l['title'], day=l['date'], days=(date.fromisoformat(l['date'])-now.date()).days))
    group = groups[0] if len(groups)==1 else None
    available = not enrollment_message(row)
    has_card = available and (bool(getattr(g,'campus_test_time',None)) or bool(row.get('fichiers_photo') and row['fichiers_photo'] not in ('[]','null'))
        or _has_table(conn,'student_card_copies') and bool(conn.execute('SELECT 1 FROM student_card_copies WHERE candidate_id=?',(cid,)).fetchone()))
    try:
        wallet = has_card and _has_table(conn,'student_wallet_signing') and bool(current_signer(conn,current_app.secret_key))
    except (ValueError,OSError):
        wallet = False
    calendar = student_calendar(conn,cid) if available and group else None
    room = promotion_room(group,today) if row.get('mode')=='distanciel' else None
    result.update(zoom=room,progress=_progress(lessons,[e for e in events if e['candidate_id']==cid],now),
                  average=grade_averages.cumulative(conn, row['bts'], current_marks), graded=graded, semester=term.number if term else None,
                  percent=_range(group,now.date()), group=group, exams=exams[:3],
                  documents=available, card=card_reference(cid) if has_card else '', wallet=wallet,
                  calendar=calendar, messages=messages, contract=_contract(conn,row,today), offers=OFFERS, calendly=CALENDLY)
    return result


def decorate_week(schedule):
    """Attach Paris instants to browser clocks, including daylight-saving changes."""
    for day in schedule['week']:
        day['weekday'],day['number'] = day['short_label'].split(' ',1)
        for lesson in day['courses']:
            midnight = datetime.combine(date.fromisoformat(day['date']),time.min,PARIS)
            for field in ('start','end'):
                hour,minute = map(int,lesson[field].split(':'))
                lesson[field+'_at'] = (midnight+timedelta(hours=hour,minutes=minute)).isoformat()
    first, last = (date.fromisoformat(d['date']) for d in (schedule['week'][0],schedule['week'][-1]))
    a,b = (portal._MONTHS[d.month-1] for d in (first,last))
    schedule['week_title'] = f'{first.day}' + (' '+a if a!=b else '') + f' – {last.day} {b}'


def authenticated(app, db):
    who = get_authenticated_student(app,db)
    if not who or request.args:
        abort(403)
    if request.method=='POST':
        token = session.get('_candidate_access_csrf','')
        supplied = request.headers.get('X-CSRF-Token','')
        if (getattr(g,'student_preview',None) or not request.is_json or not token
                or not supplied.isascii() or not compare_digest(supplied,token)):
            abort(403)
        if not request.content_length or request.content_length>8192:
            abort(400)
    return who


def register_student_hub(app, db):
    app.jinja_env.filters['hub_date'] = date_fr

    @app.after_request
    def hub_private(response):
        if request.path.startswith('/espace/tableau/'):
            response.headers.update({'Cache-Control':'private, no-store','Referrer-Policy':'no-referrer',
                                     'X-Content-Type-Options':'nosniff'})
            response.vary.add('Cookie')
        return response

    @app.route('/espace/tableau/alertes',methods=['GET','POST'])
    def student_news():
        who = authenticated(app,db)
        cid = who['candidate_id']
        sync = request.method=='POST'
        data = request.get_json(silent=True) if sync else {}
        if not isinstance(data,dict) or set(data)-{'read'} or not isinstance(data.get('read',[]),list):
            abort(400)
        with closing(db()) as conn:
            if sync:
                conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT id,commentaires FROM candidats WHERE id=?',(cid,)).fetchone()
            if not row:
                abort(403)
            events = student_events(conn,who) if _has_table(conn,'absence_request_events') else []
            info = overview(conn,dict(row),events,portal._now_paris(),sync=sync)
            alerts = info['alerts']
            if data.get('read'):
                conn.execute('''CREATE TABLE IF NOT EXISTS student_alert_reads(
                    cid TEXT NOT NULL,token TEXT NOT NULL,PRIMARY KEY(cid,token))''')
                conn.execute('DELETE FROM student_alert_reads WHERE cid=?',(cid,))
                for item in alerts:
                    if not item['unread'] or item['id'] in data['read']:
                        item['unread']=False
                        conn.execute('INSERT INTO student_alert_reads VALUES(?,?)',(cid,item['id']))
            conn.commit()
        return jsonify(alerts=alerts,tasks=info['tasks'])

    @app.get('/espace/tableau/rendez-vous')
    def student_appointment():
        who = authenticated(app,db)
        with closing(db()) as conn:
            row = conn.execute('SELECT nom,prenom,email,tel FROM candidats WHERE id=?',(who['candidate_id'],)).fetchone()
        if not row:
            abort(403)
        try:
            response = candidate_calendly.lookup([row])
            event = candidate_calendly.present(response['results'][0],response['coverage'],datetime.now(timezone.utc),False)
            # Never expose other hosts, historical answers, names or ambiguous matches.
            if response.get('host_scope')!='aurelie' or event['verify'] or event['incomplete'] or response['coverage']=='offline':
                return jsonify(state='unavailable')
            if event['state'] in ('upcoming','current'):
                return jsonify(state=event['state'],date=event['date'])
            return jsonify(state='checking' if event['checking'] else 'none')
        except (requests.RequestException,ValueError,KeyError,IndexError,TypeError,OverflowError):
            return jsonify(state='unavailable')
