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
    code = (code or '').strip().upper()
    rows = conn.execute('''SELECT d.subject_id, d.data, s.name FROM planning_subject_diplomas d
                           JOIN planning_subject_catalog s ON s.id=d.subject_id
                           WHERE d.diploma_code=?''', (code,))
    return {r['subject_id']: subject_rule(json.loads(r['data']), code, r['name']) for r in rows}


def subject_rule(details, code='', name=''):
    value = details.get('coefficient')
    # A missing coefficient is provisional. An explicit zero must stay zero.
    missing = value is None and not details.get('optional')
    coef = Decimal(str(value)) if value is not None else Decimal(1 if missing else 0)
    label = format(coef, 'f')
    if '.' in label:
        label = label.rstrip('0').rstrip('.')
    label = label.replace('.', ',')
    unit = (details.get('exam_unit') or '').strip().upper()
    # BTS CI U4 is taught in two languages. Older English entries have no unit.
    # Never infer a common exam from equal coefficients alone.
    shared = code == 'CI' and coef == 7 and (unit == 'U4' or (
        not unit and ' '.join(name.casefold().split()) in {
            'relation commerciale interculturelle', 'relation commerciale interculturelle en anglais'}))
    return dict(coefficient=coef, coef_label=label, display_coef=label + ('*' if missing else ''),
                provisional=missing, exam_unit=unit, shared_unit='U4' if shared else '')


def exam_results(rows):
    """Return the overall mark and any shared units, without rounding between stages."""
    exams, units = [], {}
    for row in rows:
        subject = row['subject']
        unit = subject['shared_unit']
        if unit:
            parts = units.setdefault(unit, dict(coefficient=subject['coefficient'], marks=[]))
            parts['marks'].append(row['average'])
        else:
            exams.append((row['average'], subject['coefficient']))
    for parts in units.values():
        # Each graded component counts equally, regardless of its homework count.
        parts['average'] = weighted((mark, 1) for mark in parts.pop('marks'))
        exams.append((parts['average'], parts['coefficient']))
    return weighted(exams), units


def cumulative(conn, code, grades):
    """Published grades across all terms, grouped by the student's subject."""
    grouped = defaultdict(list)
    for grade in grades:
        if counted(grade):
            grouped[grade['subject_id']].append(grade)
    if not grouped:
        return None
    data = rules(conn, code)
    result, _ = exam_results(dict(subject=data.get(sid) or subject_rule({}), average=subject_average(items))
                             for sid, items in grouped.items())
    if result is not None:
        return float(result.quantize(Decimal('.01'), rounding=ROUND_HALF_UP))
