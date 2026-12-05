"""One-time certificate setup and renewal by the school's administrators."""
from contextlib import closing
from datetime import date
from io import BytesIO

from flask import abort, redirect, render_template, request, send_file, session, url_for
from PIL import Image, ImageDraw

from candidate_messages import _equal
from security_intake import today as paris_today
from student_card_copies import StudentCard, present_card
from student_cards import student_card_dates, student_card_pdf
from student_wallet import PASS_TYPE, activate_certificate, certificate_request, current_signer, student_pass


SPECIMEN_PDF = '/admin/parametres/apple-wallet/specimen.pdf'
SPECIMEN_PRESENTATION = '/admin/parametres/apple-wallet/specimen/presenter/<face>'


def _specimen():
    today = paris_today()
    year = today.year if today.month >= 9 else today.year - 1
    row = dict(id='wallet-specimen', nom='SPÉCIMEN', prenom='Camille', date_naissance='2005-04-12',
               rentree_annee=year, mode='presentiel', bts='PI')
    photo = Image.new('RGB', (240, 300), '#e6e9ef')
    drawing = ImageDraw.Draw(photo)
    drawing.ellipse((75, 35, 165, 135), fill='#8795a7')
    drawing.ellipse((20, 145, 220, 350), fill='#8795a7')
    dates = student_card_dates(row, today)
    pdf = student_card_pdf(row, photo, start=dates['start'], end=dates['end'], specimen=True)
    return row, StudentCard(pdf, date.fromisoformat(dates['start']), date.fromisoformat(dates['end']), False)


def register_wallet_settings(app, db_connect, require_admin):
    app.jinja_env.globals['has_student_wallet_settings'] = True
    @app.after_request
    def private_wallet_settings(response):
        if request.endpoint in ('admin_student_wallet', 'admin_wallet_specimen'):
            response.cache_control.private = True
            response.cache_control.no_store = True
            response.headers['X-Content-Type-Options'] = 'nosniff'
            response.headers['Referrer-Policy'] = 'no-referrer'
            response.vary.add('Cookie')
        return response

    @app.get(SPECIMEN_PRESENTATION, defaults={'extension': 'presentation'})
    @app.get('/admin/parametres/apple-wallet/specimen-<style>.<extension>')
    @app.get('/admin/parametres/apple-wallet/specimen.<extension>')
    def admin_wallet_specimen(extension, face=None, style=None):
        if style is not None and (style != 'modele' or extension != 'pkpasses'):
            abort(404)
        if extension not in ('pdf', 'pkpasses') and not (extension == 'presentation' and face in ('recto', 'verso')):
            abort(404)
        if not require_admin():
            return redirect(url_for('login', next=request.path))
        row, card = _specimen()
        if face:
            return present_card(card, face, SPECIMEN_PDF)
        if extension == 'pdf':
            return send_file(BytesIO(card.pdf), mimetype='application/pdf', download_name='Specimen_recto_verso.pdf')
        with closing(db_connect()) as conn:
            try:
                signer = current_signer(conn, app.secret_key)
            except ValueError:
                signer = None
        if not signer:
            abort(503, 'Cartes Apple est momentanément indisponible.')
        bundle = student_pass(row, card, signer, face='both', facsimile=style == 'modele', document_path=SPECIMEN_PDF,
                              presentation_path=SPECIMEN_PRESENTATION)
        return send_file(BytesIO(bundle), mimetype='application/vnd.apple.pkpasses', download_name='Specimen_recto_verso.pkpasses')

    @app.route('/admin/parametres/apple-wallet', methods=['GET', 'POST'])
    def admin_student_wallet():
        if not require_admin():
            if request.method == 'GET':
                return redirect(url_for('login', next=request.path))
            abort(403)
        problem, expires, status = None, None, 200
        with closing(db_connect()) as conn:
            if request.method == 'POST':
                if not _equal(request.form.get('csrf_token'), session.get('_candidate_message_csrf')):
                    abort(403)
                try:
                    action = request.form.get('action')
                    if action == 'csr':
                        with conn:
                            csr = certificate_request(conn, app.secret_key)
                        return send_file(BytesIO(csr), mimetype='application/pkcs10', as_attachment=True,
                                         download_name='Integrale_Academy.certSigningRequest')
                    if action != 'install':
                        abort(400)
                    uploaded = request.files.get('certificate')
                    data = uploaded.read(16385) if uploaded else b''
                    if not data or len(data) > 16384:
                        raise ValueError('Sélectionnez le fichier .cer téléchargé sur Apple Developer.')
                    with conn:
                        activate_certificate(conn, app.secret_key, data)
                    return redirect(url_for('admin_student_wallet'), code=303)
                except ValueError as exc:
                    problem, status = str(exc), 400
            try:
                signer = current_signer(conn, app.secret_key)
                if signer:
                    expires = signer[1].not_valid_after_utc.strftime('%d/%m/%Y')
            except ValueError as exc:
                problem = problem or str(exc)
        return render_template('admin_student_wallet.html', title='Cartes Apple · Intégrale Academy',
                               pass_type=PASS_TYPE, expires=expires, problem=problem), status
