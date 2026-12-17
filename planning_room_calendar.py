"""Room calendar, atomic mixed selections, closures and printable snapshots."""
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
import json
import secrets
from zoneinfo import ZoneInfo

from flask import abort, render_template, request, send_file

import planning_room_changes as changes


def unavailable_slots(conn, start, end):
    rows=[]
    for row in conn.execute('''SELECT u.*, c.effective_from AS closed_from FROM planning_room_unavailability u
            LEFT JOIN planning_room_changes c ON c.room_id=u.room_id AND c.retired=1
            WHERE u.start_date<=? AND u.end_date>=?''',(end,start)):
        first=max(date.fromisoformat(start),date.fromisoformat(row['start_date']))
        last=min(date.fromisoformat(end),date.fromisoformat(row['end_date']))
        if row['closed_from']:
            last=min(last,date.fromisoformat(row['closed_from'])-timedelta(days=1))
        for offset in range((last-first).days+1):
            day=(first+timedelta(days=offset)).isoformat()
            rows.append(dict(row, date=day,key='unavailable:'+row['id']+':'+day,
                             source='unavailable',formation='UNAVAILABLE',title=row['reason']))
    return rows


def reservation_slots(conn,start,end):
    return [dict(row,key='reservation:'+row['id'],source='reservation',
                 formation='A3P' if row['title'].strip().upper().split()[:1] == ['A3P'] else 'OTHER',exam=bool(row['exam']))
            for row in conn.execute('SELECT * FROM planning_room_reservations WHERE date>=? AND date<=?',(start,end))]


def snapshot(conn,start,end):
    from planning import _load_courses, _clock
    from planning_rooms import external_slots, configured, ready, overlap
    periods = changes.periods(conn)
    rooms = changes.during(periods, start, end)
    rows=[]
    for c in _load_courses(conn,start,end):
        rows.append(dict(c,key='course:'+c['id'],source='event' if c['kind']=='event' else 'bts',
                         title=c.get('title') or c['subject_name'],formation='BTS',url='/admin/salles?course_id='+c['id']))
    sessions=external_slots(conn)
    rows += [dict(r) for r in sessions if start<=r['date']<=end]
    rows += unavailable_slots(conn,start,end)
    rows += reservation_slots(conn,start,end)
    buckets={}
    for row in rows:
        row.update(start=_clock(row['start_min']),end=_clock(row['end_min']),conflict=False)
        for other in buckets.setdefault((row['room_id'],row['date']),[]):
            if row.get('owner') and row.get('owner')==other.get('owner'):
                continue  # both sides of the same in-flight source reservation
            if overlap(row,other):row['conflict']=other['conflict']=True
        buckets[(row['room_id'],row['date'])].append(row)
    unassigned=sum(not r['room_id'] for r in rows)
    to_assign=[]
    counts={}
    for slot in sessions:
        if not slot['room_id']:counts[slot['owner']]=counts.get(slot['owner'],0)+1
    released_sessions = changes.released_session_slots(conn, sessions)
    released_owners = {s['owner'] for s in released_sessions}
    for owner in conn.execute("SELECT owner,metadata,title FROM planning_room_owners WHERE owner LIKE 'session:%'"):
        metadata=json.loads(owner['metadata'] or '{}')
        since=metadata.get('start') or metadata.get('formation_start')
        if metadata.get('deleted'):continue
        try:
            if owner['owner'] not in released_owners and since and date.fromisoformat(since)<date(2026,10,26):continue
        except (ValueError,TypeError):continue
        if not since and not metadata.get('needs_schedule') and owner['owner'] not in released_owners:continue
        if counts.get(owner['owner']) or metadata.get('needs_schedule'):
            to_assign.append(dict(owner=owner['owner'],name=metadata.get('name') or owner['title'],start=metadata.get('start'),
                                  needs_schedule=bool(metadata.get('needs_schedule')),count=counts.get(owner['owner'],0)))
    return dict(rooms=rooms,room_periods=periods,unassigned_local=changes.released_local_slots(conn),reservations=rows,connected=configured(),ready=ready(conn),start=start,end=end,
                unassigned_count=unassigned,unassigned_sessions=to_assign,unassigned_session_slots=released_sessions)


