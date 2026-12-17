"""Reconcile the November group with school records, without changing registrations on GET."""
from collections import Counter
from datetime import date
import json
import secrets

from campaign import candidate_year
from campus_rules import school_year_start
from london_mobility import DEFAULT_MOBILITY_START as START, DEFAULT_MOBILITY_END as END, stamp
from opco_contracts import records_by_student, tables
from promotions import placement_year
from training_programs import BTS_LABELS

SCHOOL_YEAR = int(school_year_start(START)[:4])
INTAKE = SCHOOL_YEAR - 1
ENROLLED = ('confirmee', 'reconfirmee', 'rentree')


def school_group(student, promotion):
    """Use the level at travel, including next year's progression from first year."""
    if student['bts_duplicate_of']:
        return 'outside', 'Dossier en double'
    if student['statut'] not in ENROLLED:
        return 'outside', 'Inscription scolaire non active'
    if student['bts'] not in BTS_LABELS:
        return 'outside', 'Formation hors BTS'
    if student['mode'] == 'distanciel':
        return 'outside', 'Cours à distance'
    intake = candidate_year(student)
    if promotion and promotion['active']:
        if promotion['bts'] != student['bts']:
            return 'review', 'Formation et promotion différentes'
        first, last = promotion['date_debut'], promotion['date_fin']
        level = promotion['niveau']
        if not promotion['needs_setup'] and first and last and level in (1, 2):
            if first > START:
                return 'outside', 'Promotion postérieure au séjour'
            if level == 2:
                if last < END:
                    return 'outside', 'Deuxième année terminée avant le retour'
                # Includes direct entry into a dated second-year class.
                intake = INTAKE
            elif first[:4] != str(INTAKE):
                return 'outside', 'Hors deuxième année en novembre 2027'
            elif intake != INTAKE:
                return 'review', 'Rentrée et promotion à vérifier'
        elif placement_year(promotion) != intake:
            return 'review', 'Rentrée et promotion à vérifier'
    if intake != INTAKE:
        return 'outside', 'Hors deuxième année en novembre 2027'
    if student['mode'] != 'presentiel':
        return 'review', 'Présentiel à confirmer'
    return 'expected', ''


def covers(start, end):
    try:
        return (date.fromisoformat(start).isoformat() <= START
                and (not end or date.fromisoformat(end).isoformat() >= END))
    except (ValueError, TypeError):
        return False


def employment(link, records):
    """A portal login is not required. Never infer an employer from application free text."""
    name = (link or {}).get('name') or ''
    matching = []
    issues = []
    for item in records:
        if item.get('state') in ('draft', 'cancelled', 'refused'):
            continue
        if not covers(item.get('contract_start'), item.get('contract_end')):
            issues.append('Contrat hors des dates du séjour')
            continue
        if item.get('state') == 'broken' or item.get('rupture_notice') or (
                item.get('contract_break_date') and item['contract_break_date'] <= END):
            issues.append('Rupture de contrat à vérifier')
        elif item.get('state') not in ('accepted', 'completed'):
            issues.append('Contrat à confirmer')
        elif item.get('read_warning') or not (item.get('employer_name') or item.get('employer_siret')):
            issues.append('Données du contrat à vérifier')
        else:
            matching.append(item)
    if len(matching) > 1:
        return 'review', name, 'Plusieurs contrats couvrent le séjour'
    if matching:
        item = matching[0]
        if link and link.get('siret') and item.get('employer_siret') and link['siret'] != item['employer_siret']:
            return 'review', name, 'Entreprises différentes sur la fiche et le contrat'
        name = name or item.get('employer_name') or 'Entreprise identifiée par le contrat'
    if link:
        if not name.strip() or not covers(link['start_date'], link['end_date']):
            return 'review', name, 'Vérifier les dates du rattachement à l’entreprise'
        if not matching and 'Rupture de contrat à vérifier' in issues:
            return 'review', name, 'Rupture de contrat à vérifier'
        return 'expected', name, 'Entreprise rattachée'
    if matching:
        return 'expected', name, 'Contrat d’apprentissage'
    if issues:
        return 'review', next((x['employer_name'] for x in records if x.get('employer_name')), ''), issues[0]
    return 'unlinked', '', 'Aucune entreprise rattachée ni contrat confirmé'


