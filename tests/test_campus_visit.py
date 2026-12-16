from datetime import datetime
import hashlib
from pathlib import Path
import re
import secrets

from flask import Flask, session
import pytest

import campus_visit as visit
from test_admissions_2027 import client
from apple_campus import register_apple_campus


@pytest.fixture
def portal(monkeypatch):
    app = Flask('visit', template_folder=str(Path(visit.__file__).parent / 'templates'))
    app.config.update(SECRET_KEY=secrets.token_urlsafe(32), TESTING=True)
    token = secrets.token_urlsafe(24)
    monkeypatch.setenv('CAMPUS_VISIT_HASH', hashlib.sha256(token.encode()).hexdigest())
    monkeypatch.setattr(visit.calendar, '_now_paris', lambda: datetime(2026, 12, 31, 16, tzinfo=visit.calendar.PARIS))
    register_apple_campus(app, lambda: pytest.fail('A sample visit cannot access the database'))

    @app.get('/espace/mon-dossier')
    def student():
        return 'existing user' if session.get('_student_auth') else 'login'

    @app.get('/espace/connexion')
    def candidate_login():
        context = {}
        app.update_template_context(context)
        return str(context['show_visit'])

    return app.test_client(), token


def sign_in(portal, role='student'):
    client, token = portal
    path = '/application/visite/' + role
    page = client.get(path)
    assert page.status_code == 200 and 'no-store' in page.headers['Cache-Control']
    csrf = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)[1].decode()
    data = dict(email='campus@example.invalid', password=token, csrf_token=csrf)
    reply = client.post(path, data=data)
    assert reply.status_code == 303 and reply.location == visit.HOMES[role]
    with client.session_transaction() as state:
        assert not any(key in state for key in visit.PERSONAL)
        assert token not in str(state) and '_visit_token' not in state
    return client


def test_explicit_and_opt_in(portal, monkeypatch):
    client, token = portal
    path = '/application/visite/student'
    assert client.get('/espace/connexion').data == b'False'
    assert client.get('/espace/connexion', headers={'User-Agent':'IntegraleCampus/1.0'}).data == b'True'
    assert client.get('/application/visite/admin').status_code == 404
    assert client.post(path, data={'password':token}).status_code == 400
    client.get(path)
    with client.session_transaction() as state:
        csrf = state['_visit_token']
    for email, password in [('campus@example.invalid', 'x'*32), ('person@example.org', token)]:
        result = client.post(path, data=dict(email=email, password=password, csrf_token=csrf))
        assert result.status_code == 401 and token.encode() not in result.data
    assert client.get(visit.HOMES['student']).data == b'login'
    assert client.post(path, data={'password':'x'*5000}).status_code == 413
    for value in ('', 'invalid'):
        monkeypatch.setenv('CAMPUS_VISIT_HASH', value)
        assert client.get(path).status_code == 404


def test_student_workflow_and_scanner(portal):
    client = sign_in(portal)
    for path in visit.PAGES:
        res = client.get(path)
        assert res.status_code == 200 and b'data-hub data-csrf=' in res.data
        assert 'no-store' in res.headers['Cache-Control']
        assert "default-src 'none'" in res.headers['Content-Security-Policy']
    scan = client.get('/espace/absences/justifier').data
    assert b'type="file" name="documents"' in scan and b'enctype' not in scan
    home = client.get('/application/ios/student/accueil').json
    assert home['nextLesson']['day'] == 'lundi 4 janvier 2027'
    assert '02/01/2027' in home['tasks'][0]['detail']
    for face in ['recto', 'verso']:
        res = client.get(visit.CARD+face+'.png')
        assert res.headers['X-Campus-Specimen'] == '1'
        assert res.mimetype == 'image/png' and res.data.startswith(b'\x89PNG')
        assert client.get(visit.CARD+face+'.pkpass').status_code == 404
    assert client.post('/espace/absences/justifier').status_code == 403
    assert client.get('/espace/documents/anything').status_code == 404
    assert client.get('/application/ios/student/accueil?id=x').status_code == 400
    assert client.post('/application/visite/quitter').status_code == 400
    with client.session_transaction() as state:
        csrf = state['_visit_token']
    assert client.post('/application/visite/quitter', data={'csrf_token':csrf}).location == '/espace/connexion'
    assert client.get(visit.HOMES['student']).data == b'login'


