"""Shared publication rules for campus records. Original rows are preserved."""
TRACKING_START = '2027-01-01'


def tracked(day):
    return bool(day and day >= TRACKING_START)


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
