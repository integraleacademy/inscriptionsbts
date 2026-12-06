"""Brochure contacts and their transition into the existing admissions directory."""
import re
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

from person_names import first_name, last_name


def phone_key_sql(column):
    # Admissions imports can contain +33, 0033, national or punctuated numbers.
    digits = column
    for char in (' ', '.', '-', '(', ')', '+'):
        digits = f"replace({digits},'{char}','')"
    return (f"CASE WHEN {digits} LIKE '0033%' THEN '0'||substr({digits},5) "
            f"WHEN length({digits})=11 AND {digits} LIKE '33%' THEN '0'||substr({digits},3) "
            f"WHEN {digits} LIKE '00%' THEN substr({digits},3) ELSE {digits} END")


def ensure_schema(conn):
    conn.executescript(f"""
        CREATE TABLE IF NOT EXISTS bts_brochure_contacts (
            email TEXT PRIMARY KEY, nom TEXT NOT NULL, prenom TEXT NOT NULL, tel TEXT NOT NULL,
            converted INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS bts_brochure_requests (
            token TEXT PRIMARY KEY, email TEXT NOT NULL, bts TEXT NOT NULL, requested_at INTEGER NOT NULL,
            downloaded_at INTEGER, sent_at INTEGER, next_attempt INTEGER, attempts INTEGER NOT NULL DEFAULT 0,
            mail_key TEXT NOT NULL, UNIQUE(email,bts)
        );
        CREATE INDEX IF NOT EXISTS brochure_mail_due ON bts_brochure_requests(next_attempt);
        CREATE INDEX IF NOT EXISTS candidats_brochure_email ON candidats(lower(trim(email)));
        CREATE VIEW IF NOT EXISTS bts_brochure_matches AS
            SELECT p.email,c.id AS candidate_id FROM bts_brochure_contacts p JOIN candidats c
                ON lower(trim(c.email))=p.email
            UNION ALL
            SELECT p.email,c.id FROM bts_brochure_contacts p JOIN candidats c
                ON p.nom=c.nom COLLATE NOCASE AND p.prenom=c.prenom COLLATE NOCASE
                AND {phone_key_sql('p.tel')}={phone_key_sql('c.tel')};
        CREATE TRIGGER IF NOT EXISTS brochure_candidate_created AFTER INSERT ON candidats BEGIN
            UPDATE bts_brochure_contacts SET converted=1 WHERE converted=0 AND email IN
                (SELECT email FROM bts_brochure_matches WHERE candidate_id=NEW.id);
        END;
        CREATE TRIGGER IF NOT EXISTS brochure_candidate_changed AFTER UPDATE OF email,tel,nom,prenom ON candidats BEGIN
            UPDATE bts_brochure_contacts SET converted=1 WHERE converted=0 AND email IN
                (SELECT email FROM bts_brochure_matches WHERE candidate_id=NEW.id);
        END;
    """)


def parse_contact(data):
    if not isinstance(data, dict):
        raise ValueError('Vérifiez les quatre champs du formulaire.')
    contact = {}
    for key in ('nom', 'prenom', 'email', 'tel', 'bts'):
        value = data.get(key)
        if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
            raise ValueError('Renseignez votre nom, votre prénom, votre e-mail et votre téléphone.')
        contact[key] = value.strip()
    if any(len(contact[k]) > 80 for k in ('nom', 'prenom')):
        raise ValueError('Le nom et le prénom sont limités à 80 caractères chacun.')
    contact['nom'] = last_name(contact['nom'])
    contact['prenom'] = first_name(contact['prenom'])
    contact['email'] = contact['email'].lower()
    if len(contact['email']) > 254 or not re.fullmatch(r"[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+", contact['email']):
        raise ValueError('Vérifiez votre adresse e-mail.')
    phone = contact['tel']
    if (len(phone) > 30 or not re.fullmatch(r'\+?[0-9 ()\.\-]+', phone)
            or not 8 <= sum(c.isdigit() for c in phone) <= 15):
        raise ValueError('Vérifiez votre numéro de téléphone, indicatif compris si nécessaire.')
    return contact


def save_contact(conn, contact):
    conn.execute("""INSERT INTO bts_brochure_contacts(email,nom,prenom,tel)
        VALUES(:email,:nom,:prenom,:tel) ON CONFLICT(email) DO UPDATE SET
        nom=excluded.nom,prenom=excluded.prenom,tel=excluded.tel""", contact)
    # Includes candidates filed before this feature, imported records and any admission status.
    conn.execute("""UPDATE bts_brochure_contacts SET converted=1 WHERE converted=0 AND email=?
        AND EXISTS(SELECT 1 FROM bts_brochure_matches WHERE email=?)""", (contact['email'], contact['email']))


def paris_stamp(value):
    return datetime.fromtimestamp(value, ZoneInfo('Europe/Paris')).strftime('%d/%m/%Y à %Hh%M')


def prospect_directory(connect):
    with closing(connect()) as conn:
        rows = conn.execute("""SELECT p.email,p.nom,p.prenom,p.tel,r.bts,r.requested_at,r.downloaded_at,
            r.sent_at,r.next_attempt FROM bts_brochure_contacts p JOIN bts_brochure_requests r USING(email)
            WHERE p.converted=0 ORDER BY r.requested_at DESC,r.bts""").fetchall()
    contacts = {}
    for row in rows:
        contact = contacts.setdefault(row['email'], dict(email=row['email'], nom=row['nom'], prenom=row['prenom'],
                                                          tel=row['tel'], requests=[]))
        contact['requests'].append(dict(bts=row['bts'], requested=paris_stamp(row['requested_at']),
                                        downloaded=paris_stamp(row['downloaded_at']) if row['downloaded_at'] else '',
                                        sent=bool(row['sent_at']), pending=row['next_attempt'] is not None))
    return list(contacts.values())
