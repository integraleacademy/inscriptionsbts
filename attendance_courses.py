"""Find courses for already-authorized attendance events, without exposing other groups."""
from collections import defaultdict

from person_names import person_name
from planning import _clock, _has_table


def attach_courses(conn, events):
    from gradebook import student_groups
    from planning_portal import student_planning_promotions

    by_student = defaultdict(list)
    for event in events:
        event['courses'] = []
        by_student[event['candidate_id'], event.get('historical', False)].append(event)
    if not by_student or not _has_table(conn, 'trainers'):
        return
    has_calls = _has_table(conn, 'teaching_attendance')
    for (cid, historical), items in by_student.items():
        # Imported second years use the original intake, just as on the history page.
        groups = student_groups(conn, cid) if historical else student_planning_promotions(conn, cid)
        if len(groups) != 1:
            continue
        pid = groups[0]['id']
        first = min(e['date'] for e in items)
        last = max(e.get('end_day', e['date']) for e in items)
        calls = {}
        if has_calls and not historical:
            calls = {r['course_id']:r['event_id'] for r in conn.execute(
                'SELECT course_id,event_id FROM teaching_attendance WHERE candidate_id=? AND event_id IS NOT NULL', (cid,))}
        # A shared lesson can have a different subject for each promotion.
        rows = conn.execute("""SELECT c.id,c.date,c.start_min,c.end_min,s.name,t.nom,t.prenom
            FROM planning_courses c
            LEFT JOIN planning_course_groups g ON g.course_id=c.id AND g.promotion_id=?
            LEFT JOIN planning_subjects s ON s.id=COALESCE(g.subject_id,c.subject_id) AND s.promotion_id=?
            LEFT JOIN trainers t ON t.id=c.trainer_id
            WHERE (g.course_id IS NOT NULL OR c.promotion_id=?) AND c.kind='course'
              AND c.date BETWEEN ? AND ?
            ORDER BY c.date,c.start_min,c.end_min,c.id""", (pid,pid,pid,first,last))
        lessons = [dict(id=r['id'], date=r['date'], begin=r['start_min'], finish=r['end_min'],
                        start=_clock(r['start_min']), end=_clock(r['end_min']),
                        subject=r['name'] or 'Matière non renseignée',
                        trainer=person_name(r['nom'],r['prenom']) or 'Formateur non renseigné')
                   for r in rows]
        for event in items:
            start, end = event['date'], event.get('end_day', event['date'])
            # Half-open intervals exclude adjacent classes. Keep all covered sessions
            # for a manual or multi-day absence, but prefer the exact roll-call link.
            covered = [c for c in lessons if start <= c['date'] <= end
                       and (c['date'] != start or c['finish'] > event['start_min'])
                       and (c['date'] != end or c['begin'] < event['end_min'])]
            direct = [c for c in covered if calls.get(c['id']) == event['id']]
            event['courses'] = direct or covered
