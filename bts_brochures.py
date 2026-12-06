"""BTS brochure requests, durable email delivery and private download links."""
import hashlib
import hmac
import json
import re
import threading
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from flask import abort, jsonify, redirect, render_template, request, send_file, url_for
from brochure_prospects import parse_contact, prospect_directory, save_contact
from school_email import BTS_ADMISSIONS_CONTACT, render_bts_email
from training_programs import BTS_LABELS
from utils import MailOutcomeUnknown

ASSETS = Path(__file__).parent / 'assets' / 'brochures_bts'
PROGRAMMES = json.loads((ASSETS / 'programmes.json').read_text(encoding='utf-8'))
SITE = 'https://integraleacademyofficiel-1.onrender.com'
ADMISSIONS = 'https://inscriptionsbts.onrender.com'
RESEND_DELAY = 3600


def issue_brochure(connect, contact, rate_key, now):
    with closing(connect()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('DELETE FROM formation_rate_limits WHERE expires<=?', (now,))
        conn.execute("""INSERT INTO formation_rate_limits(key,count,expires) VALUES(?,1,?)
            ON CONFLICT(key) DO UPDATE SET count=count+1""", (rate_key, now + 3600))
        if conn.execute('SELECT count FROM formation_rate_limits WHERE key=?', (rate_key,)).fetchone()[0] > 45:
            return None
        save_contact(conn, contact)
        previous = conn.execute('SELECT * FROM bts_brochure_requests WHERE email=? AND bts=?',
                                (contact['email'], contact['bts'])).fetchone()
        if previous:
            if previous['next_attempt'] is None and previous['requested_at'] <= now - RESEND_DELAY:
                conn.execute("""UPDATE bts_brochure_requests SET requested_at=?,next_attempt=?,mail_key=?,
                    sent_at=NULL,attempts=0 WHERE token=?""", (now, now, str(uuid4()), previous['token']))
            return previous['token']
        token = uuid4().hex
        conn.execute("""INSERT INTO bts_brochure_requests(token,email,bts,requested_at,next_attempt,mail_key)
            VALUES(?,?,?,?,?,?)""", (token,contact['email'],contact['bts'],now,now,str(uuid4())))
        return token


def brochure_email(row):
    code = row['bts']
    return render_bts_email(
        f'Votre brochure BTS {code}', '', accent_title='Rentrée 2027',
        preview_text=f'Téléchargez la brochure du BTS {code} et complétez votre dossier de préinscription.',
        template='emails/brochure_bts.html', first=row['prenom'], course=BTS_LABELS[code],
        download_url=f"{ADMISSIONS}/brochures/bts/{row['token']}",
        apply_url=f'https://admissions.integraleconnect.com/candidature?bts={code}',
        sender=BTS_ADMISSIONS_CONTACT, closing='Bien cordialement,',
    )


def deliver_next(connect, send, now):
    with closing(connect()) as conn:
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute("""SELECT r.*, p.prenom FROM bts_brochure_requests r
                JOIN bts_brochure_contacts p USING(email) WHERE r.next_attempt<=?
                ORDER BY r.next_attempt LIMIT 1""", (now,)).fetchone()
            if row is None:
                return False
            # A second worker may take the lease only after the Brevo request timeout.
            conn.execute('UPDATE bts_brochure_requests SET next_attempt=?,attempts=attempts+1 WHERE token=?',
                         (now + 90, row['token']))
        delay = min(3600, 60 * (2 ** min(row['attempts'], 6)))
        try:
            accepted = send(
                row['email'], f"Votre brochure BTS {row['bts']} · Intégrale Academy", brochure_email(row),
                sender_email=BTS_ADMISSIONS_CONTACT['email'],
                sender_name=f"{BTS_ADMISSIONS_CONTACT['name']} · Intégrale Academy",
                reply_to=BTS_ADMISSIONS_CONTACT['email'], copy_admin=False, private=True, idempotency_key=row['mail_key'],
            )
        except MailOutcomeUnknown:
            accepted = False
        with conn:
            retry = now + delay if not accepted and row['attempts'] < 9 else None
            conn.execute("""UPDATE bts_brochure_requests SET sent_at=?,next_attempt=?
                WHERE token=? AND mail_key=? AND attempts=?""",
                (now if accepted else None, retry, row['token'], row['mail_key'], row['attempts'] + 1))
    return True


def register_brochures(app, connect, require_admin, send):
    wake = threading.Event()
    lock = threading.Lock()
    worker = None

    def deliver():
        while True:
            try:
                with app.app_context():
                    while deliver_next(connect, send, int(time.time())):
                        pass
            except Exception:
                app.logger.exception('Reprise différée de l’envoi des brochures BTS.')
            wake.wait(60)
            wake.clear()

    def start():
        nonlocal worker
        if app.testing:
            return
        with lock:
            if worker is None or not worker.is_alive():
                worker = threading.Thread(target=deliver, name='brochures-bts', daemon=True)
                worker.start()

    app.extensions['bts_brochures_start'] = start

    origins = {SITE, 'https://www.integraleacademy.com', 'https://integraleacademy.com'}

    @app.after_request
    def brochure_cors(response):
        if request.endpoint == 'request_bts_brochure':
            response.vary.add('Origin')
            origin = request.headers.get('Origin')
            if origin in origins:
                response.headers['Access-Control-Allow-Origin'] = origin
                response.headers['Access-Control-Allow-Methods'] = 'POST, OPTIONS'
                response.headers['Access-Control-Allow-Headers'] = 'Content-Type'
                response.headers['Access-Control-Max-Age'] = '600'
        return response

    @app.post('/api/bts/demande-brochure')
    def request_bts_brochure():
        if request.content_length and request.content_length > 4096:
            abort(413)
        try:
            contact = parse_contact(request.get_json(silent=True))
            if contact['bts'] not in PROGRAMMES:
                raise ValueError('Choisissez un BTS proposé par Intégrale Academy.')
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        ip = request.access_route[-1] if request.access_route else request.remote_addr or ''
        key = 'brochure:' + hmac.new(app.secret_key.encode(), ip.encode(), hashlib.sha256).hexdigest()
        token = issue_brochure(connect, contact, key, int(time.time()))
        if token is None:
            return jsonify(error='Plusieurs demandes ont déjà été reçues. Réessayez un peu plus tard.'), 429
        start()
        wake.set()
        response = jsonify(token=token)
        response.headers['Cache-Control'] = 'no-store'
        return response, 202

    @app.get('/brochures/bts/<token>')
    def download_bts_brochure(token):
        if not re.fullmatch('[a-f0-9]{32}', token):
            abort(404)
        with closing(connect()) as conn, conn:
            row = conn.execute('SELECT bts FROM bts_brochure_requests WHERE token=?', (token,)).fetchone()
            if not row or row['bts'] not in PROGRAMMES:
                abort(404)
            filename = f"BTS_{row['bts']}_2027.pdf"
            response = send_file(ASSETS / filename, mimetype='application/pdf', as_attachment=True,
                                 download_name=filename, conditional=True)
            if request.method == 'GET' and response.status_code in (200, 206):
                conn.execute('UPDATE bts_brochure_requests SET downloaded_at=COALESCE(downloaded_at,?) WHERE token=?',
                             (int(time.time()), token))
        response.headers.update({'Cache-Control': 'private, no-store', 'X-Robots-Tag': 'noindex, nofollow',
                                 'Referrer-Policy': 'no-referrer'})
        return response

    @app.get('/admin/prospects')
    def admin_prospects():
        if not require_admin():
            return redirect(url_for('login', next='/admin/prospects'))
        return render_template('admin_prospects.html', title='Prospects · Intégrale Academy',
                               prospects=prospect_directory(connect))
