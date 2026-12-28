"""One-time, silent handover of the 2026 school records before call tracking opens.

Active students see their own history and linked employers see only the
covered period. Reading never generates homework, alerts or evidence requests.
"""
from collections import Counter
from contextlib import closing
from datetime import date, datetime
from hashlib import sha256
import json
import re
import sqlite3
import unicodedata
import uuid

from flask import abort, g, make_response, redirect, render_template, request, session, url_for
from candidate_creation import insert_candidate
from promotions import assign_candidate_promotion, placement_year
from campus_rules import TRACKING_START, employer_records_start
from person_names import person_name, trainer_label
from attendance_metrics import duration, totals as attendance_totals

START = '2026-09-01'
KINDS = {'A': 'Absence', 'R': 'Retard', 'D': 'Départ anticipé'}
ACTIONS = {'keep':'Déjà inscrit', 'confirm':'Inscription à confirmer', 'create':'Dossier à créer',
           'archive':'Annulation conservée', 'transfer':'Changement de promotion'}


class Conflict(Exception):
    pass


def check(ok, msg):
    if not ok:
        raise Conflict(msg)


def norm(value):
    return re.sub('[^0-9a-z]', '', unicodedata.normalize('NFKD', value.casefold().replace('œ', 'oe')))


def exists(conn):
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='school_history'").fetchone())