@pytest.mark.parametrize('role', visit.HOMES)
def test_role_isolation(portal, role):
    client = sign_in(portal, role)
    for name, path in visit.HOMES.items():
        assert client.get(path).status_code == (200 if name == role else 404)
    if role != 'student':
        assert client.get('/application/ios/student/accueil').status_code == 404
        assert client.get(visit.CARD+'recto.png').status_code == 404
    for member in ['student', 'trainer']:
        path = f'/application/ios/{member}/semaine'
        if member != role:
            assert client.get(path).status_code == 404
            continue
        result = client.get(path+'?date=2027-01-12').json
        assert result['start'] == '2027-01-11' and result['today'] == '2026-12-31'
        assert len(result['days']) == 7
        courses = [c for d in result['days'] for c in d['courses']]
        assert courses and (role != 'trainer' or all(c['trainer'] == 'Léa Exemple' for c in courses))
        for query in ('date=bogus', 'date=2027-01-12&date=', 'id=x'):
            assert client.get(path+'?'+query).status_code == 400


@pytest.mark.parametrize('reason', ['rotate', 'remove', 'expire', 'personal'])
def test_revocation(portal, monkeypatch, reason):
    client = sign_in(portal)
    if reason in ('rotate', 'remove'):
        monkeypatch.setenv('CAMPUS_VISIT_HASH', secrets.token_hex(32) if reason == 'rotate' else '')
    else:
        with client.session_transaction() as state:
            if reason == 'expire':
                state['_campus_visit'] = dict(state['_campus_visit'], expires=0)
            else:
                state['_student_auth'] = {'id':'active'}
    assert client.get(visit.HOMES['student']).data == (b'existing user' if reason == 'personal' else b'login')
    with client.session_transaction() as state:
        assert '_campus_visit' not in state
    if reason == 'personal':
        assert client.get('/application/visite/student').status_code == 409


@pytest.mark.parametrize('role, entry', [('student', 'espace'), ('trainer', 'formateur'), ('company', 'entreprise')])
def test_visit_in_real_portal(client, monkeypatch, role, entry):
    import app as application
    monkeypatch.setitem(application.app.config, 'SECRET_KEY', secrets.token_urlsafe(32))
    token = secrets.token_urlsafe(24)
    monkeypatch.setenv('CAMPUS_VISIT_HASH', hashlib.sha256(token.encode()).hexdigest())
    link = f'/application/visite/{role}'
    assert link not in client.get(f'/{entry}/connexion').text
    client.environ_base['HTTP_USER_AGENT'] = 'Mobile/15E148 IntegraleCampus/1.0'
    page = client.get(visit.HOMES[role], follow_redirects=True)
    assert page.status_code == 200 and link in page.text
    assert 'googletagmanager' not in page.text and 'cdn.brevo.com' not in page.text
    sign_in((client, token), role)
    for path in (visit.PAGES if role == 'student' else [visit.HOMES[role]]):
        page = client.get(path)
        assert page.status_code == 200 and 'données sont fictives' in page.text
    if role == 'student':
        assert client.get('/application/ios/student/accueil').json['firstName'] == 'Camille'
        assert client.get(visit.CARD + 'recto.png').mimetype == 'image/png'
        assert client.get('/espace/documents/certificat-scolarite.pdf').status_code == 404
    assert client.get('/admin', follow_redirects=False).status_code in (301, 302, 303, 401, 403)
    with application.db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM candidats').fetchone()[0] == 0
