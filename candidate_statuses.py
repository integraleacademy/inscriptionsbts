"""Display the current employment situation without changing admission workflows."""
from datetime import date, datetime
from zoneinfo import ZoneInfo
from opco_contracts import records_by_student, tables

EMPLOYMENT_ELIGIBLE = {'validee', 'confirmee', 'reconfirmee', 'reconf_en_cours', 'rentree'}
EMPLOYMENT_STATUS = ('en_entreprise', 'En entreprise', 'green')


def employers_by_student(conn, contracts, today=None):
    """Include every student ID in contracts, even if its list of OPCO records is empty."""
    today = today or datetime.now(ZoneInfo('Europe/Paris')).date()
    current, upcoming = {}, {}

    def add(cid, name, start, end, *, direct=False, break_date=None):
        try:
            first = date.fromisoformat(str(start or '')[:10])
            last = date.fromisoformat(str(end)[:10]) if end else None
            broken = date.fromisoformat(str(break_date)[:10]) if break_date else None
        except ValueError:
            return
        if (last and last < max(today, first)) or (broken and broken <= max(today, first)):
            return
        group = current if first <= today else upcoming
        # A SIRET can confirm an employer even when its name is missing.
        names = group.setdefault(cid, {})
        if name:
            if direct:
                names.clear()
            names.setdefault(name.casefold(), name)

    for cid, items in contracts.items():
        for item in items:
            name = (item.get('employer_name') or '').strip()
            if (item.get('state') == 'accepted' and not item.get('rupture_notice')
                    and (name or item.get('employer_siret'))):
                add(cid, name, item.get('contract_start'), item.get('contract_end'),
                    break_date=item.get('contract_break_date'))

    if {'company_students', 'companies'} <= tables(conn):
        ids = list(contracts)
        for offset in range(0, len(ids), 400):
            batch = ids[offset:offset+400]
            marks = ','.join('?' for _ in batch)
            # School assignments take priority, even with portal access disabled.
            for cid, name, start, end in conn.execute(f'''SELECT s.candidate_id,c.name,s.start_date,s.end_date
                    FROM company_students s JOIN companies c ON c.id=s.company_id
                    WHERE s.candidate_id IN ({marks})''', batch):
                add(cid, (name or '').strip(), start, end, direct=True)

    return {cid: dict(active=cid in current, name=' / '.join(names.values()))
            for cid, names in (upcoming | current).items()}


def annotate_candidate_statuses(conn, rows, today=None):
    eligible = {r['id']: r for r in rows if r.get('statut') in EMPLOYMENT_ELIGIBLE}
    for row in rows:
        row['display_status'] = row.get('statut', '')
        row['display_status_label'] = ''
    if not eligible:
        return rows
    contracts = records_by_student(conn, eligible.values())
    for cid in eligible:
        contracts.setdefault(cid, [])
    for cid, employer in employers_by_student(conn, contracts, today).items():
        if employer['active']:
            eligible[cid].update(display_status=EMPLOYMENT_STATUS[0], display_status_label=EMPLOYMENT_STATUS[1])
    return rows

