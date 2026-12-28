"""Private alternance calendar. Read only the current student's assigned group."""
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
import re

from planning import _calendar, _day, _has_table
from planning_holidays import public_holiday_name
from planning_portal import student_planning_promotions
from planning_years import periods
from subject_catalog import study_year


# Publication hold only. The underlying timetable and contract dates remain intact.
WITHHELD_SCHOOL_YEARS = {(2027, 2028)}


@dataclass(frozen=True)
class Year:
    number: int
    start: date
    end: date
    days: dict

    @property
    def label(self):
        return f'{self.start.year} – {self.end.year}' if self.start.year != self.end.year else str(self.start.year)


@dataclass(frozen=True)
class Calendar:
    code: str
    start: date
    end: date
    pages: list
    missing_years: tuple

    @property
    def span(self):
        return f'{self.pages[0].start.year}-{self.pages[-1].end.year}'

    @property
    def label(self):
        return self.span.replace('-', '–')

    @property
    def note(self):
        if self.missing_years:
            return 'Calendrier non renseigné pour ' + ', '.join(self.missing_years) + '.'
        return ''


@dataclass(frozen=True)
class Placement:
    company: str = ''
    start: date | None = None
    end: date | None = None
    hours: int | None = None
    rncp: str = ''


def _date(value):
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def student_placement(conn, row, calendar):
    """Only allow dates from a single verified contract. A company link is not a contract."""
    from opco_contracts import records_by_student
    contracts = []
    for item in records_by_student(conn, [row]).get(row['id'], []):
        start, end = _date(item.get('contract_start')), _date(item.get('contract_end'))
        if (item.get('state') in ('accepted', 'completed') and not item.get('contract_break_date')
                and not item.get('read_warning') and start and end and start <= end
                and start <= calendar.end and end >= calendar.start):
            contracts.append((item, start, end))
    if len(contracts) == 1:
        item, start, end = contracts[0]
        rncp = re.fullmatch(r'(?:RNCP\s*)?(\d{4,6})', str(item.get('rncp') or '').strip(), re.I)
        hours = item.get('training_hours')
        hours = int(hours) if isinstance(hours, (int, float)) and 0 < hours <= 10000 and hours == int(hours) else None
        return Placement(item.get('employer_name') or '', start, end, hours, rncp[1] if rncp else '')
    if _has_table(conn, 'company_students') and _has_table(conn, 'companies'):
        companies = conn.execute('''SELECT DISTINCT c.name FROM company_students s JOIN companies c ON c.id=s.company_id
            WHERE s.candidate_id=? AND s.start_date<=? AND (s.end_date IS NULL OR s.end_date>=?)''',
            (row['id'], calendar.end.isoformat(), calendar.start.isoformat())).fetchall()
        if len(companies) == 1:
            return Placement(companies[0][0])
    return Placement()


def _course_dates(conn, group):
    # Include shared lessons, never events, trainer data, room details or other students.
    return {r[0] for r in conn.execute('''SELECT date FROM planning_courses
        WHERE promotion_id=? AND kind='course'
        UNION SELECT c.date FROM planning_course_groups g
        JOIN planning_courses c ON c.id=g.course_id
        WHERE g.promotion_id=? AND c.kind='course' ''', (group, group))}


def student_calendar(conn, candidate_id):
    """Return no document for an unassigned, inactive or empty planning."""
    if not _has_table(conn, 'student_promotions') or not _has_table(conn, 'planning_calendar_rules'):
        return None
    groups = student_planning_promotions(conn, candidate_id)
    if len(groups) != 1:
        return None
    group = groups[0]
    start, end = _date(group['date_debut']), _date(group['date_fin'])
    if not start or not end or not (1900 <= start.year <= end.year <= 2200 and 0 <= (end-start).days <= 1095):
        return None
    rules, exceptions = _calendar(conn, group['id'])
    courses = _course_dates(conn, group['id'])
    exceptions = {entry['date']: entry for entry in exceptions}
    years = periods(group)
    pages, missing = [], []
    for period in years:
        first = date.fromisoformat(period['start_date'])
        last = date.fromisoformat(period['end_date'])
        number = study_year(group, period)
        # Each landscape sheet covers twelve months, including the summer break.
        begin = first.replace(day=1)
        finish = begin.replace(year=begin.year+1) - timedelta(days=1)
        if last > finish:
            finish = last.replace(day=monthrange(last.year, last.month)[1])
        # Match the displayed sheet even when a group starts before September.
        if (begin.year, finish.year) in WITHHELD_SCHOOL_YEARS:
            continue
        days = {}
        for offset in range((finish-begin).days+1):
            day = begin + timedelta(days=offset)
            key = day.isoformat()
            if day < first or day > last:
                kind = 'outside'
            elif public_holiday_name(day):
                kind = 'public_holiday'
            elif key in courses:
                kind = 'school'
            elif key in exceptions:
                kind = exceptions[key]['kind']
            else:
                kind = _day(group, day, rules, ())['kind']
            if day.weekday() >= 5 and kind in ('public_holiday', 'unconfigured'):
                kind = 'weekend'
            days[day] = kind
        if not {'school', 'company'}.intersection(days.values()) and not (
                'closed' in days.values() and 'unconfigured' not in days.values()):
            missing.append(f'{begin.year}–{finish.year}')
            continue
        # Fill only unclassified weekdays in a published year, after honoring exceptions.
        days = {day: 'company' if kind=='unconfigured' else kind for day,kind in days.items()}
        pages.append(Year(number, begin, finish, days))
    if not any({'school', 'company'}.intersection(p.days.values()) for p in pages):
        return None
    return Calendar(group['bts'], start, end, pages, tuple(missing))
