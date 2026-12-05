"""Admin-only personal messages with preview, CSRF and one-time delivery claims."""
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import tempfile
import time
from contextlib import closing
from pathlib import Path

from flask import abort, jsonify, render_template, request, session, url_for
from PIL import Image
from werkzeug.utils import secure_filename
from person_names import person_name
from training_programs import is_bts_program
from school_email import BTS_ADVISER, SENDERS, LAYOUTS, DEFAULT_ACCENT, email_options, render_school_email


MAX_ATTACHMENTS = 5
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
PREVIEW_TTL = 15 * 60


def _hash(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _csrf_token():
    if not session.get('_candidate_message_csrf'):
        session['_candidate_message_csrf'] = secrets.token_urlsafe(32)
    return session['_candidate_message_csrf']


def _equal(left, right):
    return isinstance(left, str) and isinstance(right, str) and hmac.compare_digest(left.encode(), right.encode())


def _schema(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS candidate_message_previews (
        token_hash TEXT PRIMARY KEY, candidate_id TEXT NOT NULL,
        session_hash TEXT NOT NULL, payload_hash TEXT NOT NULL,
        expires_at INTEGER NOT NULL, status TEXT NOT NULL,
        provider_id TEXT, created_at INTEGER NOT NULL
    )''')
    # A completed claim is retained beyond its preview lifetime to stop retries.
    conn.execute('DELETE FROM candidate_message_previews WHERE created_at < ?', (int(time.time()) - 7 * 86400,))
    conn.commit()


def _recipient(row, kind):
    if kind == 'email':
        recipient = str(row.get('email') or '').strip()
        if len(recipient) > 254 or not re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+', recipient):
            raise ValueError('Le dossier ne contient pas d’adresse e-mail valide.')
        return recipient
    recipient = re.sub(r'[\s().-]', '', str(row.get('tel') or ''))
    if recipient.startswith('00'):
        recipient = '+' + recipient[2:]
    elif re.fullmatch(r'0\d{9}', recipient):
        recipient = '+33' + recipient[1:]
    if not re.fullmatch(r'\+[1-9]\d{7,14}', recipient):
        raise ValueError('Le dossier ne contient pas de numéro de téléphone valide.')
    return recipient


def _attachments():
    uploads = [f for f in request.files.getlist('attachment') if f.filename]
    if len(uploads) > MAX_ATTACHMENTS:
        raise ValueError('Ajoutez au maximum 5 pièces jointes.')
    results, total, names = [], 0, set()
    for upload in uploads:
        name = secure_filename(upload.filename)
        ext = Path(name).suffix.lower()
        if not name or ext not in {'.pdf', '.jpg', '.jpeg', '.png'}:
            raise ValueError('Les pièces jointes doivent être des PDF, JPG ou PNG.')
        if name.lower() in names:
            raise ValueError('Chaque pièce jointe doit avoir un nom différent.')
        names.add(name.lower())
        content = upload.stream.read(MAX_ATTACHMENT_BYTES - total + 1)
        total += len(content)
        if total > MAX_ATTACHMENT_BYTES:
            raise ValueError('La taille totale des pièces jointes ne doit pas dépasser 10 Mo.')
        if ext == '.pdf':
            valid = content.startswith(b'%PDF-') and b'%%EOF' in content[-2048:]
        else:
            try:
                with Image.open(io.BytesIO(content)) as picture:
                    expected = {'PNG'} if ext == '.png' else {'JPEG', 'MPO'}
                    valid = picture.format in expected and picture.width * picture.height <= 40_000_000
                    picture.verify()
            except (OSError, ValueError, Image.DecompressionBombError):
                valid = False
        if not valid:
            raise ValueError('Le contenu d’une pièce jointe ne correspond pas à son format.')
        results.append((name, content))
    return results


STUDENT_ACCESS_SUBJECT = 'Votre espace étudiant Intégrale Academy vous attend'
STUDENT_ACCESS_NOTE = 'Votre mot de passe personnel reste inchangé. Ne partagez jamais vos identifiants.'


def student_access_body(email):
    return ('Bonjour,\n\nRetrouvez votre planning, vos cours, vos notes, le suivi de vos absences '
            'et les informations de votre entreprise dans votre espace étudiant.\n\n'
            f'Pour vous connecter, utilisez votre adresse e-mail ({email}) ou votre nom de famille, '
            'puis votre mot de passe personnel.\n\nPremière connexion : votre mot de passe initial est '
            'votre date de naissance au format JJMMAAAA. Vous serez invité à le remplacer par un mot de passe '
            'personnel. Si vous l’avez déjà changé, utilisez le mot de passe que vous avez choisi.\n\n'
            'Mot de passe oublié ? Cliquez sur « Mot de passe oublié » sur la page de connexion.\n\nÀ très bientôt,')


def access_mail(row):
    from admission_journey import confirmed_enrollment
    from utils import candidate_dossier_url
    from branded_email import DEFAULT_BASE
    if confirmed_enrollment(row.get('statut'), row.get('date_confirmee'), row.get('date_reconfirmee')):
        return dict(space='étudiant', subject=STUDENT_ACCESS_SUBJECT, body=student_access_body(row.get('email') or ''),
                    action_url=os.getenv('BASE_URL', DEFAULT_BASE).rstrip('/') + '/espace/connexion',
                    action_label='Me connecter', security_note=STUDENT_ACCESS_NOTE)
    return dict(space='candidat', subject='Votre espace candidat Intégrale Academy',
                body='Bonjour,\n\nRetrouvez votre dossier de candidature et suivez les étapes de votre admission depuis votre espace candidat.\n\nÀ très bientôt,',
                action_url=candidate_dossier_url(row.get('slug_public')),
                action_label='Ouvrir mon espace candidat', security_note='Ce lien est personnel. Conservez-le pour retrouver votre dossier.')



def _payload(row, data):
    access = None
    if data.get('preset') == 'enrollment_access':
        from campus_admin import ENROLLED
        if row.get('statut') not in ENROLLED:
            raise ValueError('Ce dossier ne figure plus dans les inscriptions confirmées.')
        if request.files:
            raise ValueError('Cet envoi d’accès ne comporte pas de pièce jointe.')
        access = access_mail(row)
        data = dict(type='email', template='student_access', subject=access['subject'], body=access['body'])
    kind = data.get('type')
    if not isinstance(kind, str) or kind not in {'email', 'sms'}:
        raise ValueError('Choisissez un e-mail ou un SMS.')
    subject = str(data.get('subject') or '').strip() if kind == 'email' else ''
    body = str(data.get('body') or '').strip().replace('\r\n', '\n').replace('\r', '\n')
    if kind == 'email' and (not subject or len(subject) > 200 or '\n' in subject or '\r' in subject):
        raise ValueError('Renseignez un objet de 200 caractères maximum, sur une seule ligne.')
    maximum = 20000 if kind == 'email' else 1600
    if not body or len(body) > maximum or '\x00' in body:
        raise ValueError(f'Renseignez un message de {maximum} caractères maximum.')
    attachments = _attachments()
    if kind == 'sms' and attachments:
        raise ValueError('Un SMS ne peut pas contenir de pièce jointe.')
    recipient = _recipient(row, kind)
    envelope = dict(type=kind, recipient=recipient, subject=subject, body=body,
                    attachments=[(name, hashlib.sha256(content).hexdigest()) for name, content in attachments])
    if kind == 'email':
        bts = is_bts_program(row.get('bts'))
        envelope['email_options'] = email_options(data, bts=bts)
        envelope['sender'] = dict(BTS_ADVISER if bts else SENDERS[envelope['email_options']['sender_id']])
    if data.get('template') == 'student_access' and kind == 'email':
        access = access or access_mail(row)
        envelope.update(template='student_access', security_note=access['security_note'])
        envelope['email_options'].update(action_url=access['action_url'], action_label=access['action_label'])
    if kind == 'email':
        envelope['html'] = _email_html(envelope)
    # A changed composer submission must be reviewed again even when its BTS identity is fixed.
    reviewed = dict(envelope, requested_sender=data.get('sender_id'), requested_layout=data.get('layout')) if kind == 'email' and bts else envelope
    digest = _hash(json.dumps(reviewed, sort_keys=True, ensure_ascii=False))
    return envelope, attachments, digest


def _email_html(envelope):
    access = envelope.get('template') == 'student_access'
    return render_school_email(envelope['subject'], envelope['body'], **envelope['email_options'],
        security_note=envelope.get('security_note', STUDENT_ACCESS_NOTE) if access else '')[0]



def register_candidate_messages(app, db_connect, send_mail, send_sms, log_event):
    """Register without capturing app helpers, so callers may inject test transports."""
    @app.context_processor
    def _message_context():
        return {'candidate_message_csrf': _csrf_token, 'message_senders': SENDERS.values(),
                'message_layouts': LAYOUTS, 'message_default_accent': DEFAULT_ACCENT,
                'is_bts_program': is_bts_program, 'bts_adviser': BTS_ADVISER, 'access_mail': access_mail}

    def prepare(cid):
        if not session.get('admin_ok'):
            return None, None, (jsonify(ok=False, error='Veuillez vous connecter à l’administration.'), 403)
        data = request.get_json(silent=True) if request.is_json else request.form
        if not isinstance(data, dict) and not hasattr(data, 'get'):
            return None, None, (jsonify(ok=False, error='Requête invalide.'), 400)
        token = request.headers.get('X-CSRF-Token') or data.get('csrf_token')
        if not _equal(token, session.get('_candidate_message_csrf')):
            return None, None, (jsonify(ok=False, error='La session a expiré. Rechargez la fiche.'), 400)
        with closing(db_connect()) as conn:
            row = conn.execute('SELECT * FROM candidats WHERE id=?', (cid,)).fetchone()
        if not row:
            return None, None, (jsonify(ok=False, error='Dossier introuvable.'), 404)
        return dict(row), data, None

    @app.post('/admin/candidat/<cid>/message-assistant')
    def admin_candidate_message_assistant(cid):
        row, data, error = prepare(cid)
        if error:
            return error
        from message_assistant import draft_response
        # Contact details, history, attachments and sensitive dossier fields stay out.
        context = {key: str(row.get(key) or '')[:120] for key in ('prenom', 'bts', 'mode')}
        return draft_response(app, db_connect, data, dict(type='individuel', etudiant=context),
                              bts=is_bts_program(row.get('bts')))

    def start_previews(conn):
        _schema(conn)
        conn.execute("DELETE FROM candidate_message_previews WHERE session_hash=? AND status='ready' AND expires_at<?",
                     (_hash(_csrf_token()), int(time.time())))

    def record_preview(conn, cid, digest):
        token, now = secrets.token_urlsafe(32), int(time.time())
        conn.execute('INSERT INTO candidate_message_previews VALUES(?,?,?,?,?,?,?,?)',
                     (_hash(token), cid, _hash(_csrf_token()), digest, now + PREVIEW_TTL, 'ready', None, now))
        return token

    @app.post('/admin/inscriptions/acces-etudiant/apercu')
    def admin_enrollment_access_preview():
        from campus_admin import enrollment_return_url
        if not session.get('admin_ok'):
            abort(403)
        if not _equal(request.form.get('csrf_token'), session.get('_candidate_message_csrf')):
            abort(400, 'La session a expiré. Rechargez les inscriptions.')
        ids = list(dict.fromkeys(request.form.getlist('ids')))
        if not ids:
            abort(400, 'Sélectionnez au moins un étudiant.')
        back = enrollment_return_url(request.form.get('return_to')) or url_for('admin_enrollments')
        messages, skipped = [], []
        with closing(db_connect()) as conn:
            start_previews(conn)
            for cid in ids:
                row = conn.execute('SELECT id,nom,prenom,email,bts,statut FROM candidats WHERE id=?', (cid,)).fetchone()
                if not row:
                    skipped.append(dict(name='Dossier introuvable', reason='Le dossier a été supprimé.'))
                    continue
                name = person_name(row['nom'], row['prenom'])
                try:
                    envelope, _, digest = _payload(dict(row), {'preset': 'enrollment_access'})
                except ValueError as exc:
                    skipped.append(dict(name=name, reason=str(exc)))
                    continue
                messages.append(dict(name=name, recipient=envelope['recipient'], subject=envelope['subject'],
                                     html=envelope['html'], sender=envelope['sender']['email'],
                                     send_url=url_for('admin_candidate_message_send', cid=cid),
                                     sheet_url=url_for('admin_candidate_sheet', cid=cid, return_to=back),
                                     token=record_preview(conn, cid, digest)))
            conn.commit()
        return render_template('enrollment_access_preview.html', messages=messages, skipped=skipped,
                               enrollments_return_url=back, title='Aperçu des accès étudiants · Intégrale Academy')

    @app.post('/admin/candidat/<cid>/message-preview')
    def admin_candidate_message_preview(cid):
        row, data, error = prepare(cid)
        if error:
            return error
        try:
            envelope, attachments, digest = _payload(row, data)
        except ValueError as exc:
            return jsonify(ok=False, error=str(exc)), 400
        with closing(db_connect()) as conn:
            start_previews(conn)
            token = record_preview(conn, cid, digest)
            conn.commit()
        return jsonify(ok=True, recipient=envelope['recipient'], subject=envelope['subject'],
                       body=envelope['body'], html=envelope.get('html', ''),
                       attachments=[name for name, _ in attachments], sender=envelope.get('sender', {}), preview_token=token)

    @app.post('/admin/candidat/<cid>/message')
    def admin_candidate_message_send(cid):
        row, data, error = prepare(cid)
        if error:
            return error
        try:
            envelope, attachments, digest = _payload(row, data)
        except ValueError as exc:
            return jsonify(ok=False, error=str(exc)), 400
        token = data.get('preview_token')
        if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9_-]{40,60}', token):
            return jsonify(ok=False, error='Prévisualisez le message avant de l’envoyer.'), 400
        with closing(db_connect()) as conn:
            _schema(conn)
            conn.execute('BEGIN IMMEDIATE')
            record = conn.execute('SELECT * FROM candidate_message_previews WHERE token_hash=?', (_hash(token),)).fetchone()
            if (not record or record['candidate_id'] != cid or record['session_hash'] != _hash(_csrf_token())
                    or record['payload_hash'] != digest):
                return jsonify(ok=False, error='Le message a changé. Prévisualisez-le à nouveau.'), 400
            if record['status'] == 'sent':
                return jsonify(ok=True, message='Ce message a déjà été envoyé.', duplicate=True)
            if record['status'] != 'ready':
                return jsonify(ok=False, error='Cet envoi a déjà été lancé. Consultez l’historique avant de recommencer.'), 409
            if record['expires_at'] <= int(time.time()):
                return jsonify(ok=False, error='L’aperçu a expiré. Prévisualisez à nouveau le message.'), 400
            conn.execute("UPDATE candidate_message_previews SET status='sending' WHERE token_hash=?", (_hash(token),))
            conn.commit()
        provider_id = None
        email_html = None
        try:
            if envelope['type'] == 'email':
                with tempfile.TemporaryDirectory(prefix='bts-message-') as folder:
                    paths = []
                    for name, content in attachments:
                        path = Path(folder) / name
                        path.write_bytes(content)
                        paths.append(str(path))
                    sender = envelope['sender']
                    email_html = envelope['html']
                    provider_id = send_mail(envelope['recipient'], envelope['subject'], email_html, attachments=paths,
                        sender_email=sender['email'], sender_name=sender['name']+' · Intégrale Academy', reply_to=sender['email'])
            else:
                provider_id = send_sms(envelope['recipient'], envelope['body'])
        except Exception:
            app.logger.exception('Candidate personal message delivery failed (%s)', envelope['type'])
        status = 'sent' if provider_id else 'failed'
        with closing(db_connect()) as conn:
            conn.execute('UPDATE candidate_message_previews SET status=?,provider_id=? WHERE token_hash=?',
                         (status, str(provider_id) if provider_id else None, _hash(token)))
            conn.commit()
        payload = {'destinataire': envelope['recipient'], 'objet': envelope['subject'],
                   'message': envelope['body'], 'pieces_jointes': [name for name, _ in attachments],
                   'message_id': str(provider_id) if provider_id else '', 'canal': envelope['type']}
        log_event(row, ('MAIL_ENVOYE' if envelope['type'] == 'email' else 'SMS_ENVOYE') if provider_id else 'MESSAGE_ECHEC', payload, email_html)
        if not provider_id:
            return jsonify(ok=False, error='L’envoi n’a pas été confirmé par le service de messagerie. Vérifiez l’historique avant de réessayer.'), 502
        return jsonify(ok=True, message='E-mail envoyé.' if envelope['type'] == 'email' else 'SMS envoyé.')

    @app.after_request
    def private_message_responses(response):
        if request.endpoint in {'admin_enrollment_access_preview', 'admin_candidate_message_preview', 'admin_candidate_message_send', 'admin_candidate_message_assistant'}:
            response.headers['Cache-Control'] = 'no-store'
        return response
