from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import BytesIO
from unittest.mock import Mock
import time

from bs4 import BeautifulSoup
import pytest
from pypdf import PdfReader

from test_admissions_2027 import application, auth, client
from bts_brochures import PROGRAMMES, SITE, deliver_next
from utils import MailOutcomeUnknown

API = '/api/bts/demande-brochure'
FORM = dict(nom='Martin', prenom='Camille', email='Camille@example.test', tel='+33 6 12 34 56 78', bts='MOS')


@pytest.fixture(autouse=True)
def isolate_worker(monkeypatch):
    monkeypatch.setitem(application.app.config, 'TESTING', True)


def submit(client, **values):
    result = client.post(API, json={**FORM, **values}, headers={'Origin': SITE})
    assert result.status_code == 202
    return result.json['token']


@pytest.mark.parametrize('code', PROGRAMMES)
def test_email_and_pdf_match_requested_course(client, code):
    token = submit(client, bts=code)
    now = int(time.time())
    sender = Mock(return_value='accepted')
    assert deliver_next(application.db, sender, now)
    assert not deliver_next(application.db, sender, now)
    (to, subject, html), options = sender.call_args
    body = BeautifulSoup(html, 'html.parser')
    assert to == 'camille@example.test' and code in subject and options['copy_admin'] is False
    assert 'Bonjour Camille' in body.get_text() and 'Aurélie BAYARD-CHAUSSEZ' in body.get_text()
    assert PROGRAMMES[code]['rhythm'] in body.get_text()
    download = '/brochures/bts/' + token
    assert body.find('a', string=lambda value: value and 'Télécharger ma brochure PDF' in value)['href'].endswith(download)
    assert client.head(download).status_code == 200
    assert client.get('/admin/prospects').status_code == 302
    auth(client)
    assert 'E-mail envoyé' in client.get('/admin/prospects').text
    response = client.get(download)
    assert response.status_code == 200 and response.mimetype == 'application/pdf'
    assert f'BTS_{code}_2027.pdf' in response.headers['Content-Disposition']
    assert len(PdfReader(BytesIO(response.data)).pages) == 12
    assert 'PDF téléchargé' in client.get('/admin/prospects').text


def test_one_contact_multiple_interests_and_automatic_conversion(client):
    one = submit(client)
    assert submit(client, email='  camille@EXAMPLE.TEST ') == one
    assert submit(client, bts='GPME') != one
    auth(client)
    page = BeautifulSoup(client.get('/admin/prospects').data, 'html.parser')
    rows = page.select('.directory-table tbody tr')
    assert len(rows) == 1 and 'BTS GPME' in rows[0].text and 'BTS MOS' in rows[0].text
    with closing(application.db()) as conn, conn:
        conn.execute("""INSERT INTO candidats(id,email,statut) VALUES('new','   CAMILLE@EXAMPLE.TEST','preinscription')""")
    assert 'Aucun prospect' in client.get('/admin/prospects').text
    assert submit(client, bts='CG')
    assert 'Aucun prospect' in client.get('/admin/prospects').text


def test_existing_candidate_and_identity_match_after_email_change(client):
    with closing(application.db()) as conn, conn:
        conn.execute("""INSERT INTO candidats(id,nom,prenom,tel,email,statut)
            VALUES('first','Martin','Camille','06.12.34.56.78','another@example.test','confirmee')""")
    submit(client)
    submit(client, prenom='Anne', email='anne@example.test')
    auth(client)
    page = client.get('/admin/prospects').text
    assert 'anne@example.test' in page and 'camille@example.test' not in page
    with closing(application.db()) as conn, conn:
        conn.execute("UPDATE candidats SET email='anne@EXAMPLE.test',statut='validee' WHERE id='first'")
    assert 'Aucun prospect' in client.get('/admin/prospects').text


def test_concurrent_requests_and_retry_after_provider_failure(client):
    def request_copy(_):
        with application.app.test_client() as visitor:
            return submit(visitor)

    with ThreadPoolExecutor(max_workers=4) as threads:
        assert len(set(threads.map(request_copy, range(4)))) == 1
    now = int(time.time())
    sender = Mock(side_effect=[MailOutcomeUnknown(), 'accepted'])
    with ThreadPoolExecutor(max_workers=2) as threads:
        assert sorted(threads.map(lambda _: deliver_next(application.db, sender, now), range(2))) == [False, True]
    assert deliver_next(application.db, sender, now + 61)
    assert sender.call_args_list[0].kwargs['idempotency_key'] == sender.call_args_list[1].kwargs['idempotency_key']


def test_form_validation_and_cors(client):
    for content in ({}, {**FORM, 'email':'bad'}, {**FORM, 'tel':'hello'}, {**FORM, 'bts':'APS'}):
        assert client.post(API, json=content).status_code == 400
    preflight = client.options(API, headers={'Origin':SITE, 'Access-Control-Request-Method':'POST'})
    assert preflight.headers['Access-Control-Allow-Origin'] == SITE
    assert 'Access-Control-Allow-Origin' not in client.options(API, headers={'Origin':'https://example.test'}).headers
    assert client.get('/brochures/bts/invalid').status_code == 404
    assert client.get('/brochures/bts/' + 'a' * 32).status_code == 404
