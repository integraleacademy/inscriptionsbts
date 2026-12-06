"""Admission campaign dates and cohort identity (independent of calendar year)."""
from datetime import datetime, timezone
import re
from zoneinfo import ZoneInfo

ADMISSION_YEAR = 2027
OPENS_AT = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
OPENING_LABEL = "1er décembre 2026 à 10 h (heure de Paris)"
BACHELOR_YEAR = 2027
BACHELOR_OPENS_AT = datetime(BACHELOR_YEAR, 1, 10, tzinfo=ZoneInfo("Europe/Paris"))
BACHELOR_OPENING_LABEL = "10 janvier 2027"
BACHELOR_PERIOD = "Du 1er septembre 2027 au 31 août 2028, avec juillet et août en entreprise"


def bachelor_is_open(now=None):
    return (now or datetime.now(timezone.utc)) >= BACHELOR_OPENS_AT


def campaign_is_open(now=None):
    now = now or datetime.now(timezone.utc)
    return now >= OPENS_AT


def candidate_year(candidate):
    row = dict(candidate or {})
    year = row.get("rentree_annee")
    if str(year).isdigit():
        return int(year)
    match = re.match(r"(20\d{2})BTS", str(row.get("numero_dossier") or ""))
    return int(match.group(1)) if match else 2026
