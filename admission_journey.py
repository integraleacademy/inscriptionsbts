"""Dated admission milestones shared by the personal link and its admin preview."""
from datetime import date, datetime, timedelta, timezone
import json
from zoneinfo import ZoneInfo

from campaign import ADMISSION_YEAR, candidate_year
from training_programs import is_bts_program

PARIS = ZoneInfo('Europe/Paris')
STEPS = (
    ('received', 'Candidature reçue'),
    ('review', 'Analyse de ton dossier'),
    ('validated', 'Candidature validée'),
    ('confirmed', 'Inscription confirmée'),
    ('reconfirmed', 'Présence confirmée pour la rentrée'),
    ('welcome', 'Bienvenue à Intégrale Academy'),
)
STATUS_STEP = {'preinscription': 1, 'validee': 3, 'confirmee': 4,
               'reconf_en_cours': 4, 'reconfirmee': 5, 'rentree': 6}
COMMISSION_REFERENCE = date(2026, 12, 16)


def admission_day(value):
    """Use the Paris calendar day, including for the app's historical UTC timestamps."""
    value = str(value or '').strip()
    if not value:
        return None
    try:
        if '/' in value:
            return datetime.strptime(value, '%d/%m/%Y').date()
        if len(value) == 10:
            return date.fromisoformat(value)
        stamp = datetime.fromisoformat(value)
        return (stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)).astimezone(PARIS).date()
    except (ValueError, OverflowError):
        return None


def confirmed_enrollment(status, confirmed=None, reconfirmed=None):
    if status == 'docs_non_conformes':
        return bool(confirmed or reconfirmed)
    return status in ('confirmee', 'reconf_en_cours', 'reconfirmee', 'rentree')


def recorded_dates(conn, row):
    dates = {}
    for event in conn.execute('''SELECT type, payload, created_at FROM logs
            WHERE (candidat_id=? OR cid=?) AND type IN ('PREINSCRIPTION_RECU','CANDIDATURE_RECUE',
                'CREATION_MANUELLE','IMPORT_INSCRIPTION','STATUT_CHANGE','DOCS_RENVOYES','MAIL_ENVOYE')''', (row['id'], row['id'])):
        kind, payload, when = event
        day = admission_day(when)
        if not day:
            continue
        if kind == 'DOCS_RENVOYES':
            dates['review_restart'] = max(dates.get('review_restart', day), day)
            continue
        if kind in ('PREINSCRIPTION_RECU', 'CANDIDATURE_RECUE'):
            key = 'preinscription'
        else:
            try:
                details = json.loads(payload or '{}')
            except (TypeError, ValueError):
                continue
            if not isinstance(details, dict):
                continue
            if kind == 'MAIL_ENVOYE':
                if details.get('type') != 'bienvenue':
                    continue
                key = 'rentree'
            else:
                key = details.get('statut')
                if kind == 'STATUT_CHANGE' and key == 'preinscription':
                    dates['review_restart'] = max(dates.get('review_restart', day), day)
        if isinstance(key, str) and key in STATUS_STEP:
            # Show the current request when the school has asked for reconfirmation more than once.
            choose = max if key == 'reconf_en_cours' else min
            dates[key] = choose(dates.get(key, day), day)
    for key, column in (('preinscription', 'created_at'), ('validee', 'date_validee'),
                        ('confirmee', 'date_confirmee'), ('reconfirmee', 'date_reconfirmee')):
        day = admission_day(row.get(column))
        if day and (key not in dates or day < dates[key]):
            dates[key] = day
    return dates


def review_day(row, dates):
    return admission_day(row.get('review_started_at')) or dates.get('review_restart') or dates.get('preinscription')


def scheduled_commission(row, dates):
    if row.get('bts_duplicate_of') or row.get('statut') != 'preinscription' or not is_bts_program(row.get('bts')) or candidate_year(row) < ADMISSION_YEAR:
        return None
    opened = review_day(row, dates)
    if not opened or any(dates.get(key) for key in ('validee', 'confirmee', 'reconfirmee', 'rentree')):
        return None
    return opened + timedelta(days=(COMMISSION_REFERENCE - opened).days % 14)


def admission_journey(conn, row, today=None):
    status = (row.get('statut') or '').lower()
    dates = recorded_dates(conn, row)
    enrolled = confirmed_enrollment(status, dates.get('confirmee'), dates.get('reconfirmee'))
    completed = STATUS_STEP.get(status)
    if completed is None:
        completed = max((STATUS_STEP[key] for key in dates if key in STATUS_STEP), default=1)
    # Promotions are assigned later in admission and might not exist on an older database.
    start = None
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='student_promotions'").fetchone():
        promotion = conn.execute('''SELECT p.date_debut FROM student_promotions s JOIN promotions p ON p.id=s.promotion_id
                                  WHERE s.candidate_id=?''', (row['id'],)).fetchone()
        start = admission_day(promotion[0]) if promotion else None
    today = today or datetime.now(PARIS).date()
    if completed >= 5 and status != 'annulee' and ('rentree' in dates or (start and start <= today)):
        completed = 6
    welcome = dates.get('rentree') or (start if status != 'annulee' else None)
    days = [dates.get('preinscription'), review_day(row, dates), dates.get('validee'),
            dates.get('confirmee'), dates.get('reconfirmee'), welcome]
    current = {'preinscription': 2, 'validee': 4, 'reconf_en_cours': 5}.get(status)
    if status == 'docs_non_conformes' and completed == 1:
        current = 2
    steps = []
    for number, (key, title) in enumerate(STEPS, start=1):
        state = 'done' if number <= completed else 'active' if number == current else 'pending'
        day = days[number - 1] if state == 'done' or key in ('review', 'welcome') else None
        prefix = 'Analyse ouverte le' if key == 'review' else ''
        if key == 'reconfirmed' and state == 'active':
            day, prefix = dates.get('reconf_en_cours'), 'Demandée le'
        if key == 'welcome' and state != 'done' and day:
            prefix = 'Rentrée prévue le'
        steps.append(dict(key=key, title=title, state=state, day=day, prefix=prefix))
    return dict(steps=steps, completed=completed, enrolled=enrolled, commission=scheduled_commission(row, dates))
