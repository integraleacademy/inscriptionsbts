from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import BytesIO
from unittest.mock import Mock
from urllib.parse import urlsplit
import time

from bs4 import BeautifulSoup
import pytest
from pypdf import PdfReader

from test_admissions_2027 import application, auth, client
from bts_brochures import PROGRAMMES, SITE, deliver_next
from training_programs import BTS_LABELS
import utils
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
def test_email_and_pdf_match_requested_course(client, code, monkeypatch):
    token = submit(client, bts=code)
    now = int(time.time())
    transport = Mock(return_value=Mock(ok=True, json=lambda: {'messageId': 'accepted'}))
    monkeypatch.setattr(utils, 'BREVO_KEY', 'test')
    monkeypatch.setattr(utils.requests, 'post', transport)
    assert deliver_next(application.db, utils.send_mail, now)
    assert not deliver_next(application.db, utils.send_mail, now)
    transport.assert_called_once()
    message = transport.call_args.kwargs['json']
    assert message['to'] == [{'email': 'camille@example.test'}] and code in message['subject']
    assert message['sender'] == message['replyTo'] == {
        'name': 'Aurélie BAYARD-CHAUSSEZ · Intégrale Academy', 'email': 'aurelie@integraleacademy.com',
    }
    body = BeautifulSoup(message['htmlContent'], 'html.parser')
    copy = ' '.join(body.stripped_strings)
    assert 'Bonjour Camille' in copy
    assert f'Je fais suite à votre demande de renseignements concernant notre {BTS_LABELS[code]}' in copy
    assert body.select_one('.email-signature strong').text == 'Aurélie BAYARD-CHAUSSEZ'
    assert 'Aurélie BAYARD-CHAUSSEZ' in message['textContent']
    assert 'Responsable des BTS' in body.select_one('.email-signature').get_text()
    assert 'sur le campus de Puget-sur-Argens en présentiel ou 100 % en ligne à distance en visioconférence' in copy
    assert '0 € de frais de scolarité' in copy and 'dans le cadre du contrat d’apprentissage' in copy
    assert all(phrase not in copy.casefold() for phrase in ('en direct', 'entreprise', '12 pages'))
    download = '/brochures/bts/' + token
    assert body.find('a', string='Télécharger la brochure')['href'].endswith(download)
    application_link = body.find('a', string='Compléter mon dossier de candidature')['href']
    assert application_link == f'https://admissions.integraleconnect.com/candidature?bts={code}'
    assert application_link in message['textContent'] and download in message['textContent']
    monkeypatch.setattr(application, 'admissions_available', lambda: True)
    destination = urlsplit(application_link)
    form = BeautifulSoup(client.get(destination.path + '?' + destination.query).data, 'html.parser')
    assert [option['value'] for option in form.select('#application-form input[name=bts][checked]')] == [code]
    assert client.head(download).status_code == 200
    assert client.get('/admin/prospects').status_code == 302
    auth(client)
    assert 'E-mail envoyé' in client.get('/admin/prospects').text
    response = client.get(download)
    assert response.status_code == 200 and response.mimetype == 'application/pdf'
    assert f'BTS_{code}_2027.pdf' in response.headers['Content-Disposition']
    assert len(PdfReader(BytesIO(response.data)).pages) == 12
    assert 'PDF téléchargé' in client.get('/admin/prospects').text


@pytest.mark.parametrize('query', ['', '?bts=INCONNU'])
def test_unselected_application_keeps_course_choice(client, monkeypatch, query):
    monkeypatch.setattr(application, 'admissions_available', lambda: True)
    page = BeautifulSoup(client.get('/candidature' + query).data, 'html.parser')
    assert len(page.select('#application-form input[name=bts]')) == len(BTS_LABELS)
    assert not page.select_one('#application-form input[name=bts][checked]')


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
