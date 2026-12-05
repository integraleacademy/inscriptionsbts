"""One-time certificate setup and renewal by the school's administrators."""
from contextlib import closing
from io import BytesIO

from flask import abort, redirect, render_template, request, send_file, session, url_for

from candidate_messages import _equal
from student_wallet import PASS_TYPE, activate_certificate, certificate_request, current_signer


def register_wallet_settings(app, db_connect, require_admin):
    app.jinja_env.globals['has_student_wallet_settings'] = True
    @app.after_request
    def private_wallet_settings(response):
        if request.endpoint == 'admin_student_wallet':
            response.cache_control.private = True
            response.cache_control.no_store = True
            response.headers['X-Content-Type-Options'] = 'nosniff'
            response.headers['Referrer-Policy'] = 'no-referrer'
            response.vary.add('Cookie')
        return response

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
