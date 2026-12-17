"""Attendance figures shared by the student, employer and administration views."""


def duration(minutes):
    return f'{minutes//60} h {minutes%60:02d}'


def totals(rows):
    """Only absence minutes contribute to the justification breakdown."""
    labels = {'absence': 'Total des absences', 'justified': 'Absences justifiées',
              'unjustified': 'Absences injustifiées', 'pending': 'Absences en attente',
              'late': 'Retards', 'early': 'Départs anticipés'}
    result = {k: dict(label=v, count=0, minutes=0) for k,v in labels.items()}
    for event in rows:
        kind = event['kind']
        minutes = event['minutes'] if 'minutes' in event else event['end_min']-event['start_min']
        keys = (kind, event['justification']) if kind=='absence' else (kind,)
        for key in keys:
            result[key]['count'] += 1
            result[key]['minutes'] += minutes
    for item in result.values():
        item['duration'] = duration(item['minutes'])
    return result
