"""Isolated practice accounts. Never create or impersonate a school identity.

The opt-in secret is a random token (at least 192 bits). Only its SHA-256
fingerprint belongs in CAMPUS_VISIT_HASH. Remove or rotate it to revoke visits.
Use the same sample content as the iOS simulator, even for the card images.
"""
from datetime import timedelta
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import time

from flask import abort, current_app, g, make_response, redirect, render_template, request, session

import planning_portal as calendar

SAMPLES = Path(__file__).resolve().parent / 'ios' / 'Previews'
HOMES = {'student': '/espace/mon-dossier', 'trainer': '/formateur', 'company': '/entreprise'}
LABELS = {'student': 'étudiant', 'trainer': 'formateur', 'company': 'entreprise'}
PAGES = {
    HOMES['student']: 'Mon dossier', '/espace/devoirs-notes': 'Mes devoirs',
    '/espace/resultats': 'Mes résultats',
    '/espace/pedagogie': 'Mes cours', '/espace/documents': 'Mes documents',
    '/espace/absences': 'Mes absences', '/espace/absences/justifier': 'Justifier une absence'
}
CARD = '/espace/documents/carte-etudiante/'
PERSONAL = ('admin_ok', '_student_auth', '_trainer_auth', '_company_auth', '_trainer_preview')


def _fingerprint():
    value = os.getenv('CAMPUS_VISIT_HASH', '')
    if current_app.secret_key in (None, '', b'', 'change-me', b'change-me'):
        return None
    return value if re.fullmatch('[a-f0-9]{64}', value) else None


def _tag(fingerprint):
    return hmac.digest(bytes.fromhex(fingerprint), b'campus-visit-v1', 'sha256').hex()


def _week(role, selected, today, practice=False):
    first = selected - timedelta(days=selected.weekday())
    last = first + timedelta(days=6)
    week = json.loads((SAMPLES / 'semaine.json').read_text(encoding='utf-8'))
    week.update(start=first.isoformat(), today=today.isoformat(), owner='sample-' + role,
                label=f'Du {first:%d/%m} au {last:%d/%m/%Y}')
    for offset, row in enumerate(week['days']):
        day = first + timedelta(days=offset)
        row.update(date=day.isoformat(), label=calendar._date_label(day))
        if role == 'trainer':
            row['courses'] = [c for c in row['courses'] if c['trainer'] == 'Léa Exemple']
            row['status'] = 'Cours' if row['courses'] else 'Aucun cours prévu'
        for course in row['courses']:
            course['id'] = row['date'] + '-' + course['id']
            if practice:
                course['room'] = 'Zoom · essai' if role == 'student' else 'Salle de test 3C'
    return week


def _overview(now, week, practice=False):
    home = json.loads((SAMPLES / 'accueil.json').read_text(encoding='utf-8'))
    today = now.date()
    row = week['days'][today.weekday()]
    home.update(day=row['label'], status=row['status'], nextLesson=None)
    home['tasks'][0]['detail'] = f'À rendre le {today + timedelta(days=2):%d/%m/%Y}'
    for offset in range(8):
        day = today + timedelta(days=offset)
        hour = now.strftime('%H:%M') if offset == 0 else ''
        for course in week['days'][day.weekday()]['courses']:
            if course['end'] > hour:
                lesson = {key: value for key, value in course.items() if key != 'id'}
                home['nextLesson'] = dict(lesson, day=calendar._date_label(day),
                                          live=course['start'] <= hour,
                                          zoom='https://zoom.us/test' if practice else '')
                return home
    return home


def _personal():
    return any(session.get(key) for key in PERSONAL) or getattr(g, 'student_preview', None)


def _token():
    if '_visit_token' not in session:
        session['_visit_token'] = secrets.token_urlsafe(32)
    return session['_visit_token']


def _check_post():
    expected = session.get('_visit_token')
    received = request.form.get('csrf_token', '')
    if not expected or not hmac.compare_digest(received.encode(), expected.encode()):
        abort(400)


def _page(role, **kwargs):
    visit = session.get('_campus_visit', {})
    return render_template('campus_visit.html', role=role, label=LABELS[role], home=HOMES[role],
                           csrf=_token(), pages=PAGES, nonce=g.visit_nonce,
                           practice=visit.get('practice', False), mark=visit.get('mark', 16),
                           attendance=visit.get('attendance', 'Présent'), **kwargs)


def _active_visit():
    visit = session.get('_campus_visit')
    if not visit:
        return None
    fingerprint = _fingerprint()
    if (_personal() or not fingerprint or visit['expires'] <= time.time()
            or not hmac.compare_digest(visit['tag'], _tag(fingerprint))):
        session.pop('_campus_visit', None)
        return None
    return visit


def _practice_card(name, specimen_signer):
    # No real card lookup, identifiers, template parameters or user-supplied content.
    from student_wallet_admin import _specimen
    from student_wallet import student_pass
    row, card = _specimen()
    row['id'] = 'campus-demonstration-specimen-v1'
    if name == 'essai.pdf':
        response = make_response(card.pdf)
        response.mimetype = 'application/pdf'
        return response
    sides = {'recto.pkpass': 'recto', 'verso.pkpass': 'verso', 'essai.pkpasses': 'both'}
    try:
        signer = specimen_signer()
    except ValueError:
        signer = None
    if not signer:
        abort(503, 'Cartes Apple est momentanément indisponible.')
    content = student_pass(row, card, signer, face=sides[name],
                           document_path=CARD+'essai.pdf', presentation_path='/espace/documents')
    response = make_response(content)
    response.mimetype = 'application/vnd.apple.pkpasses' if sides[name] == 'both' else 'application/vnd.apple.pkpass'
    return response


