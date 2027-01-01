"""Extra home summaries from existing grants, without expanding access to records."""
import campus_rules
from datetime import datetime, timedelta

from planning import _calendar, _day, _has_table
from planning_portal import PARIS, _courses, _now_paris, _identity_scope, student_planning_promotions


def trainer_overview(conn, trainer_id, today):
    now = _now_paris()
    day = now.date()
    groups = _identity_scope(conn,'trainer',trainer_id)['promotions']
    after = day+timedelta(days=1)
    upcoming = []
    waiting = []
    if groups:
        # Only the teacher's own interventions for their current promotions.
        rows = conn.execute('''SELECT DISTINCT c.date FROM planning_courses c
               JOIN planning_course_groups g ON g.course_id=c.id
               JOIN trainer_promotions t ON t.promotion_id=g.promotion_id AND t.trainer_id=c.trainer_id
               JOIN promotions p ON p.id=t.promotion_id AND p.active=1
               WHERE c.trainer_id=? AND c.kind='course' AND c.date>? ORDER BY c.date LIMIT 2''',
               (trainer_id,day.isoformat())).fetchall()
        if rows:
            upcoming = [c for c in _courses(conn,'trainer',trainer_id,groups,after,day.fromisoformat(rows[-1][0]),now)
                        if c['kind']=='course'][:3]
        if campus_rules.tracked(today['today']) and _has_table(conn,'teaching_journals'):
            for item in _courses(conn,'trainer',trainer_id,groups,day-timedelta(days=7),day,now):
                if not campus_rules.tracked(item['date']) or item['kind']=='event' or (item['date']==today['today'] and item['live_state']):
                    continue
                if not conn.execute("""SELECT 1 FROM teaching_journals WHERE course_id=?
                        AND (trim(content)<>'' OR topics<>'[]')""",(item['id'],)).fetchone():
                    waiting.append(item)
    for course in today['courses']:
        for field in ('start','end'):
            instant = datetime.fromisoformat(course['date']+'T'+course[field])
            course[field+'_at'] = instant.replace(tzinfo=PARIS).isoformat()
        course['phase'] = {'upcoming':'before','ongoing':'during'}.get(course['live_state'],'after')
        course['rollcall_done'] = bool(campus_rules.tracked(today['today']) and _has_table(conn,'teaching_rollcalls') and
            conn.execute('SELECT 1 FROM teaching_rollcalls WHERE course_id=? AND completed_at IS NOT NULL',
                         (course['id'],)).fetchone())
    return dict(next=upcoming, tracking_open=campus_rules.tracked(today['today']), waiting=waiting[::-1], count=len(groups))


def employer_overview(conn, students, events, day):
    """Share only the day type and attendance totals, never class links or evidence."""
    periods, counts = {}, {}
    for e in events:
        k = counts.setdefault(e['candidate_id'],dict(absent=0,late=0,early=0,pending=0))
        k['absent' if e['kind']=='absence' else e['kind']]+=e['minutes']
        k['pending']+=int(e['justification']=='pending')
    iso = day.isoformat()
    for person in students:
        groups = student_planning_promotions(conn,person['id'])
        person.update(counts=counts.get(person['id'],dict(absent=0,late=0,early=0,pending=0)),
                      promotion_name=groups[0]['nom'] if len(groups)==1 else None,
                      day_type='Planning à confirmer')
        if iso < person['start_date'] or (person['end_date'] and iso>person['end_date']):
            person['day_type']='Hors période d’alternance'
            continue
        if len(groups)!=1:
            continue
        group = groups[0]
        if group['id'] not in periods:
            kind = _day(group,day,*_calendar(conn,group['id']))['kind']
            planned = conn.execute('''SELECT 1 FROM planning_courses c
                        JOIN planning_course_groups g ON g.course_id=c.id
                        WHERE c.date=? AND g.promotion_id=? AND c.kind='course' LIMIT 1''',(iso,group['id'])).fetchone()
            kind = campus_rules.alternance_kind(kind,day,group)
            if planned and kind!='public_holiday':
                kind = 'school'
            periods[group['id']] = {'school':'En formation','company':'En entreprise','holiday':'Vacances',
                                   'closed':'Fermeture','public_holiday':'Jour férié'}.get(kind,'Week-end' if day.weekday()>=5 else 'Planning à venir')
        person['day_type'] = periods[group['id']]
