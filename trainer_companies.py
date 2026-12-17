"""Employer labels for students already authorized by the trainer's roster."""
from datetime import date

from opco_contracts import records_by_student, tables


def _period(start, end):
    try:
        begin = date.fromisoformat(start).strftime('%d/%m/%Y')
        finish = date.fromisoformat(end).strftime('%d/%m/%Y') if end else ''
    except (ValueError,TypeError):
        return ''
    return f'Du {begin} au {finish}' if finish else f'Depuis le {begin}'


def add_employers(conn, students, day):
    # Contact information, birth dates and contract payloads stay out of the
    # template and the course JSON, including when a link comes from an OPCO.
    ids = list(dict.fromkeys(student['id'] for student in students))
    existing = tables(conn)
    links, people = {}, []
    for pos in range(0,len(ids),400):
        batch = ids[pos:pos+400]
        marks = ','.join('?'*len(batch))
        # Portal login status and employment dates are independent.
        if {'companies','company_students'} <= existing:
            for cid, name, start, end, tutor in conn.execute(f"""
                    SELECT s.candidate_id,c.name,s.start_date,s.end_date,s.tutor
                    FROM company_students s JOIN companies c ON c.id=s.company_id
                    WHERE s.candidate_id IN ({marks})
                      AND (s.end_date IS NULL OR s.end_date='' OR s.end_date>=?)""", (*batch, day)):
                if name.strip() and _period(start,end) and (not end or start<=end):
                    links[cid] = dict(name=name, start=start, end=end, tutor=tutor)
        if {'opco_contracts','opco_accounts'} <= existing:
            people.extend(dict(r) for r in conn.execute(f"""
                SELECT id,nom,prenom,date_naissance,bts FROM candidats WHERE id IN ({marks})""", batch))
    records = records_by_student(conn,people) if people else {}
    for student in students:
        cid = student['id']
        direct = links.get(cid)
        choices = []
        if direct:
            choices.append(direct)
        if not direct or direct['start'] > day:
            for record in records.get(cid,[]):
                start, end = record.get('contract_start'),record.get('contract_end')
                name = (record.get('employer_name') or '').strip()
                if (name and record.get('state') in ('accepted','completed') and not record.get('read_warning')
                        and not record.get('rupture_notice') and end and _period(start,end)
                        and start<=end and day<=end and (not record.get('contract_break_date')
                        or record['contract_break_date']>day)):
                    choices.append(dict(name=name,start=start,end=record.get('contract_break_date') or end,tutor=''))
        current = [c for c in choices if c['start']<=day]
        possible = current or choices
        if not possible:
            employer = dict(state='none',name='Aucune entreprise renseignée')
        elif len({c['name'].casefold() for c in possible}) > 1:
            employer = dict(state='check',name='Entreprise à vérifier')
        else:
            c = possible[0]
            employer = dict(state='active' if current else 'future',name=c['name'],
                            period=_period(c['start'],c['end']) if current else
                            'À partir du '+date.fromisoformat(c['start']).strftime('%d/%m/%Y'),
                            tutor=c['tutor'])
        student['employer'] = employer
