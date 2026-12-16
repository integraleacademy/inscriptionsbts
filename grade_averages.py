"""One weighting rule for reports, the student portal and admin records."""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
import json


def counted(grade):
    return (grade['status'] == 'graded' and grade['score'] is not None
            and 0 <= grade['score'] <= grade['scale']
            and grade['scale'] > 0 and grade['coefficient'] > 0)


def weighted(pairs):
    points = weight = Decimal(0)
    for value, coef in pairs:
        if value is not None and coef > 0:
            points += value * coef
            weight += coef
    return points / weight if weight else None


def subject_average(grades):
    return weighted((Decimal(str(g['score'])) * 20 / Decimal(str(g['scale'])),
                     Decimal(str(g['coefficient']))) for g in grades if counted(g))


def rules(conn, code):
    """Use the diploma's own settings even for subjects shared between BTSs."""
    rows = conn.execute('''SELECT d.subject_id, d.data FROM planning_subject_diplomas d
                           WHERE d.diploma_code=?''', ((code or '').strip().upper(),))
    return {row['subject_id']: json.loads(row['data']) for row in rows}


def subject_rule(details):
    value = details.get('coefficient')
    # A missing coefficient is provisional. An explicit zero must stay zero.
    missing = value is None and not details.get('optional')
    coef = Decimal(str(value)) if value is not None else Decimal(1 if missing else 0)
    label = format(coef, 'f')
    if '.' in label:
        label = label.rstrip('0').rstrip('.')
    label = label.replace('.', ',')
    return dict(coefficient=coef, coef_label=label, display_coef=label + ('*' if missing else ''),
                provisional=missing, exam_unit=details.get('exam_unit', ''))


def overall(rows):
    # No rounding of the subject results, and no reuse of the homework weights.
    return weighted((row['average'], row['subject']['coefficient']) for row in rows)


def cumulative(conn, code, grades):
    """Published grades across all terms, grouped by the student's subject."""
    grouped = defaultdict(list)
    for grade in grades:
        if counted(grade):
            grouped[grade['subject_id']].append(grade)
    if not grouped:
        return None
    data = rules(conn, code)
    result = overall(dict(subject=subject_rule(data.get(sid, {})), average=subject_average(items))
                     for sid, items in grouped.items())
    if result is not None:
        return float(result.quantize(Decimal('.01'), rounding=ROUND_HALF_UP))