def roster(conn):
    """Read each source in bulk. Only send names, programs and employer labels to the UI."""
    existing = tables(conn)
    students = [dict(r) for r in conn.execute("""
        SELECT c.id,c.nom,c.prenom,c.bts,c.statut,c.mode,c.rentree_annee,c.numero_dossier,
               c.bts_duplicate_of,c.date_naissance,v.statut AS registration
        FROM candidats c LEFT JOIN voyage_londres_inscriptions v ON v.candidat_id=c.id
        WHERE v.id IS NOT NULL OR (c.statut IN (?,?,?) AND c.bts_duplicate_of IS NULL
              AND COALESCE(c.mode,'')<>'distanciel')
        ORDER BY c.nom COLLATE NOCASE,c.prenom COLLATE NOCASE,c.id""", ENROLLED)]
    promotions = {}
    if {'promotions', 'student_promotions'} <= existing:
        promotions = {r['candidate_id']: dict(r) for r in conn.execute("""
            SELECT sp.candidate_id,p.bts,p.nom,p.niveau,p.rentree_annee,p.date_debut,
                   p.date_fin,p.active,p.needs_setup FROM student_promotions sp
            JOIN promotions p ON p.id=sp.promotion_id""")}
    links = {}
    if {'company_students', 'companies'} <= existing:
        links = {r['candidate_id']: dict(r) for r in conn.execute("""
            SELECT s.candidate_id,e.name,e.siret,s.start_date,s.end_date FROM company_students s
            JOIN companies e ON e.id=s.company_id""")}
    settings = {}
    if 'london_mobility_settings' in existing:
        settings = {r[0]: (r[1], r[2]) for r in conn.execute("""
            SELECT candidate_id,json_extract(payload,'$.mobility_start'),json_extract(payload,'$.mobility_end')
            FROM london_mobility_settings WHERE json_valid(payload)""")}
    for s in students:
        s['scope'], s['reason'] = school_group(s, promotions.get(s['id']))
    students = [s for s in students if s['registration'] or s['scope'] != 'outside']
    contracts = records_by_student(conn, students)
    group = {}
    for student in students:
        cid = student['id']
        scope, reason = student['scope'], student['reason']
        check, employer, note = employment(links.get(cid), contracts.get(cid, []))
        if scope == 'expected':
            scope, reason = check, note
        elif scope == 'review' and not employer and check == 'unlinked' and not student['registration']:
            continue
        if scope == 'expected' and cid in settings and settings[cid] != (START, END):
            scope, reason = 'review', 'Dates personnalisées à vérifier'
        if student['registration'] == 'annulee':
            scope, reason = 'cancelled', 'Inscription annulée'
        group[cid] = dict(candidat_id=cid, nom=student['nom'], prenom=student['prenom'],
                          mode=student['mode'], bts=student['bts'], employer=employer,
                          scope=scope, roster_reason=reason, registration=student['registration'])
    return group


def add_missing(conn, ids):
    """Revalidate the exact selection under a write lock. Never reactivate a cancellation."""
    conn.execute('BEGIN IMMEDIATE')
    group = roster(conn)
    if any(cid not in group or group[cid]['scope'] != 'expected' for cid in ids):
        conn.rollback()
        return None
    now = stamp()
    missing = [cid for cid in ids if group[cid]['registration'] is None]
    conn.executemany("""INSERT INTO voyage_londres_inscriptions
        (id,candidat_id,created_at,updated_at) VALUES (?,?,?,?)""",
        [(secrets.token_hex(16), cid, now, now) for cid in missing])
    conn.executemany("""INSERT INTO logs(id,candidat_id,numero_dossier,type,payload,created_at)
        SELECT ?,id,numero_dossier,?,?,? FROM candidats WHERE id=?""",
        [(secrets.token_hex(16), 'Inscription au voyage à Londres', json.dumps({'debut': START, 'fin': END}),
          now, cid) for cid in missing])
    conn.commit()
    return len(missing)


def overview(conn):
    """Aggregate readiness check for a release, without student or company identifiers."""
    group = roster(conn).values()
    return {
        'expected': dict(Counter(r['bts'] for r in group if r['scope'] == 'expected')),
        'missing': dict(Counter(r['bts'] for r in group if r['scope'] == 'expected' and not r['registration'])),
        'registered': dict(Counter(r['scope'] for r in group if r['registration'] == 'active')),
        'review': dict(Counter(r['roster_reason'] for r in group if r['scope'] == 'review')),
        'unlinked': sum(r['scope'] == 'unlinked' for r in group),
        'cancelled': sum(r['scope'] == 'cancelled' for r in group),
    }
