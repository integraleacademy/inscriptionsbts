"""Student-only course details, rebuilt from the current identity and register."""
import campus_rules
import json
import os
import re
from planning_years import periods
from subject_catalog import study_year
from urllib.parse import urlsplit


def zoom_url(value):
    value = str(value or '').strip()
    parsed = urlsplit(value)
    if not value:
        return ''
    host = (parsed.hostname or '').lower()
    if (len(value) > 2000 or parsed.scheme != 'https' or parsed.username or parsed.password
            or parsed.port not in (None, 443) or any(ord(c) < 33 for c in value)
            or not any(host == domain or host.endswith('.'+domain) for domain in ('zoom.us', 'zoom.com', 'zoomgov.com'))):
        raise ValueError('Ajoutez un lien de réunion Zoom valide commençant par https://.')
    return value


def promotion_room(group, day):
    """Select the room for the lesson date, including annual changes inside one cohort."""
    if not group or not day:
        return None
    period = next((p for p in periods(group) if p['start_date']<=day<=p['end_date']), None)
    if not period:
        return None
    year = study_year(group,period)
    if year not in (1,2) or (not group.get('niveau') and len(periods(group))==1):
        return None
    name = f"{group['bts']}-{year}"
    try:
        link, code = json.loads(os.environ.get('BTS_STUDENT_ZOOM_ROOMS','{}'))[name]
        link = zoom_url(link)
        if link and isinstance(code,str) and re.fullmatch(r'[0-9]{6}',code):
            return dict(url=link,code=code,year=year)
    except (ValueError,TypeError,KeyError):
        pass
    return None


def student_details(conn, candidate_id, course, groups=None):
    """Call only after authorizing access to this course. Never assume presence."""
    if course.get('kind')=='event':
        return dict(zoom_url='',attendance_status='not_applicable',attendance_label='Événement ponctuel · hors volume matière',late_minutes=0)
    columns = {r[1] for r in conn.execute('PRAGMA table_info(candidats)')}
    row = conn.execute('SELECT mode FROM candidats WHERE id=?', (candidate_id,)).fetchone() if 'mode' in columns else None
    link, code = '', ''
    if row and row['mode'] == 'distanciel':
        if groups is None:
            from planning_portal import student_planning_promotions
            groups = student_planning_promotions(conn,candidate_id)
        room = promotion_room(groups[0],course.get('date')) if len(groups)==1 else None
        if room:
            link,code = room['url'],room['code']
        else:
            try:
                link = zoom_url(course.get('zoom_url'))
            except ValueError:
                pass
    if not campus_rules.tracked(course['date']):
        return dict(zoom_url=link,zoom_code=code,attendance_status='not_applicable',attendance_label='',late_minutes=0)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    status, minutes = 'unrecorded', 0
    if 'teaching_attendance' in tables:
        call = conn.execute('''SELECT a.status,a.late_minutes FROM teaching_attendance a
            JOIN teaching_rollcalls r ON r.course_id=a.course_id
            WHERE a.course_id=? AND a.candidate_id=? AND r.completed_at IS NOT NULL''',
            (course['id'], candidate_id)).fetchone()
        if call:
            status, minutes = call['status'], call['late_minutes']
    # Administrative corrections in the attendance register take precedence.
    if 'student_attendance' in tables:
        events = conn.execute('''SELECT kind,start_min,end_min FROM student_attendance
            WHERE candidate_id=? AND date=? AND deleted=0 AND start_min<? AND end_min>?''',
            (candidate_id, course['date'], course['end_min'], course['start_min'])).fetchall()
        if any(e['kind'] == 'absence' for e in events):
            status = 'absent'
        elif events:
            status = 'late'
            minutes = sum(min(e['end_min'],course['end_min'])-max(e['start_min'],course['start_min']) for e in events)
        elif status in ('absent', 'late'):
            # A removed/moved event is a correction, not a continuing absence.
            status, minutes = 'unrecorded', 0
    label = {'present':'Présent', 'absent':'Absent', 'late':'En retard', 'unrecorded':'Appel non renseigné'}[status]
    return dict(zoom_url=link, zoom_code=code, attendance_status=status, attendance_label=label, late_minutes=minutes)