def apply_room_moves(conn, selected, rid):
    owners=set();now=datetime.now(timezone.utc).isoformat()
    for row in selected:
        if row['source']=='session':
            conn.execute('INSERT INTO planning_room_overrides(owner,slot_key,room_id) VALUES(?,?,?) ON CONFLICT(owner,slot_key) DO UPDATE SET room_id=excluded.room_id',
                         (row['owner'],row['slot_key'],rid));owners.add(row['owner'])
        elif row['source']=='reservation':
            conn.execute('UPDATE planning_room_reservations SET room_id=?,version=version+1,updated_at=? WHERE id=?',(rid,now,row['id']))
        else:
            conn.execute('UPDATE planning_courses SET room_id=?,version=version+1,updated_at=? WHERE id=?',(rid,now,row['id']))
    for owner in owners:conn.execute('UPDATE planning_room_owners SET room_version=room_version+1 WHERE owner=?',(owner,))


def register(app,connect,guard,result,fail,transact):
    from planning import PlanningError, _iso, _minutes
    from planning_rooms import overlap, ready

    @app.get('/admin/salles/annee')
    def room_year():
        from planning_rooms import is_physical_room, configured, remote
        guard()
        year = request.args.get('annee', datetime.now(ZoneInfo('Europe/Paris')).year, type=int)
        if not 1900 <= year <= 2200:
            abort(400)
        first, last = f'{year}-01-01', f'{year}-12-31'
        warning = False
        differences = []
        if configured():
            try:
                for s in remote('/sessions').get('sessions', []):
                    period = s.get('onsite_period')
                    if (s.get('assigned') and not s.get('generated') and period and s.get('start') and s.get('end')
                            and first <= period[0] <= last and period != [s['start'], s['end']]):
                        differences.append(s)
            except PlanningError:
                warning = True
        with closing(connect()) as conn:
            conn.execute('BEGIN')
            data = snapshot(conn, first, last)
        groups, conflicts, missing = {}, [], []
        periods = data['room_periods']
        for r in sorted(data['reservations'], key=lambda s: (s['date'], s['start_min'])):
            if r['source'] == 'unavailable' and not r['conflict']:
                continue
            name = next((p['name'] for p in changes.during(periods, r['date'], r['date'])
                         if p['id'] == r['room_id'] and is_physical_room(p['name'])), None)
            title = r.get('promotion_name') if r['source'] == 'bts' else None
            title = title or r['title'] or 'Créneau'
            key = (r['source'], r.get('owner') or title)
            group = groups.setdefault(key, dict(title=title, source=r['source'], days={}, rooms=set(), count=0))
            label = name or 'Sans salle'
            group['rooms'].add(label)
            group['count'] += 1
            times = 'Journée entière' if r['start']=='00:00' and r['end']=='24:00' else r['start']+'–'+r['end']
            slot = dict(title=title, date=r['date'], room=label, times=times, exam=r.get('exam'),
                        conflict=r['conflict'], pending=r.get('pending'))
            group['days'].setdefault(r['date'], []).append(slot)
            if r['conflict']: conflicts.append(slot)
            if not name: missing.append(slot)
            if r.get('pending'): warning = True
        incomplete = [s for s in data['unassigned_sessions'] if s['needs_schedule']
                      and (not s['start'] or first <= s['start'] <= last)]
        return render_template('room_year.html', year=year, groups=list(groups.values()), conflicts=conflicts,
                               missing=missing, differences=differences, incomplete=incomplete, warning=warning or not data['ready'])

    @app.get('/admin/planning/api/rooms/affichage-tv')
    def room_display_today():
        from planning_room_display import daily_programme
        from planning_rooms import configured, remote
        guard()
        sync_delayed = False
        if request.args.get('sync') == '1' and configured():
            try:
                remote('/sessions')
            except PlanningError:
                sync_delayed = True
        now = datetime.now(ZoneInfo('Europe/Paris'))
        day = now.date().isoformat()
        with closing(connect()) as conn:
            conn.execute('BEGIN')
            return result(dict(date=day, now=now.isoformat(), entries=daily_programme(conn, day),
                               sync_delayed=sync_delayed or not ready(conn)))

    def room(conn,rid):
        if not isinstance(rid,str) or not conn.execute('SELECT 1 FROM planning_rooms WHERE id=? AND active=1',(rid,)).fetchone():
            raise PlanningError('Choisissez une salle active.')
        if not ready(conn):raise PlanningError('La synchronisation des salles doit être terminée.',status=503)
        return rid

    def require_open(conn, rid, first, last=None):
        if changes.closed_for(conn, rid, first, last):
            raise PlanningError('Cette salle est fermée à cette date.', status=409)

    def issues_for(proposed,others):
        issues=[]
        for i,item in enumerate(proposed):
            for other in others+proposed[:i]:
                if overlap(item,other):
                    issues.append(dict(type='room',date=item['date'],message='Salle indisponible : '+other['title']))
                    if len(issues)>=80:return issues
        return issues

    @app.post('/admin/planning/api/rooms/calendar-move')
    def move_calendar_slots():
        def operation(conn,payload):
            rid=room(conn,payload.get('room_id'))
            items=payload.get('slots')
            if not isinstance(items,list) or not 1<=len(items)<=1000 or any(not isinstance(i,dict) for i in items):
                raise PlanningError('Sélectionnez entre 1 et 1 000 créneaux.')
            keys=[i.get('key') for i in items]
            if any(not isinstance(k,str) or len(k)>400 for k in keys) or len(set(keys))!=len(keys):
                raise PlanningError('Sélection de créneaux invalide.')
            dates=[_iso(i.get('date')).isoformat() for i in items]
            if (date.fromisoformat(max(dates))-date.fromisoformat(min(dates))).days>366:
                raise PlanningError('Sélectionnez des créneaux sur un an au maximum.')
            require_open(conn,rid,min(dates),max(dates))
            all_rows=snapshot(conn,min(dates),max(dates))['reservations']
            lookup={r['key']:r for r in all_rows}; selected=[]
            for item in items:
                row=lookup.get(item['key'])
                if not row or row['date']!=item['date'] or row['source']=='unavailable':
                    raise PlanningError('Un créneau n’existe plus. Actualisez la sélection.',status=409)
                if row['source']=='session':
                    valid=(not row.get('pending') and item.get('revision')==row['revision'] and
                           type(item.get('room_version')) is int and item['room_version']==row['room_version'])
                else:valid=type(item.get('version')) is int and item['version']==row['version']
                if not valid:raise PlanningError('Un créneau a changé. Actualisez la sélection.',status=409)
                selected.append(dict(row,room_id=rid))
            issues=issues_for(selected,[r for r in all_rows if r['key'] not in keys])
            if issues:raise PlanningError('Aucune salle modifiée : la sélection comporte un conflit.',issues,409)
            apply_room_moves(conn, selected, rid)
            return dict(count=len(selected),message='La salle a été modifiée pour tous les créneaux sélectionnés.')
        return transact(operation)

    @app.post('/admin/planning/api/rooms/calendar-release')
    def release_session_room_slot():
        """Free one linked session reservation without deleting its source lesson."""
        def operation(conn,payload):
            if set(payload)-{'key','date','revision','room_version','confirm_release'} or payload.get('confirm_release') is not True:
                raise PlanningError('Confirmez la libération de la salle pour ce créneau.')
            if not ready(conn):raise PlanningError('La synchronisation des salles doit être terminée.',status=503)
            key=payload.get('key')
            if not isinstance(key,str) or not 1<=len(key)<=400:raise PlanningError('Choisissez un créneau de session.')
            day=_iso(payload.get('date')).isoformat()
            row=next((r for r in snapshot(conn,day,day)['reservations'] if r['key']==key),None)
            if not row or row['source']!='session' or not row['room_id']:
                raise PlanningError('Ce créneau n’est plus réservé. Actualisez le planning.',status=409)
            if (row.get('pending') or payload.get('revision')!=row['revision'] or
                    type(payload.get('room_version')) is not int or payload['room_version']!=row['room_version']):
                raise PlanningError('Ce créneau a changé. Actualisez le planning avant de libérer la salle.',status=409)
            # The existing per-slot override survives ordinary source refreshes.
            # A later explicit assignment of the whole session replaces it.
            apply_room_moves(conn,[row],'')
            return dict(message='La salle est libérée pour ce créneau. La session est conservée et le créneau reste à affecter.')
        return transact(operation)

    @app.route('/admin/planning/api/rooms/reservations',methods=['POST'])
    @app.route('/admin/planning/api/rooms/reservations/<reservation_id>',methods=['PUT','DELETE'])
    def room_reservation(reservation_id=None):
        def operation(conn,payload):
            existing=conn.execute('SELECT * FROM planning_room_reservations WHERE id=?',(reservation_id,)).fetchone() if reservation_id else None
            if reservation_id and not existing:raise PlanningError('Cette réservation n’existe plus.',status=404)
            if existing and (type(payload.get('version')) is not int or payload['version']!=existing['version']):
                raise PlanningError('Cette réservation a changé. Actualisez le planning avant de la modifier.',status=409)
            if request.method=='DELETE':
                conn.execute('DELETE FROM planning_room_reservations WHERE id=?',(reservation_id,))
                return dict(message='La réservation a été supprimée.')
            rid=room(conn,payload.get('room_id'))
            day=_iso(payload.get('date')).isoformat()
            require_open(conn,rid,day)
            start,end=_minutes(payload.get('start')),_minutes(payload.get('end'),True)
            if start>=end:raise PlanningError('L’heure de fin doit suivre l’heure de début.')
            title=payload.get('title')
            if not isinstance(title,str) or not 1<=len(title.strip())<=200:raise PlanningError('Indiquez un intitulé de 1 à 200 caractères.')
            names = payload.get('trainer_names', existing['trainer_names'] if existing else '')
            if not isinstance(names, str) or len(names) > 1000:
                raise PlanningError('La liste des formateurs est limitée à 1 000 caractères.')
            exam=payload.get('exam',False)
            if type(exam) is not bool:raise PlanningError('Indiquez si ce créneau est un examen.')
            days = [day]
            if payload.get('repeat_until'):
                from planning_holidays import public_holiday_name
                first, last = date.fromisoformat(day), _iso(payload['repeat_until'])
                if existing or not 0 <= (last-first).days <= 366:
                    raise PlanningError('Choisissez une période de répétition de moins d’un an à la création.')
                dates = (first+timedelta(days=n) for n in range((last-first).days+1))
                days = [d.isoformat() for d in dates if d.weekday() < 5 and not public_holiday_name(d)]
                if not days or days[0] != day:
                    raise PlanningError('Choisissez un jour ouvré pour commencer la série.')
                require_open(conn,rid,day,days[-1])
            proposed=[dict(room_id=rid,date=d,start_min=start,end_min=end,title=title.strip()) for d in days]
            others=[r for r in snapshot(conn,day,days[-1])['reservations'] if r['room_id']==rid and not (r['source']=='reservation' and r['id']==reservation_id)]
            issues=issues_for(proposed,others)
            if issues:raise PlanningError('La salle est déjà réservée sur ces horaires. Choisissez une autre salle ou un autre horaire.',issues,409)
            now=datetime.now(timezone.utc).isoformat()
            values=(rid,day,start,end,title.strip(),int(exam),names.strip(),now)
            if existing:
                saved_id=reservation_id
                conn.execute('UPDATE planning_room_reservations SET room_id=?,date=?,start_min=?,end_min=?,title=?,exam=?,trainer_names=?,updated_at=?,version=version+1 WHERE id=?',(*values,saved_id))
            else:
                saved_id=secrets.token_urlsafe(24)
                conn.executemany('INSERT INTO planning_room_reservations(room_id,date,start_min,end_min,title,exam,trainer_names,updated_at,id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                                 [(rid,d,*values[2:],saved_id if d==day else secrets.token_urlsafe(24),now) for d in days])
            return dict(reservation=next(r for r in reservation_slots(conn,day,day) if r['id']==saved_id),
                        count=len(days), message='La réservation a été enregistrée.' if len(days)==1 else f'{len(days)} créneaux réservés.')
        return transact(operation)

    @app.route('/admin/planning/api/rooms/unavailability',methods=['POST'])
    @app.route('/admin/planning/api/rooms/unavailability/<block_id>',methods=['PUT','DELETE'])
    def room_unavailability(block_id=None):
        def operation(conn,payload):
            existing=conn.execute('SELECT * FROM planning_room_unavailability WHERE id=?',(block_id,)).fetchone() if block_id else None
            if block_id and not existing:raise PlanningError('Cette indisponibilité n’existe plus.',status=404)
            if existing and (type(payload.get('version')) is not int or payload['version']!=existing['version']):
                raise PlanningError('Cette indisponibilité a changé. Actualisez le planning.',status=409)
            if request.method=='DELETE':
                conn.execute('DELETE FROM planning_room_unavailability WHERE id=?',(block_id,))
                return dict(message='L’indisponibilité a été supprimée.')
            rid=room(conn,payload.get('room_id'))
            from planning_room_availability import OPEN_END, bookings, closures
            first = _iso(payload.get('start_date'))
            indefinite = payload.get('no_end') is True
            last = _iso(OPEN_END if indefinite else payload.get('end_date'))
            if not indefinite and not 0 <= (last-first).days < 366:raise PlanningError('Choisissez une période de 366 jours au maximum.')
            start,end=_minutes(payload.get('start','00:00')),_minutes(payload.get('end','24:00'),True)
            if start>=end:raise PlanningError('L’heure de fin doit suivre l’heure de début.')
            reason=payload.get('reason')
            if not isinstance(reason,str) or not 1<=len(reason.strip())<=200:raise PlanningError('Indiquez un motif de 1 à 200 caractères.')
            bounds = (first.isoformat(), last.isoformat())
            require_open(conn,rid,*bounds)
            others = [r for r in bookings(conn, *bounds) if r['room_id'] == rid]
            others += [r for r in closures(conn, *bounds) if r['room_id'] == rid and r['id'] != block_id]
            issues = [dict(type='room', date=r.get('date') or max(bounds[0], r['start_date']),
                           message=r.get('title') or r.get('reason') or 'Salle déjà réservée')
                      for r in others if start < r['end_min'] and end > r['start_min']]
            if issues:raise PlanningError('La salle est déjà réservée. Réaffectez ces créneaux avant de la rendre indisponible.',issues[:80],409)
            values=(rid,first.isoformat(),last.isoformat(),start,end,reason.strip())
            if existing:
                conn.execute('UPDATE planning_room_unavailability SET room_id=?,start_date=?,end_date=?,start_min=?,end_min=?,reason=?,version=version+1 WHERE id=?',(*values,block_id))
            else:
                conn.execute('INSERT INTO planning_room_unavailability(id,room_id,start_date,end_date,start_min,end_min,reason) VALUES(?,?,?,?,?,?,?)',(secrets.token_urlsafe(24),*values))
            return dict(message='L’indisponibilité a été enregistrée.')
        return transact(operation)

    @app.get('/admin/salles/export.pdf')
    def export_room_calendar():
        guard()
        try:
            first,last=_iso(request.args.get('start')),_iso(request.args.get('end'))
            if not 0<=(last-first).days<366:raise PlanningError('Exportez entre 1 et 366 jours.')
            from planning_rooms_pdf import build_pdf
            with closing(connect()) as conn:
                conn.execute('BEGIN')
                data=snapshot(conn,first.isoformat(),last.isoformat())
            response=send_file(BytesIO(build_pdf(data)),mimetype='application/pdf',as_attachment=False,
                               download_name=f'planning-salles-{first:%d-%m-%Y}-{last:%d-%m-%Y}.pdf')
            response.headers['Cache-Control']='no-store'
            return response
        except PlanningError as exc:return fail(exc)
