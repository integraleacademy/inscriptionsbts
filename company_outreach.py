"""Administrative contacts and private CV mailings for the employer directory."""
from contextlib import closing
from datetime import datetime
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
from uuid import uuid4
from zoneinfo import ZoneInfo

from flask import abort, flash, redirect, request, url_for
from itsdangerous import BadSignature, URLSafeSerializer
from werkzeug.exceptions import NotFound
from werkzeug.utils import secure_filename

from candidate_documents import DOCUMENT_LIMIT, _resolve_document, document_name
from person_names import person_name
from school_email import DEFAULT_ACCENT, LAYOUTS, SENDERS, school_message_content
from utils import MAIL_FROM, MailOutcomeUnknown, MAX_BLIND_RECIPIENTS


CONTACT_ROLES = ('Direction', 'Maître d’apprentissage', 'Suivi administratif des contrats', 'Recrutement / RH')
STATUS_LABELS = {
    'sending': 'Envoi en cours ou à vérifier', 'sent': 'Accepté par Brevo',
    'failed': 'Échec de l’envoi', 'unknown': 'À vérifier auprès de Brevo',
}


def ensure_outreach_schema(conn):
    for sql in (
        '''CREATE TABLE IF NOT EXISTS company_contacts (
            id TEXT PRIMARY KEY, company_id TEXT NOT NULL REFERENCES companies(id), name TEXT NOT NULL,
            role TEXT NOT NULL, email TEXT NOT NULL, phone TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1)''',
        'CREATE INDEX IF NOT EXISTS company_contacts_by_company ON company_contacts(company_id)',
        '''CREATE TABLE IF NOT EXISTS company_mailings (
            id TEXT PRIMARY KEY, created_at TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL,
            candidate_id TEXT NOT NULL, candidate_name TEXT NOT NULL, filename TEXT NOT NULL,
            recipient_count INTEGER NOT NULL, status TEXT NOT NULL, provider_id TEXT)''',
        '''CREATE TABLE IF NOT EXISTS company_mailing_recipients (
            mailing_id TEXT NOT NULL REFERENCES company_mailings(id), company_id TEXT NOT NULL,
            company_name TEXT NOT NULL, contact_name TEXT NOT NULL, role TEXT NOT NULL, email TEXT NOT NULL)''',
        '''CREATE TABLE IF NOT EXISTS company_mailing_emails (
            mailing_id TEXT PRIMARY KEY REFERENCES company_mailings(id), html TEXT NOT NULL,
            sender_name TEXT NOT NULL, sender_email TEXT NOT NULL)''',
        'CREATE INDEX IF NOT EXISTS mailing_contacts_by_company ON company_mailing_recipients(company_id, mailing_id)',
        'CREATE INDEX IF NOT EXISTS mailing_contacts_by_mailing ON company_mailing_recipients(mailing_id)',
    ):
        conn.execute(sql)


def list_contacts(conn, company_id):
    return [dict(row) for row in conn.execute(
        'SELECT * FROM company_contacts WHERE company_id=? ORDER BY name COLLATE NOCASE, id', (company_id,))]


def contact_fields(form):
    fields = {key: form.get(key, '').strip() for key in ('name', 'role', 'email', 'phone')}
    for key, maximum in [('name', 150), ('role', 100), ('email', 254), ('phone', 40)]:
        if len(fields[key]) > maximum or any(ord(char) < 32 for char in fields[key]):
            raise ValueError('Vérifiez la longueur et le contenu des coordonnées.')
    if not fields['name'] or not fields['role'] or not (fields['email'] or fields['phone']):
        raise ValueError('Renseignez le nom, la fonction et au moins un e-mail ou un téléphone.')
    fields['email'] = fields['email'].lower()
    if fields['email'] and not re.fullmatch(r'[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+', fields['email']):
        raise ValueError('Indiquez une adresse e-mail valide.')
    return fields


def mailing_contacts(conn, ids):
    # json_each binds the selection as one SQL parameter across directory pages.
    selection = json.dumps(ids)
    companies = {r['id']: dict(r, recipients=[]) for r in conn.execute(
        '''SELECT id,name,contact,contact_role,email FROM companies WHERE id IN (SELECT value FROM json_each(?))
           ORDER BY name COLLATE NOCASE, id''', (selection,))}
    if set(companies) != set(ids):
        raise ValueError('Une entreprise de la sélection est introuvable. Actualisez le répertoire.')
    def add(company, contact_id, name, role, email):
        if not email:
            return
        email = email.strip().lower()
        choice = hashlib.sha256(json.dumps([company['id'], contact_id, email]).encode()).hexdigest()
        company['recipients'].append(dict(choice=choice, name=name, role=role, email=email, primary=not contact_id))
    for company in companies.values():
        add(company, '', company['contact'], company['contact_role'] or 'Contact principal', company['email'])
    for row in conn.execute('''SELECT * FROM company_contacts WHERE company_id IN (SELECT value FROM json_each(?))
                               ORDER BY name COLLATE NOCASE, id''', (selection,)):
        add(companies[row['company_id']], row['id'], row['name'], row['role'], row['email'])
    return list(companies.values())


