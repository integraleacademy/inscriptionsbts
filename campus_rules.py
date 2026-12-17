"""Shared publication rules for campus records. Original rows are preserved."""
TRACKING_START = '2027-01-01'


def tracked(day):
    return bool(day and day >= TRACKING_START)


def school_year_start(today):
    """Campus school years run from September through August (Paris date)."""
    from datetime import date
    day = date.fromisoformat(today)
    return date(day.year - (day.month < 9), 9, 1).isoformat()


def employer_records_start(grant, today):
    """Extend only a current employer's marks and attendance to this school year.

    Keep earlier days already covered by the contract. The date comes from
    the server, never from a requested semester, month or planning date.
    """
    start = grant['start_date']
    if not start or start > today or (grant['end_date'] and grant['end_date'] < today):
        return None
    return min(start, school_year_start(today))


def alternance_kind(kind, day, promotion):
    """Fill unknown business days, only inside the actual teaching periods."""
    if kind != 'unconfigured' or day.weekday() >= 5:
        return kind
    from planning_years import periods
    iso = day.isoformat()
    if any(p['start_date'] <= iso <= p['end_date'] for p in periods(promotion)):
        return 'company'
    return kind


def portal_time(zone):
    """The admin test clock is scoped to the current request only."""
    from datetime import datetime
    from flask import g, has_request_context
    if has_request_context() and getattr(g, 'campus_test_time', None):
        return g.campus_test_time.astimezone(zone)
    return datetime.now(zone)