def register_campus_visit(app, specimen_signer):
    @app.context_processor
    def visit_link():
        if request.endpoint in ('candidate_login', 'company_login', 'trainer_login'):
            return dict(show_visit=bool(_fingerprint() and not _personal()
                                        and 'IntegraleCampus/' in request.user_agent.string))
        return {}

    @app.route('/application/visite/<role>', methods=['GET', 'POST'])
    def visit_login(role):
        fingerprint = _fingerprint()
        if role not in HOMES or not fingerprint:
            abort(404)
        if _personal():
            return 'Déconnectez-vous de votre espace personnel avant la démonstration.', 409
        failed = False
        if request.method == 'POST':
            _check_post()
            password = request.form.get('password', '')
            digest = hashlib.sha256(password.encode()).hexdigest()
            if (request.form.get('email', '').strip().lower() == 'campus@example.invalid'
                    and 28 <= len(password) <= 128 and hmac.compare_digest(digest, fingerprint)):
                session.pop('_visit_token', None)
                session['_campus_visit'] = dict(role=role, tag=_tag(fingerprint), expires=time.time() + 8 * 3600)
                return redirect(HOMES[role], 303)
            failed = True
        return _page(role, login=True, failed=failed), 401 if failed else 200

    @app.post('/application/visite/quitter')
    def visit_leave():
        _check_post()
        role = session.pop('_campus_visit', {}).get('role', 'student')
        session.pop('_visit_token', None)
        return redirect(HOMES[role].split('/mon-dossier')[0] + '/connexion', 303)

    @app.post('/application/visite/essais')
    def visit_practice():
        visit = _active_visit()
        if not visit or request.args:
            abort(403)
        _check_post()
        action = request.form.get('action')
        if action in ('start', 'stop'):
            visit = {key: visit[key] for key in ('role', 'expires', 'tag')}
            visit['practice'] = action == 'start'
        elif action == 'grade' and visit['role'] == 'trainer' and visit.get('practice'):
            mark = request.form.get('mark', '')
            status = request.form.get('attendance')
            if not re.fullmatch(r'(?:[0-9]|1[0-9]|20)', mark) or status not in ('Présent', 'Absent', 'En retard'):
                abort(400)
            visit.update(mark=int(mark), attendance=status)
        else:
            abort(400)
        session['_campus_visit'] = visit
        return redirect(HOMES[visit['role']], 303)

    @app.post('/application/visite/essais/justificatif')
    def visit_try_upload():
        visit = _active_visit()
        if not visit or visit['role'] != 'student' or not visit.get('practice') or request.args:
            abort(403)
        if request.mimetype != 'multipart/form-data':
            abort(415)
        _check_post()
        if request.form.get('blank') != 'yes':
            abort(400)
        # Use the normal file validation, but never call the persistence or messaging layer.
        from student_workspace import validated_files
        try:
            count = len(validated_files(request.files.getlist('documents')))
            if not count:
                raise ValueError('Sélectionne un document de test.')
        except ValueError as exc:
            return _page('student', title='Essai du justificatif', upload_error=str(exc)), 400
        return _page('student', title='Essai du justificatif', received=count)

    @app.before_request
    def visit_only():
        if request.path.startswith('/application/visite/'):
            g.visit_nonce = secrets.token_urlsafe(24)
            if request.method == 'POST':
                limit = 21 * 1024 * 1024 if request.endpoint == 'visit_try_upload' else 4096
                if request.content_length is None:
                    abort(400)
                if request.content_length > limit:
                    abort(413)
            return
        visit = _active_visit()
        if not visit:
            return
        role = visit['role']
        practice = visit.get('practice', False)
        path = request.path
        if not (path.startswith(('/espace/', '/entreprise/', '/formateur/', '/application/ios/'))
                or path in HOMES.values()):
            return
        g.visit_nonce = secrets.token_urlsafe(24)
        if request.method not in ('GET', 'HEAD'):
            abort(403)
        if path == f'/application/ios/{role}/semaine' and role in ('student', 'trainer'):
            if set(request.args) - {'date'} or len(request.args.getlist('date')) > 1:
                abort(400)
            try:
                selected = calendar._requested_day(request.args.get('date'))
            except ValueError:
                abort(400)
            return _week(role, selected, calendar._now_paris().date(), practice)
        if request.args:
            abort(400)
        now = calendar._now_paris()
        today = now.date()
        if role == 'student':
            if practice and path in (CARD+'recto.pkpass', CARD+'verso.pkpass', CARD+'essai.pkpasses', CARD+'essai.pdf'):
                return _practice_card(path.rsplit('/', 1)[1], specimen_signer)
            if path in (CARD + 'recto.png', CARD + 'verso.png'):
                response = make_response((SAMPLES / path.rsplit('/', 1)[1]).read_bytes())
                response.mimetype = 'image/png'
                response.headers['X-Campus-Specimen'] = '1'
                return response
            if path == '/application/ios/student/accueil' or path in PAGES:
                week = _week(role, today, today, practice)
                overview = _overview(now, week, practice)
                if path == '/application/ios/student/accueil':
                    return overview
                return _page(role, title=PAGES[path], week=week, overview=overview)
        elif path == HOMES[role]:
            return _page(role, title='Mes cours' if role == 'trainer' else 'Mon alternant',
                         week=_week(role, today, today, practice))
        abort(404)

    @app.after_request
    def protect_visit(response):
        nonce = getattr(g, 'visit_nonce', None)
        if nonce:
            response.headers.update({'Cache-Control': 'private, no-store', 'Referrer-Policy': 'no-referrer',
                                     'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY',
                                     'Content-Security-Policy': "default-src 'none'; img-src 'self'; "
                                     f"style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'; "
                                     "form-action 'self'; frame-ancestors 'none'; base-uri 'none'"})
            response.vary.add('Cookie')
        return response