def listed_cvs(row):
    try:
        paths = json.loads(row['fichiers_cv'] or '[]')
    except (TypeError, ValueError):
        return []
    if not isinstance(paths, list):
        return []
    return list(dict.fromkeys(os.path.basename(p) for p in paths if isinstance(p, str) and os.path.basename(p)))


def chosen_recipients(companies, checked):
    if not checked:
        raise ValueError('Choisissez au moins un destinataire.')
    recipients = [dict(r, company_id=c['id'], company_name=c['name'])
                  for c in companies for r in c['recipients'] if r['choice'] in checked]
    if len(recipients) != len(checked):
        raise ValueError('Des coordonnées ont changé. Vérifiez à nouveau les destinataires.')
    addresses = list(dict.fromkeys(r['email'] for r in recipients))
    if len(addresses) > MAX_BLIND_RECIPIENTS:
        raise ValueError(f'Choisissez au maximum {MAX_BLIND_RECIPIENTS} adresses par diffusion.')
    return recipients, addresses


def cv_choices(conn):
    choices = []
    for row in conn.execute("""SELECT id,nom,prenom,bts,rentree_annee,fichiers_cv FROM candidats
                              WHERE fichiers_cv IS NOT NULL AND fichiers_cv NOT IN ('','[]')
                              ORDER BY nom COLLATE NOCASE,prenom COLLATE NOCASE,rentree_annee DESC,id"""):
        for name in listed_cvs(row):
            choices.append(dict(value=json.dumps([row['id'], name], ensure_ascii=False),
                                candidate=person_name(row['nom'], row['prenom']), course=row['bts'],
                                year=row['rentree_annee'], filename=document_name(name)))
    return choices


def selected_cv(conn, value, upload_dir):
    if not value:
        return '', '', '', None
    try:
        pair = json.loads(value)
        if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(s, str) for s in pair):
            raise ValueError
        cid, filename = pair
        row = conn.execute('SELECT id,nom,prenom,fichiers_cv FROM candidats WHERE id=?', (cid,)).fetchone()
        if not row or filename not in listed_cvs(row):
            raise ValueError
        path = Path(_resolve_document(dict(row), filename, upload_dir()))
        if path.name != filename:
            raise ValueError
        with path.open('rb') as source:
            data = source.read(DOCUMENT_LIMIT + 1)
    except (ValueError, NotFound, OSError):
        raise ValueError('Ce CV n’est plus disponible. Vérifiez le dossier ou choisissez un autre CV.') from None
    if not data or len(data) > DOCUMENT_LIMIT:
        raise ValueError('Le CV doit être non vide et peser au maximum 8 Mo.')
    name = person_name(row['nom'], row['prenom'])
    suffix = path.suffix.lower()
    if suffix not in ('.pdf', '.docx', '.doc', '.jpg', '.jpeg', '.png'):
        raise ValueError('Ce format de CV ne peut pas être envoyé par e-mail.')
    attachment = 'CV_' + (secure_filename(name) or 'candidat') + suffix
    return cid, name, attachment, data


