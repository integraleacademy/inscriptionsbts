"""Callback requests for the security apprenticeship, separate from candidate dossiers."""
from contextlib import closing
import json
import logging
import re
import time
from uuid import UUID

from flask import redirect, render_template, request, session, url_for

from branded_email import SECURITY_COVER, render_branded_email
from school_email import SENDERS
from security_brochure import send_security_brochure, send_security_planning
from security_intake import SECURITY_AGE_LIMIT, contact_details
from utils import MailOutcomeUnknown


def interest_contact(data):
    age = data.get('age', '').strip()
    if not re.fullmatch(r'[0-9]{1,3}', age) or int(age) < 1:
        raise ValueError('Indique ton âge en années révolues.')
    if int(age) >= SECURITY_AGE_LIMIT:
        raise ValueError(f'Ce parcours est réservé aux personnes de moins de {SECURITY_AGE_LIMIT} ans.')
    return dict(contact_details(data), age=int(age))


def deliver_interest(connect, send_mail, key):
    # Claim before contacting Brevo so the web request and the maintenance
    # worker cannot both send the same callback at the same time.
    now = int(time.time())
    with closing(connect()) as conn, conn:
        row = conn.execute("""
            UPDATE security_interest_requests
               SET retry_at = ? + CASE WHEN attempts < 3 THEN 300 ELSE 3600 END,
                   attempts = attempts + 1
             WHERE request_key = ? AND contact IS NOT NULL AND retry_at <= ?
             RETURNING contact
        """, (now, key, now)).fetchone()
    if row is None:
        return

    contact = json.loads(row['contact'])
    subject = f"Demande de rappel · Parcours alternance · {contact['first_name']} {contact['last_name']}"
    html = render_branded_email('Demande de rappel', accent_title='Parcours sécurité en alternance',
                                template='emails/security_interest.html', eyebrow='Admissions',
                                cover=SECURITY_COVER, contact=contact)
    try:
        sent = send_mail(SENDERS['aurelie']['email'], subject, html, copy_admin=False, cc=[SENDERS['clement']['email']],
                         reply_to=contact['email'], private=True, idempotency_key=str(UUID(key)))
    except MailOutcomeUnknown:
        sent = False
    if sent:
        # Keep only the used form token to recognize a replay.
        with closing(connect()) as conn, conn:
            conn.execute('UPDATE security_interest_requests SET contact=NULL WHERE request_key=?', (key,))
    else:
        logging.getLogger(__name__).warning('Parcours alternance : notification de rappel en attente (%s)', key)


def retry_pending_interest(connect, send_mail):
    now = int(time.time())
    with closing(connect()) as conn, conn:
        conn.execute('DELETE FROM security_interest_requests WHERE contact IS NULL AND created_at < ?',
                     (now - 2 * 86400,))
        due = conn.execute("""SELECT request_key FROM security_interest_requests
                               WHERE contact IS NOT NULL AND retry_at <= ? ORDER BY retry_at LIMIT 10""",
                           (now,)).fetchall()
    for row in due:
        deliver_interest(connect, send_mail, row['request_key'])


def register_security_interest(app, connect, send_mail, credentials, check_request, rate_allowed):
    scope = 'security-interest'

    @app.get('/parcoursalternance/planning/<session_key>.pdf')
    def security_planning(session_key):
        return send_security_planning(session_key)

    @app.get('/formulaireparcoursalternance/brochure')
    def security_interest_brochure():
        return send_security_brochure(preview=request.args.get('apercu') == '1')

    @app.route('/formulaireparcoursalternance', methods=['GET', 'POST'], strict_slashes=False)
    def security_interest():
        def form(*, error='', status=200):
            return render_template('parcours_alternance/interest.html', error=error, values=request.form,
                                   age_limit=SECURITY_AGE_LIMIT, **credentials(scope)), status

        if request.method != 'POST':
            if request.args.get('envoye') == '1' and session.get('security_interest_received'):
                return render_template('parcours_alternance/interest.html', received=True)
            return form()

        data = request.form.to_dict()
        try:
            key = check_request(data, scope)
        except ValueError as error:
            return form(error=str(error), status=400)
        if not rate_allowed('security-interest:'):
            return form(error='Trop de tentatives. Réessaie plus tard.', status=429)
        try:
            contact = interest_contact(data)
        except ValueError as error:
            return form(error=str(error), status=422)

        with closing(connect()) as conn, conn:
            conn.execute("""INSERT INTO security_interest_requests(request_key, contact, created_at)
                            VALUES(?, ?, ?) ON CONFLICT(request_key) DO NOTHING""",
                         (key, json.dumps(contact, ensure_ascii=False), int(time.time())))
        deliver_interest(connect, send_mail, key)
        session['security_interest_received'] = True
        return redirect(url_for('security_interest', envoye=1, _anchor='demande'), code=303)
