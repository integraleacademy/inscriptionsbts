from datetime import date
from io import BytesIO
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup
from pypdf import PdfReader
from pytest import approx

import security_intake
import utils
from security_brochure import BROCHURE
from security_interest import retry_pending_interest
from test_admissions_2027 import application, client
from test_formation_intake import security_data, security_submission


PATH = '/formulaireparcoursalternance'


def interest_data(client):
    page = BeautifulSoup(client.get(PATH).data, 'html.parser')
    return dict(csrf=page.select_one('[name=csrf]')['value'],
                submission_token=page.select_one('[name=submission_token]')['value'],
                first_name='Émilie', last_name='Le Gall', phone='06 12 34 56 78',
                email='emilie@example.test', age='28')


def test_brochure_opens_inline_in_a_new_tab_before_sending_a_callback_request(client):
    page = BeautifulSoup(client.get(PATH).data, 'html.parser')
    assert 'au centre de formation et en entreprise' in page.get_text()
    link = page.select_one('a.brochure-link')
    assert 'Télécharger la brochure 2027' in link.get_text()
    assert link['target'] == '_blank' and 'noopener' in link['rel']
    assert not link.has_attr('download')
    brochure = client.get(link['href'])
    assert brochure.status_code == 200 and brochure.mimetype == 'application/pdf'
    assert brochure.headers['Content-Disposition'] == 'inline; filename=Brochure-Parcours-securite-alternance-2027-doubles-pages.pdf'
    assert brochure.data.startswith(b'%PDF-')
    download = client.get(PATH + '/brochure')
    assert download.headers['Content-Disposition'].startswith('attachment;')
    assert download.data == BROCHURE.read_bytes()


def test_preview_pairs_interior_pages_in_reading_order(client):
    preview = PdfReader(BytesIO(client.get(PATH + '/brochure?apercu=1').data))
    original = PdfReader(BROCHURE)
    assert len(original.pages) == 16
    assert preview.page_labels == ['1', '2–3', '4–5', '6–7', '8–9', '10–11', '12–13', '14–15', '16']
    groups = [[0], [1, 2], [3, 4], [5, 6], [7, 8], [9, 10], [11, 12], [13, 14], [15]]
    for spread, indices in zip(preview.pages, groups, strict=True):
        pages = [original.pages[index] for index in indices]
        assert spread.cropbox.width == approx(sum(page.cropbox.width for page in pages))
        assert spread.cropbox.height == approx(max(page.cropbox.height for page in pages))
        original_words = ' '.join(page.extract_text() for page in pages).split()
        assert spread.extract_text().split() == original_words


def test_callback_sends_five_fields_to_aurelie_and_clement_once_without_enrolment(client, monkeypatch):
    page = BeautifulSoup(client.get(PATH).data, 'html.parser')
    assert {field['name'] for field in page.select('input[required]')} == {
        'first_name', 'last_name', 'phone', 'email', 'age'}
    assert page.select_one('[name=age]')['max'] == '28'
    monkeypatch.setattr(application, 'send_mail', utils.send_mail)
    monkeypatch.setattr(utils, 'BREVO_KEY', 'local-test')
    data = interest_data(client)
    with patch('utils.requests.post', return_value=Mock(ok=True, json=lambda: {'messageId': 'accepted'})) as transport:
        response = client.post(PATH, data=data)
        assert response.status_code == 303
        assert 'Ta demande de rappel est enregistrée' in client.get(response.location).text
        assert client.post(PATH, data=data).status_code == 303
    body = transport.call_args.kwargs['json']
    assert transport.call_count == 1
    assert body['to'] == [{'email': 'aurelie@integraleacademy.com'}]
    assert body['cc'] == [{'email': 'clement@integraleacademy.com'}]
    assert 'bcc' not in body
    assert body['replyTo']['email'] == data['email']
    assert all(value in body['textContent'] for value in ('Émilie', 'LE GALL', '28 ans', '0612345678', data['email']))
    assert 'tel:0612345678' in body['htmlContent']
    with application.db() as conn:
        assert conn.execute('SELECT contact FROM security_interest_requests').fetchall()[0][0] is None
        assert conn.execute('SELECT count(*) FROM candidats').fetchone()[0] == 0


def test_rejected_contacts_never_send_or_queue(client, monkeypatch):
    sender = Mock()
    monkeypatch.setattr(application, 'send_mail', sender)
    data = interest_data(client)
    for field, invalid in [('age', '29'), ('age', '30'), ('age', '-1'), ('age', '28.5'), ('age', ''),
                           ('first_name', ' '), ('last_name', ''), ('email', 'invalide'), ('phone', '123')]:
        response = client.post(PATH, data={**data, field: invalid})
        assert response.status_code == 422
        assert BeautifulSoup(response.data, 'html.parser').select_one('[role=alert]')
    for change in ({'csrf': 'expired'}, {'website': 'bot'}, {'submission_token': 'wrong'}):
        assert client.post(PATH, data={**data, **change}).status_code == 400
    sender.assert_not_called()
    with application.db() as conn:
        assert conn.execute('SELECT count(*) FROM security_interest_requests').fetchone()[0] == 0


def test_mail_outage_retries_without_another_submission(client, monkeypatch):
    sender = Mock(side_effect=[False, 'accepted'])
    monkeypatch.setattr(application, 'send_mail', sender)
    assert client.post(PATH, data=interest_data(client)).status_code == 303
    with application.db() as conn:
        assert conn.execute('SELECT contact FROM security_interest_requests').fetchone()[0]
        conn.execute('UPDATE security_interest_requests SET retry_at=0')
    retry_pending_interest(application.db, sender)
    retry_pending_interest(application.db, sender)
    assert sender.call_count == 2
    assert sender.call_args_list[0] == sender.call_args_list[1]


def test_full_application_uses_age_on_the_day_of_submission(client, monkeypatch):
    monkeypatch.setattr(security_intake, 'today', lambda: date(2026, 12, 4))
    path = '/parcoursalternance/candidature'
    page = BeautifulSoup(client.get(path + '?etape=dossier').data, 'html.parser')
    assert page.select_one('#application-form')['data-age-limit'] == '29'
    assert 'moins de 29 ans' in page.select_one('[data-field=birth_date]').text
    data = security_data(client)
    for birthday in ('1997-12-03', '1997-12-04'):
        response = client.post(path, data=security_submission({**data, 'birth_date': birthday}))
        assert response.status_code == 400 and 'moins de 29 ans' in response.json['error']
    valid = security_submission({**data, 'birth_date': '1997-12-05'})
    nir = '2971275123456'
    valid['num_secu'] = nir + str(97 - int(nir) % 97).zfill(2)
    response = client.post(path, data=valid)
    assert response.status_code == 201 and response.json['ok'], response.json