def register_outreach(app, db_connect, send_mail, upload_dir, admin_guard, page, audit):
    from company_portal import ensure_company_schema, now_iso
    envelopes = URLSafeSerializer(app.secret_key, salt='company-mailing-selection-v1')
    previews = URLSafeSerializer(app.secret_key, salt='company-mailing-preview-v1')

    def compose_page(conn, companies, envelope, checked=None, **context):
        return page('company_compose.html', title='Préparer un e-mail groupé', companies=companies,
                    cvs=cv_choices(conn), envelope=envelope, checked=checked, senders=SENDERS.values(),
                    layouts=LAYOUTS, default_accent=DEFAULT_ACCENT, **context)

    @app.route('/admin/entreprises/<company_id>/interlocuteurs/nouveau', methods=['GET', 'POST'], defaults={'contact_id': None})
    @app.route('/admin/entreprises/<company_id>/interlocuteurs/<contact_id>', methods=['GET', 'POST'])
    def admin_company_contact(company_id, contact_id):
        admin_guard()
        error = ''
        with closing(db_connect()) as conn:
            ensure_company_schema(conn)
            company = conn.execute('SELECT id,name FROM companies WHERE id=?', (company_id,)).fetchone()
            if not company:
                abort(404)
            contact = {}
            if contact_id:
                contact = conn.execute('SELECT * FROM company_contacts WHERE id=? AND company_id=?', (contact_id, company_id)).fetchone()
                if not contact:
                    abort(404)
            if request.method == 'POST':
                try:
                    if request.form.get('action') == 'delete' and contact_id:
                        changed = conn.execute('DELETE FROM company_contacts WHERE id=? AND company_id=? AND version=?',
                                               (contact_id, company_id, request.form.get('version')))
                        action = 'contact_removed'
                    else:
                        fields = contact_fields(request.form)
                        if contact_id:
                            changed = conn.execute('''UPDATE company_contacts SET name=?,role=?,email=?,phone=?,version=version+1
                                WHERE id=? AND company_id=? AND version=?''', (*fields.values(), contact_id, company_id, request.form.get('version')))
                            action = 'contact_updated'
                        else:
                            changed = conn.execute('INSERT INTO company_contacts(id,company_id,name,role,email,phone) VALUES(?,?,?,?,?,?)',
                                                   (uuid4().hex, company_id, *fields.values()))
                            action = 'contact_created'
                    if not changed.rowcount:
                        abort(409, 'Cet interlocuteur a été modifié. Rechargez sa fiche.')
                    audit(conn, action, company_id)
                    conn.commit()
                    flash('Interlocuteur supprimé.' if action == 'contact_removed' else 'Interlocuteur enregistré.', 'success')
                    return redirect(url_for('admin_company_detail', company_id=company_id, tab='contacts'), code=303)
                except ValueError as exc:
                    error = str(exc)
            return page('company_contact.html', title='Interlocuteur · '+company['name'], company=company, contact=contact,
                        roles=CONTACT_ROLES, error=error), 400 if error else 200

    @app.post('/admin/entreprises/diffusions/preparer')
    def admin_company_compose():
        admin_guard()
        ids = list(dict.fromkeys(request.form.getlist('company_id')))
        if not ids:
            flash('Sélectionnez au moins une entreprise.', 'info')
            return redirect(url_for('admin_companies'), code=303)
        with closing(db_connect()) as conn:
            ensure_company_schema(conn)
            try:
                companies = mailing_contacts(conn, ids)
            except ValueError as exc:
                flash(str(exc), 'error')
                return redirect(url_for('admin_companies'), code=303)
            return compose_page(conn, companies, envelopes.dumps([str(uuid4()), ids]))

    @app.post('/admin/entreprises/diffusions/assistant')
    def admin_company_mailing_assistant():
        admin_guard()
        from message_assistant import draft_response
        return draft_response(app, db_connect, request.get_json(silent=True),
                              {'type': 'groupe', 'destinataires': ['Entreprises partenaires']})

    @app.post('/admin/entreprises/diffusions/apercu', defaults={'confirming': False})
    @app.post('/admin/entreprises/diffusions/envoyer', endpoint='admin_company_send', defaults={'confirming': True})
    def admin_company_preview(confirming):
        admin_guard()
        envelope = request.form.get('envelope', '')
        try:
            mid, ids = envelopes.loads(envelope)
        except BadSignature:
            abort(400, 'La sélection a expiré. Revenez au répertoire des entreprises.')
        def history():
            return redirect(url_for('admin_company_mailing', mailing_id=mid, envoi=1), code=303)
        checked = set(request.form.getlist('recipient'))
        # Also recognize the editor displayed in tabs opened before the preview was added.
        body = request.form.get('body', request.form.get('message', '')).replace('\r\n', '\n').replace('\r', '\n')
        cv_value = request.form.get('cv', '')
        with closing(db_connect()) as conn:
            ensure_company_schema(conn)
            conn.commit()
            if confirming:
                conn.execute('BEGIN IMMEDIATE')
            if conn.execute('SELECT 1 FROM company_mailings WHERE id=?', (mid,)).fetchone():
                return history()
            try:
                companies = mailing_contacts(conn, ids)
            except ValueError as exc:
                flash(str(exc), 'error')
                return redirect(url_for('admin_companies'), code=303)
            try:
                recipients, addresses = chosen_recipients(companies, checked)
                message = school_message_content(dict(request.form, channel='email', body=body), eyebrow='RELATIONS ENTREPRISES')
                cid, candidate, filename, content = selected_cv(conn, cv_value, upload_dir)
            except ValueError as exc:
                conn.rollback()
                return compose_page(conn, companies, envelope, checked, error=str(exc)), 400

            subject, body, html, sender = (message[key] for key in ('subject', 'body', 'html', 'sender'))
            # Bind confirmation to the actual transport content, including the bytes read from the CV.
            reviewed = [mid, request.form['csrf_token'], MAIL_FROM, message, recipients, cv_value, candidate,
                        filename, hashlib.sha256(content).hexdigest() if content else '']
            digest = hashlib.sha256(json.dumps(reviewed, sort_keys=True).encode()).hexdigest()
            token = previews.dumps(digest)
            if not confirming or not hmac.compare_digest(token.encode(), request.form.get('preview_token', '').encode()):
                conn.rollback()
                preview = dict(token=token, subject=subject, html=html, sender=sender, recipients=recipients,
                               addresses=addresses, filename=filename, candidate=candidate)
                if cid:
                    preview['cv_url'] = url_for('admin_candidate_document', cid=cid, filename=json.loads(cv_value)[1])
                error = 'Vérifiez le nouvel aperçu avant de confirmer l’envoi en CCI.' if confirming else ''
                return compose_page(conn, companies, envelope, checked, preview=preview, error=error), 409 if confirming else 200

            conn.execute('''INSERT INTO company_mailings(id,created_at,subject,body,candidate_id,candidate_name,filename,recipient_count,status)
                            VALUES(?,?,?,?,?,?,?,?,'sending')''', (mid, now_iso(), subject, body, cid, candidate, filename, len(addresses)))
            conn.execute('INSERT INTO company_mailing_emails(mailing_id,html,sender_name,sender_email) VALUES(?,?,?,?)',
                         (mid, html, sender['name'], sender['email']))
            conn.executemany('INSERT INTO company_mailing_recipients VALUES(?,?,?,?,?,?)',
                             [(mid, r['company_id'], r['company_name'], r['name'], r['role'], r['email']) for r in recipients])
            conn.commit()  # Claim the send before contacting the provider; a double click only opens the history.
        try:
            provider_id = send_mail(MAIL_FROM, subject, html, bcc=addresses, private=True, idempotency_key=mid,
                                    sender_email=sender['email'], sender_name=sender['name'] + ' · Intégrale Academy',
                                    reply_to=sender['email'],
                                    attachment_content=(filename, content) if content is not None else None)
            state = 'sent' if provider_id else 'failed'
        except MailOutcomeUnknown:
            state, provider_id = 'unknown', None
        except Exception:
            app.logger.exception('État de la diffusion entreprise indéterminé (%s)', mid)
            state, provider_id = 'unknown', None
        with closing(db_connect()) as conn, conn:
            conn.execute('UPDATE company_mailings SET status=?,provider_id=? WHERE id=?', (state, provider_id or None, mid))
        return history()

    def history_row(row):
        item = dict(row)
        item['date_label'] = datetime.fromisoformat(item['created_at']).astimezone(ZoneInfo('Europe/Paris')).strftime('%d/%m/%Y à %Hh%M')
        item['status_label'] = STATUS_LABELS[item['status']]
        return item

    @app.get('/admin/entreprises/diffusions')
    def admin_company_mailings():
        admin_guard()
        company_id = request.args.get('entreprise', '')
        number = max(1, request.args.get('page', 1, type=int))
        with closing(db_connect()) as conn:
            ensure_company_schema(conn)
            company = None
            where, params = '', []
            if company_id:
                company = conn.execute('SELECT id,name FROM companies WHERE id=?', (company_id,)).fetchone()
                if not company:
                    abort(404)
                where = ' WHERE EXISTS (SELECT 1 FROM company_mailing_recipients r WHERE r.mailing_id=m.id AND r.company_id=?)'
                params.append(company_id)
            total = conn.execute('SELECT COUNT(*) FROM company_mailings m' + where, params).fetchone()[0]
            pages = max(1, (total + 19) // 20)
            number = min(number, pages)
            rows = conn.execute('SELECT * FROM company_mailings m' + where + ' ORDER BY created_at DESC,id DESC LIMIT 20 OFFSET ?',
                                [*params, (number-1)*20])
            return page('company_mailings.html', title='Historique des envois aux entreprises', company=company,
                        mailings=[history_row(r) for r in rows], current_page=number, pages=pages)

    @app.get('/admin/entreprises/diffusions/<mailing_id>')
    def admin_company_mailing(mailing_id):
        admin_guard()
        with closing(db_connect()) as conn:
            ensure_company_schema(conn)
            row = conn.execute('''SELECT m.*, e.html, e.sender_name, e.sender_email FROM company_mailings m
                                  LEFT JOIN company_mailing_emails e ON e.mailing_id=m.id WHERE m.id=?''',
                               (mailing_id,)).fetchone()
            if not row:
                abort(404)
            recipients = conn.execute('SELECT * FROM company_mailing_recipients WHERE mailing_id=? ORDER BY company_name,contact_name',
                                      (mailing_id,)).fetchall()
            return page('company_mailing.html', title='Détail de l’envoi', mailing=history_row(row), recipients=recipients)
