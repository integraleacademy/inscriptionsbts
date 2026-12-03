"""Read the archived outgoing mail for one candidate's dossier."""
import json
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from flask import render_template

from email_archive import archived_body, brevo_original, preview_html
from person_names import person_name


def history(conn, row, preview_key=None):
    """Only load a message's HTML when the reader opens that particular preview."""
    entries = []
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    def add(when, subject, source, recipient='', body='', files=(), **details):
        if preview_key is not None and details.get('key') != preview_key:
            return
        try:
            stamp = datetime.fromisoformat(str(when).replace('Z', '+00:00'))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            stamp = stamp.astimezone(ZoneInfo('Europe/Paris'))
        except (ValueError, OverflowError):
            stamp = None
        entries.append(dict(order=stamp.timestamp() if stamp else 0, day=stamp.date() if stamp else None,
                            date=stamp.strftime('%d/%m/%Y à %H:%M') if stamp else 'Date inconnue',
                            subject=subject, source=source, recipient=recipient, body=body, files=files, **details))

    titles = {'accuse_reception': 'Accusé de réception de la pré-inscription',
              'inscription_confirmee': 'Inscription confirmée', 'reconfirmation_validee': 'Reconfirmation validée'}
    for event in conn.execute("""SELECT rowid, type, payload, created_at, email_html IS NOT NULL AS has_html,
            CASE WHEN 'd-' || rowid = ? THEN email_html END AS html
            FROM logs WHERE (candidat_id=? OR cid=?) AND type IN ('MAIL_ENVOYE','RELANCE_ENVOYEE')""",
            (preview_key, row['id'], row['id'])):
        raw = event['payload'] or ''
        if event['type'] == 'RELANCE_ENVOYEE':
            found = re.search(r'mail_id:\s*([^ /]+)', raw)
            if found and found[1].lower() not in ('false', 'none', 'null'):
                add(event['created_at'], 'Relance de la candidature validée', 'Relance', row.get('email'),
                    key=f"d-{event['rowid']}" if row.get('email') else None, html=event['html'],
                    provider=found[1], log_rowid=event['rowid'])
            continue
        try:
            data = json.loads(raw)
        except ValueError:
            data = {}
        data = data if isinstance(data, dict) else {}
        label = str(data.get('type') or '')
        recipient = data.get('destinataire')
        provider = data.get('message_id')
        has_preview = event['has_html'] or (provider and recipient) or (label == 'accuse_reception' and data.get('message'))
        add(event['created_at'], data.get('objet') or titles.get(label) or label.replace('_', ' ').capitalize() or 'E-mail',
            'Dossier candidat', recipient, data.get('message'), data.get('pieces_jointes'),
            key=f"d-{event['rowid']}" if has_preview else None, html=event['html'], provider=provider, kind=label,
            log_rowid=event['rowid'])

    email = (row.get('email') or '').strip().lower()
    name = person_name(row['nom'], row['prenom']).casefold()
    if 'school_message_recipients' in tables:
        columns = {r[1] for r in conn.execute('PRAGMA table_info(school_message_recipients)')}
        cid = 'r.candidate_id' if 'candidate_id' in columns else 'NULL'
        for item in conn.execute(f"""SELECT r.recipient,r.name,r.updated_at,r.provider_id,m.subject,m.body,
                m.id,m.html != '' AS has_html,CASE WHEN 'g-' || m.id = ? THEN m.html END AS html,{cid} AS owner
                FROM school_message_recipients r JOIN school_messages m ON m.id=r.message_id
                WHERE r.kind='Étudiant' AND r.status='sent' AND m.channel='email'
                AND ({cid}=? OR ({cid} IS NULL AND lower(trim(r.recipient))=?))""", (preview_key, row['id'], email)):
            if not item['owner'] and item['name'].strip().casefold() != name:
                continue
            add(datetime.fromtimestamp(item['updated_at'], timezone.utc), item['subject'], 'Envoi groupé',
                item['recipient'], item['body'], key='g-' + item['id'] if item['has_html'] or item['provider_id'] else None,
                html=item['html'], provider=item['provider_id'])

    if email and 'parcoursup_candidats' in tables:
        titles = {'mail': 'Votre candidature Parcoursup', 'rectificatif_presentiel': 'Rectificatif de la candidature en présentiel',
                  'relance_manuelle': 'Relance de la candidature Parcoursup'}
        for person in conn.execute('SELECT id,nom,prenom,logs FROM parcoursup_candidats WHERE lower(trim(email))=?', (email,)):
            if person_name(person['nom'], person['prenom']).casefold() != name:
                continue
            try:
                events = json.loads(person['logs'] or '[]')
            except ValueError:
                continue
            for index, event in enumerate(events if isinstance(events, list) else ()):
                if not isinstance(event, dict) or event.get('type') not in titles or event.get('mail_ok') is False:
                    continue
                provider = event.get('message_id')
                add(event.get('date'), event.get('subject') or titles[event['type']], 'Parcoursup', event.get('dest') or email,
                    key=f"p-{person['id']}-{index}" if provider else None, provider=provider, parcoursup_id=person['id'])
    return sorted(entries, key=lambda entry: entry['order'], reverse=True)


def email_preview(conn, row, key):
    matches = history(conn, row, preview_key=key)
    if not matches:
        return None
    mail = matches[0]
    if mail.get('html'):
        document = preview_html(mail['html'])
        if document:
            return document
    if mail.get('parcoursup_id'):
        copy = conn.execute('SELECT html FROM parcoursup_email_copies WHERE person_id=? AND message_id=?',
                            (mail['parcoursup_id'], mail['provider'])).fetchone()
        if copy:
            return copy['html']
    original = brevo_original(mail.get('provider'), mail['recipient'], mail['day'])
    if original:
        if 'log_rowid' in mail:
            conn.execute('UPDATE logs SET email_html=? WHERE rowid=? AND (candidat_id=? OR cid=?) AND email_html IS NULL',
                         (original, mail['log_rowid'], row['id'], row['id']))
            conn.commit()
        return original
    if mail.get('kind') == 'accuse_reception' and mail['body']:
        # A previous receipt can be reconstructed only if every archived line still matches.
        from mail_templates import mail_html
        from utils import get_mail_context
        context = get_mail_context(row, lien_espace='https://archive.invalid/espace')
        rebuilt = mail_html('accuse_reception', archived_receipt=True, **context)
        if archived_body(rebuilt) == mail['body']:
            return preview_html(rebuilt, notice='Mise en page reconstituée à partir du texte archivé.')
    return render_template('_candidate_email_text.html', body=mail['body'])
