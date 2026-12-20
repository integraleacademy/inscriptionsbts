"""Authenticated, disposable demo actions used from the unchanged iOS build."""
import hashlib
from io import BytesIO
import json
import secrets
from zipfile import ZipFile

import pytest
from cryptography import x509
from pypdf import PdfReader, PdfWriter

import campus_visit as visit
import student_wallet as wallet
from test_admissions_2027 import application, client
from test_campus_visit import portal, sign_in
from test_student_wallet import authority, issue

PRACTICE = '/application/visite/essais'
UPLOAD = PRACTICE + '/justificatif'
HOME = '/application/ios/student/accueil'
WEEK = '/application/ios/student/semaine'


def action(c, name, **fields):
    with c.session_transaction() as state:
        csrf = state['_visit_token']
    return c.post(PRACTICE, data=dict(action=name, csrf_token=csrf, **fields))


def start(c, role='student'):
    assert 'Activer les essais' in c.get(visit.HOMES[role]).text
    result = action(c, 'start')
    assert result.status_code == 303 and result.location == visit.HOMES[role]
    assert 'Revenir à la visite simple' in c.get(visit.HOMES[role]).text


def test_reversible_student_controls(portal):
    c = sign_in(portal)
    assert c.get(HOME).json['nextLesson']['zoom'] == ''
    before = c.get(WEEK).json
    assert c.get(visit.CARD + 'recto.pkpass').status_code == 404
    assert c.post(PRACTICE, data={'action':'start'}).status_code == 400
    assert c.post(UPLOAD, data={'x':'y'}).status_code == 403
    start(c)
    assert c.get(HOME).json['nextLesson']['zoom'] == 'https://zoom.us/test'
    assert c.get(WEEK).json['days'] != before['days']
    assert c.get(WEEK).json['owner'] == before['owner']
    assert c.get(visit.CARD+'verso.png').headers['X-Campus-Specimen']=='1'
    assert 'essai.pkpasses' in c.get('/espace/documents').text
    assert c.get(visit.CARD+'other.pkpass').status_code == 404
    assert c.get(visit.CARD+'recto.pkpass?id=other').status_code == 400
    assert c.post('/espace/absences/justifier').status_code == 403
    assert action(c, 'grade', mark='20', attendance='Présent').status_code==400
    assert action(c, 'stop').status_code == 303
    assert c.get(WEEK).json == before and not c.get(HOME).json['nextLesson']['zoom']
    assert c.get(visit.CARD + 'recto.pkpass').status_code == 404
    assert c.post(UPLOAD, data={'x':'y'}).status_code == 403


def test_blank_upload_validation_no_filing(portal):
    c = sign_in(portal)
    start(c)
    form = c.get('/espace/absences/justifier').text
    assert UPLOAD in form and 'type="file" name="documents"' in form
    with c.session_transaction() as state:
        csrf = state['_visit_token']
        prior = dict(state)
    buf = BytesIO()
    doc = PdfWriter()
    doc.add_blank_page(width=400, height=600)
    doc.write(buf)

    def send(data, blank='yes', token=csrf):
        return c.post(UPLOAD, data=dict(csrf_token=token, blank=blank,
                                        documents=(BytesIO(data), 'TestFeuille.pdf')))
    assert send(buf.getvalue(), token='invalid').status_code == 400
    assert send(buf.getvalue(), blank='no').status_code == 400
    assert send(b'not a PDF').status_code == 400
    reply = send(buf.getvalue())
    assert reply.status_code == 200 and 'Envoi de test réussi' in reply.text
    assert 'TestFeuille' not in reply.text and reply.cache_control.no_store
    with c.session_transaction() as state:
        assert dict(state) == prior


@pytest.mark.parametrize('role', ['company','trainer'])
def test_non_student_practice_is_session_only(portal, role):
    c = sign_in(portal, role)
    start(c, role)
    assert c.post(UPLOAD, data={'a':'b'}).status_code == 403
    assert c.get(visit.CARD+'recto.pkpass').status_code == 404
    assert c.get(HOME).status_code == 404
    if role == 'company':
        assert 'Assiduité et résultats' in c.get('/entreprise').text
        assert action(c,'grade',mark='19',attendance='En retard').status_code == 400
    else:
        assert action(c,'grade',mark='99',attendance='Absent').status_code==400
        assert action(c,'grade',mark='19',attendance='En retard').status_code==303
        assert 'En retard · 19 / 20' in c.get('/formateur').text
        assert c.post('/formateur/devoirs-notes/enregistrer').status_code==403
        assert action(c,'stop').status_code==303
        start(c,role)
        assert 'Présent · 16 / 20' in c.get('/formateur').text


def test_controls_require_active_visit(portal, monkeypatch):
    c = portal[0]
    assert c.post(PRACTICE,data=dict(action='start')).status_code==403
    sign_in(portal)
    start(c)
    monkeypatch.delenv('CAMPUS_VISIT_HASH')
    assert action(c,'start').status_code==403
    with c.session_transaction() as state:
        assert '_campus_visit' not in state


def test_sample_wallet_is_fixed_and_not_a_student_dossier(client, monkeypatch, authority):
    secret = secrets.token_urlsafe(32)
    monkeypatch.setitem(application.app.config, 'SECRET_KEY', secret)
    token = secrets.token_urlsafe(24)
    monkeypatch.setenv('CAMPUS_VISIT_HASH',hashlib.sha256(token.encode()).hexdigest())
    sign_in((client,token))
    start(client)
    assert client.get(visit.CARD+'recto.pkpass').status_code==503
    with application.db() as conn:
        csr=x509.load_pem_x509_csr(wallet.certificate_request(conn,secret))
        wallet.activate_certificate(conn,secret,issue(csr,authority))
    pdf = PdfReader(BytesIO(client.get(visit.CARD+'essai.pdf').data))
    assert len(pdf.pages)==2 and all('SPÉCIMEN' in page.extract_text() for page in pdf.pages)
    serials=set()
    for side in ['recto','verso']:
        resp = client.get(visit.CARD+side+'.pkpass')
        assert resp.mimetype=='application/vnd.apple.pkpass' and resp.cache_control.no_store
        with ZipFile(BytesIO(resp.data)) as archive:
            data=json.loads(archive.read('pass.json'))
            assert 'SPÉCIMEN' in data['description'] and archive.read('signature')
            assert data['passTypeIdentifier']==wallet.PASS_TYPE and data['sharingProhibited']
            assert '/admin/' not in str(data)
            serials.add(data['serialNumber'])
    assert len(serials)==2
    with ZipFile(BytesIO(client.get(visit.CARD+'essai.pkpasses').data)) as double:
        assert len(double.namelist())==2
    with application.db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM candidats').fetchone()[0]==0