def schema(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS school_history (
        candidate_id TEXT PRIMARY KEY, source_id TEXT UNIQUE NOT NULL, class_code TEXT NOT NULL,
        promotion_id TEXT, action TEXT NOT NULL, outside INTEGER NOT NULL,
        asof TEXT NOT NULL, data TEXT NOT NULL, imported_at TEXT NOT NULL)''')


def check_events(r, asof, tag):
    minutes = [0]*5
    seen = set()
    for kind, a, b, duration, justified in r['events']:
        start, end = [datetime.strptime(t, '%Y-%m-%d %H:%M') for t in (a,b)]
        check(START <= a[:10] <= b[:10] <= asof and start < end and kind in KINDS
              and type(duration) is int and 0 < duration <= (end-start).total_seconds()/60
              and justified in (0,1), tag + 'horaire ou durée incohérente')
        check((kind,a,b) not in seen, tag + 'événement déjà présent')
        seen.add((kind,a,b))
        minutes['ARD'.index(kind)] += duration
        minutes[3 if justified else 4] += duration
    check(minutes == r['totals'], tag + 'les durées par type ou par justification divergent')


def resolve_classes(conn, rows):
    groups = {}
    promos = [dict(p) for p in conn.execute('SELECT * FROM promotions WHERE active=1')]
    for group in sorted({r['group'] for r in rows}):
        check(re.fullmatch(r'(MOS|CI|PI|MCO)[12]', group), 'Classe non reconnue')
        candidates = [p for p in promos if p['bts']==group[:-1] and placement_year(p)==2027-int(group[-1])
                      and (norm(p['nom']).startswith('bts'+group.lower()) or
                           (p['niveau']==int(group[-1]) and not p['needs_setup']))]
        exact = [p for p in candidates if norm(p['nom']).startswith('bts'+group.lower())]
        candidates = exact or candidates
        check(len(candidates)==1, group+' · promotion absente ou ambiguë')
        groups[group] = candidates[0]
    return groups


def exams_for(conn, exams, groups, asof):
    seen = set()
    for i, e in enumerate(exams):
        group = e['group']
        p = groups[group]
        tag = group + ' · évaluation ' + str(i+1) + ' · '
        check(START <= date.fromisoformat(e['date']).isoformat() <= asof and
              all(isinstance(e[k],str) and 0 < len(e[k]) <= 250 for k in ('title','source','teacher','subject','kind'))
              and 0 < e['coef'] <= 100, tag+'détails invalides')
        found = conn.execute('''SELECT s.id FROM planning_subject_catalog s
            JOIN planning_subject_diplomas d ON d.subject_id=s.id
            WHERE s.name=? AND d.diploma_code=?''', (e['subject'],p['bts'])).fetchall()
        check(len(found)==1, tag+'matière à vérifier · '+e['subject'])
        e['sid'] = found[0][0]
        key = (p['id'], e['sid'], e['date'], norm(e['title']))
        check(key not in seen,tag+'devoir en double')
        seen.add(key)
        check(not conn.execute('''SELECT 1 FROM teaching_homework_groups g
            JOIN teaching_homework h ON h.id=g.homework_id WHERE g.promotion_id=? AND g.subject_id=?
            AND COALESCE(NULLIF(h.evaluation_date,''),h.due_date)=?''', key[:3]).fetchone(),
              tag+'un devoir existe déjà sur la même matière et à la même date')
        e['key'] = 'yp-'+sha256(json.dumps(key).encode()).hexdigest()[:24]


def match_student(conn, r, p, tag, now):
    action = r['action']
    code, year = p['bts'], placement_year(p)
    last, first = (s.strip() for s in r['names'])
    email = r.get('email','').strip().lower()
    check(action in ACTIONS and norm(first) and norm(last) and len(first+last)<200,tag+'identité incomplète')
    if action=='create':
        birth = date.fromisoformat(r['birth'])
        check(not r['id'] and date(1900,1,1)<birth<date(2026,1,1) and re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+',email),
              tag+'données de création invalides')
        for c in conn.execute('SELECT nom,prenom,email FROM candidats WHERE bts_duplicate_of IS NULL'):
            check((c['email'] or '').strip().lower()!=email and
                  (norm(c['nom'] or ''),norm(c['prenom'] or ''))!=(norm(last),norm(first)),
                  tag+'dossier ou adresse déjà présent')
        a = re.fullmatch(r'(.+?)\s+(\d{5})\s+(.+)',r.get('address','').strip())
        address,cp,town = a.groups() if a else (r.get('address',''),'','')
        fields = dict(nom=last.upper(),prenom=first,email=email,tel=r.get('phone',''),date_naissance=birth.isoformat(),
                      adresse=address,cp=cp,ville=town,bts=code,rentree_annee=year,mode='',statut='confirmee')
        student = insert_candidate(conn,fields,birth)
        assign_candidate_promotion(conn,student['id'],p['id'])
        return student
    c = conn.execute('''SELECT c.*,s.promotion_id AS placement FROM candidats c
        LEFT JOIN student_promotions s ON s.candidate_id=c.id WHERE c.id=? AND c.bts_duplicate_of IS NULL''',(r['id'],)).fetchone()
    check(c and c['bts']==code,tag+'dossier introuvable ou formation différente')
    exact = (norm(c['nom']),norm(c['prenom']))==(norm(last),norm(first))
    by_email = email and email==(c['email'] or '').strip().lower()
    check((exact or by_email) and (not email or by_email),tag+'identité à rapprocher')
    if action=='archive':
        check(c['statut']=='annulee',tag+'annulation non retrouvée')
        return c
    if action=='confirm':
        check(c['statut']=='validee' and by_email and c['rentree_annee']==year and
              c['placement'] in (None,p['id']),tag+'candidature modifiée')
        conn.execute("""UPDATE candidats SET statut='confirmee',date_confirmee=?,updated_at=?,
                     token_confirm=NULL,token_confirm_exp=NULL WHERE id=? AND statut='validee'""",(now,now,r['id']))
        assign_candidate_promotion(conn,r['id'],p['id'])
    else:
        check(c['statut'] in ('confirmee','reconfirmee','rentree'),tag+'inscription inactive')
        if action=='transfer':
            old = conn.execute('SELECT * FROM promotions WHERE id=?',(c['placement'],)).fetchone()
            check(by_email and old and old['bts']==code and placement_year(old)==2026
                  and c['rentree_annee']==2026 and year==2025,tag+'affectation initiale modifiée')
            check(not conn.execute('''SELECT 1 FROM candidats WHERE id<>? AND rentree_annee=?
                AND lower(trim(email))=? AND bts_duplicate_of IS NULL''',(r['id'],year,email)).fetchone(),
                tag+'autre dossier déjà présent sur cette rentrée')
            conn.execute('UPDATE candidats SET rentree_annee=?,updated_at=? WHERE id=?',(year,now,r['id']))
            assign_candidate_promotion(conn,r['id'],p['id'])
        else:
            check(c['placement']==p['id'] and c['rentree_annee']==year,tag+'promotion ou rentrée différente')
    return c


def import_batch(conn, payload):
    """The preview runs the exact same transaction and rolls it back."""
    schema(conn)
    check(not conn.execute('SELECT 1 FROM school_history LIMIT 1').fetchone(), 'Reprise déjà effectuée.')
    rows, exams, asof = payload['rows'],payload['exams'],payload['asof']
    check(START <= date.fromisoformat(asof).isoformat() < TRACKING_START and 0 < len(rows)<=500 and
          len(exams)<=500, 'Périmètre invalide')
    groups = resolve_classes(conn,rows)
    exams_for(conn, exams, groups, asof)
    now = datetime.now().isoformat()
    scores, counts = [[] for _ in exams],Counter()
    for pos,r in enumerate(rows,1):
        p = groups[r['group']]
        tag = f"Ligne {pos} · {r['group']} · "
        check(re.fullmatch('[0-9]{1,14}',r['yid']),tag+'référence invalide')
        check_events(r,asof,tag)
        grades = []
        seen = set()
        for i,value in r['grades']:
            check(type(i) is int and 0<=i<len(exams) and i not in seen and exams[i]['group']==r['group'],
                  tag+'évaluation absente, répétée ou hors classe')
            seen.add(i)
            e = exams[i]
            status = 'absent' if value=='Abs' else 'pending' if value=='-' else 'graded'
            if status=='graded':
                check(type(value) in (float,int) and 0<=value<=20,tag+'note invalide')
                scores[i].append(value)
            counts[i]+=1
            grades.append(dict(id=e['key'],title=e['title'],day=e['date'],scale=20,coefficient=e['coef'],
                               trainer=e['teacher'],subject_id=e['sid'],subject=e['subject'],source=e['source'],
                               kind=e['kind'],score=value if status=='graded' else None,status=status))
        c = match_student(conn,r,p,tag,now)
        data = dict(grades=grades,events=r['events'],totals=r['totals'])
        check(not conn.execute('SELECT 1 FROM school_history WHERE candidate_id=? OR source_id=?',
                               (c['id'],r['yid'])).fetchone(),tag+'identité déjà liée')
        conn.execute('INSERT INTO school_history VALUES(?,?,?,?,?,?,?,?,?)', (c['id'],r['yid'],r['group'],
            None if r['action']=='archive' or r['outside'] else p['id'],r['action'],int(r['outside']),
            asof,json.dumps(data,ensure_ascii=False),now))
        trace = dict(action=r['action'],class_code=r['group'],outside=r['outside'],events=len(r['events']),
                     results=len(grades),old_intake=c['rentree_annee'],asof=asof)
        conn.execute('INSERT INTO logs(id,candidat_id,numero_dossier,type,payload,created_at) VALUES(?,?,?,?,?,?)',
                     (str(uuid.uuid4()),c['id'],c['numero_dossier'],'REPRISE_SCOLARITE',json.dumps(trace),now))
    for i,e in enumerate(exams):
        marks = scores[i]
        check(counts[i]==e['count'] and ((not marks and e['average']=='-') or
              (marks and abs(sum(marks)/len(marks)-e['average'])<=.005001)),
              f"Évaluation {i+1} · effectif ou moyenne de la source non retrouvé")


# Imported periods have no student_attendance row. Link a single request to a
# stable, dossier-specific period without creating a second roll call.
HISTORY_PREFIX = 'history.'


def period_id(cid, event):
    key = json.dumps([cid, *event[:4]], separators=(',', ':'))
    return HISTORY_PREFIX + sha256(key.encode()).hexdigest()[:32]


def _decisions(conn, cid):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='absence_requests'").fetchone():
        return {}
    rows = conn.execute("""SELECT attendance_id,status FROM absence_requests
        WHERE attendance_id GLOB ? AND (?='' OR candidate_id=?)""", (HISTORY_PREFIX+'*', cid, cid))
    return dict(rows)


def _reviewed(record, cid, decisions):
    """Overlay decisions on freshly decoded JSON only. Never rewrite the import."""
    record['candidate_id'] = cid
    if not decisions:
        return record
    totals = [0, 0, 0]
    for event in record['events']:
        status = decisions.get(period_id(cid, event))
        if not event[4] and status:
            event[4] = {'accepted':1, 'rejected':0, 'pending':None, 'needs_info':None}[status]
        totals[{1:0, 0:1, None:2}[event[4]]] += event[3]
    record['totals'][3:5] = totals[:2]
    record['pending_minutes'] = totals[2]
    return record


def history_for(conn, cid):
    if not exists(conn):
        return None
    h = conn.execute('SELECT * FROM school_history WHERE candidate_id=?',(cid,)).fetchone()
    if not h:
        return None
    record = dict(h,**json.loads(h['data']))
    for grade in record['grades']:
        grade['trainer'] = trainer_label(grade['trainer'])
    return _reviewed(record, cid, _decisions(conn, cid))


def summary(conn):
    records,stats,groups = [],Counter(),set()
    if exists(conn):
        for r in conn.execute('''SELECT h.*,c.nom,c.prenom,c.statut,s.promotion_id AS current_group
            FROM school_history h JOIN candidats c ON c.id=h.candidate_id
            LEFT JOIN student_promotions s ON s.candidate_id=c.id ORDER BY c.nom,c.prenom'''):
            data = json.loads(r['data'])
            stats.update([r['action']])
            stats.update(g['status'] for g in data['grades'])
            stats.update(v[0] for v in data['events'])
            stats['outside'] += r['outside']
            stats['active'] += r['statut'] in ('confirmee','reconfirmee','rentree')
            stats['cancelled'] += r['statut']=='annulee'
            stats['placed'] += bool(r['promotion_id'] and r['promotion_id']==r['current_group'])
            groups.add(r['class_code'])
            records.append(dict(cid=r['candidate_id'],name=r['nom']+' '+r['prenom'],group=r['class_code'],
                         action=r['action'],outside=r['outside'],asof=r['asof'],status=r['statut'],
                         count=sum(g['status']=='graded' for g in data['grades']),
                         totals=data['totals'],counts=Counter(v[0] for v in data['events'])))
    return dict(rows=records,stats=stats,groups=sorted(groups))


def attendance_summary(conn, selected):
    if not exists(conn):
        return None
    events = []
    asof = None
    decisions = _decisions(conn, selected)
    for row in conn.execute("""SELECT h.candidate_id,h.data,h.asof FROM school_history h
            JOIN candidats c ON c.id=h.candidate_id WHERE h.action<>'archive'
            AND c.statut IN ('confirmee','reconfirmee','rentree')
            AND (?='' OR h.candidate_id=?)""",(selected,selected)):
        asof = row['asof']
        record = _reviewed(dict(json.loads(row['data']),asof=asof), row['candidate_id'], decisions)
        events.extend(_events(record))
    if asof:
        return dict(asof=asof, metrics=attendance_totals(events))


def _records(conn, pid, candidate_id):
    """A class for admin reports, or exactly one current enrolment for personal views."""
    if not pid or not exists(conn):
        return
    for row in conn.execute('''SELECT h.candidate_id,h.data,h.asof FROM school_history h
            JOIN student_promotions s ON s.candidate_id=h.candidate_id AND s.promotion_id=h.promotion_id
            JOIN candidats c ON c.id=h.candidate_id WHERE h.promotion_id=?
            AND h.action<>'archive' AND h.outside=0 AND c.statut IN ('confirmee','reconfirmee','rentree')
            AND (? IS NULL OR h.candidate_id=?)''',(pid,candidate_id,candidate_id)):
        yield row['candidate_id'], dict(json.loads(row['data']), asof=row['asof'])


def student_record(conn, cid, groups):
    """Groups must come from gradebook.student_groups for the authenticated student."""
    if not cid or len(groups) != 1:
        return None
    record = next((data for _, data in _records(conn, groups[0]['id'], cid)), None)
    return _reviewed(record, cid, _decisions(conn, cid)) if record else None


def _events(record, first=START, last=TRACKING_START, *, private=False):
    """Never infer a partial duration for an event spanning the visible window."""
    kinds = {'A':'absence','R':'late','D':'early'}
    for event in record['events']:
        kind, start, end, length, justified = event
        if (START <= start[:10] <= end[:10] <= record['asof'] < TRACKING_START
                and first <= start[:10] and end[:10] <= last):
            state = 'pending' if justified is None else 'justified' if justified else 'unjustified'
            item = dict(label=KINDS[kind], kind=kinds[kind], day=start[:10], end_day=end[:10],
                       start=start[11:], end=end[11:], duration=duration(length), minutes=length,
                       justified=bool(justified), justification=state)
            if private:
                cid = record['candidate_id']
                item.update(id=period_id(cid, event), candidate_id=cid, date=start[:10], historical=True,
                            version=1, start_min=int(start[11:13])*60+int(start[14:]),
                            end_min=int(end[11:13])*60+int(end[14:]))
            yield item


def student_attendance(record, *, private=False):
    if not record:
        return None
    events = sorted(_events(record, private=private), key=lambda e:(e['day'],e['start']), reverse=True)
    metrics = attendance_totals(events)
    figures = [dict(metrics[k], label=label) for k,label in
               [('absence','Absences'),('late','Retards'),('early','Départs anticipés')]]
    return dict(start=START, asof=record['asof'], figures=figures, metrics=metrics, events=events)


def employer_attendance(conn, students, today):
    """Only current grants from linked_students. No reasons, attachments or private notes."""
    if not students or not exists(conn):
        return None
    from gradebook import student_groups
    events, periods = [], []
    for student in students:
        first = employer_records_start(student, today)
        if first is None or first >= TRACKING_START:
            continue
        start = max(first, START)
        cid = student['id']
        record = student_record(conn, cid, student_groups(conn, cid))
        if not record or start > min(today,record['asof']):
            continue
        periods.append((start, min(today,record['asof'])))
        name = person_name(student['nom'],student['prenom'])
        events.extend(dict(e, student=name, candidate_id=cid) for e in _events(record,start,today))
    if not periods:
        return None
    events.sort(key=lambda e:(e['day'],e['start']),reverse=True)
    return dict(start=min(t[0] for t in periods),asof=max(t[1] for t in periods),
                events=events,metrics=attendance_totals(events))


def add_to_report(conn,pid,term,assignments,results,subjects,teachers, *, candidate_id=None):
    for cid, record in _records(conn,pid,candidate_id):
        for note in record['grades']:
            if not term.start <= note['day'] <= term.end:
                continue
            sid,hid = note['subject_id'],note['id']
            subjects.setdefault(sid,note['subject'])
            if hid not in assignments:
                item = {k:note[k] for k in ('id','title','day','scale','coefficient','subject_id','subject','trainer')}
                teachers[sid].add(note['trainer'])
                item['trainer'] = trainer_label(note['trainer'])
                assignments[hid] = dict(item,history=True,published=False)
            results[cid,hid] = dict(score=note['score'],status=note['status'],comment='')


def register_history(app,connect,guard):
    @app.route('/admin/historique-scolaire',methods=['GET','POST'])
    def admin_school_history():
        write = request.method=='POST'
        guard(write)
        if getattr(g,'campus_test_db',None) and write:
            abort(403)
        raw, preview, error, person = '', False, None, None
        cid = request.args.get('etudiant','')
        with closing(connect()) as conn:
            if write:
                raw = request.form.get('lot','').strip()
                if not 1<=len(raw)<=400000:
                    abort(400)
                digest = sha256(raw.encode()).hexdigest()
                apply = request.form.get('action')=='apply'
                if apply and session.pop('history_preview',None)!=digest:
                    abort(409,'Vérifiez à nouveau le lot avant intégration.')
                try:
                    conn.execute('BEGIN IMMEDIATE' if apply else 'BEGIN')
                    import_batch(conn,json.loads(raw))
                    result = summary(conn)
                    if apply:
                        conn.commit()
                        return redirect(url_for('admin_school_history'),code=303)
                    session['history_preview']=digest
                    preview=True
                except Conflict as exc:
                    error = str(exc)
                except (TypeError, ValueError,KeyError,AttributeError,IndexError,OverflowError,RecursionError):
                    error = 'Format de reprise invalide. Vérifiez le contenu du lot.'
                except sqlite3.IntegrityError:
                    error = 'Conflit de données. Le lot entier a été annulé.'
                finally:
                    conn.rollback()
            if not preview:
                result = summary(conn)
                if cid:
                    person = history_for(conn,cid)
                    if person:
                        person['name']=next(r['name'] for r in result['rows'] if r['cid']==cid)
                        person['metrics']=attendance_totals(_events(person))
                        person['events'].sort(key=lambda e:e[1],reverse=True)
                        person['grades'].sort(key=lambda e:e['day'],reverse=True)
            response = make_response(render_template('school_history.html',**result,person=person,
                cid=cid,preview=preview,raw=raw if preview else '',error=error,duration=duration,kinds=KINDS,
                actions=ACTIONS,title='Historique NetYParéo'))
            response.headers['Cache-Control']='private, no-store'
            response.headers['Referrer-Policy']='no-referrer'
            response.headers['X-Content-Type-Options']='nosniff'
            return response
