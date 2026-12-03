"""Exercise delivery from the directory with a real dossier and an in-memory Brevo transport."""
import base64
import json
from pathlib import Path
from unittest.mock import Mock

from bs4 import BeautifulSoup
import pytest
import requests

import company_portal
import utils
from test_admissions_2027 import application, auth, client, seed


@pytest.fixture
def portfolio(client, monkeypatch):
    monkeypatch.setattr(application.app, 'secret_key', 'portfolio-tests')
    monkeypatch.setattr(application, 'send_mail', utils.send_mail)
    monkeypatch.setattr(utils, 'BREVO_KEY', 'local-test')
    response = Mock(ok=True)
    response.json.return_value = {'messageId': 'example-message'}
    transport = Mock(return_value=response)
    monkeypatch.setattr(utils.requests, 'post', transport)
    auth(client)
    seed(2027, 'candidate-a', 'preinscription')
    folder = Path(application.UPLOAD_DIR) / 'candidate-a'
    folder.mkdir(parents=True)
    (folder / 'cv.pdf').write_bytes(b'%PDF-1.4 example CV')
    (folder / 'identity.pdf').write_bytes(b'PRIVATE DOCUMENT')
    with application.db() as conn:
        company_portal.ensure_company_schema(conn)
        conn.execute("UPDATE candidats SET fichiers_cv=?, fichiers_ci=? WHERE id='candidate-a'", (json.dumps(['cv.pdf']), json.dumps(['identity.pdf'])))
        for cid, name, postcode, city, activity, code in [('a','Atelier du Sud','83480','Puget-sur-Argens','Sécurité privée','80.10Z'),
                                                            ('b','Studio Nord','75002','Paris','Commerce','47.11A')]:
            conn.execute('''INSERT INTO companies(id,name,contact,email,postal_code,city,activity_label,activity_code,created_at,updated_at)
                            VALUES(?,?,?,?,?,?,?,?,'now','now')''', (cid,name,'Direction',cid+'@example.test',postcode,city,activity,code))
    doc = BeautifulSoup(client.get('/admin/entreprises').data, 'html.parser')
    return client, doc.select_one('#company-selection [name=csrf_token]')['value'], transport


def prepare(client, csrf):
    result = client.post('/admin/entreprises/diffusions/preparer', data={'csrf_token': csrf, 'company_id': ['a','b']})
    assert result.status_code == 200
    form = BeautifulSoup(result.data, 'html.parser')
    assert form.select_one('#company-message-form')['action'].split('#')[0].endswith('/apercu')
    assert {r['value'] for r in form.select('[name=sender_id]')} == {'clement','aurelie'}
    assert {r['value'] for r in form.select('[name=layout]')} == {'crm','letter'}
    assert not form.select('[name=preview_token]')
    return dict(csrf_token=csrf, envelope=form.select_one('[name=envelope]')['value'],
                recipient=[r['value'] for r in form.select('[name=recipient]')], subject='CV en alternance',
                body='Bonjour,\nVoici le CV demandé.', cv=form.select('select[name=cv] option')[1]['value'])


def preview_mailing(client, fields):
    result = client.post('/admin/entreprises/diffusions/apercu', data=fields)
    assert result.status_code == 200
    page = BeautifulSoup(result.data, 'html.parser')
    return {**fields, 'preview_token':page.select_one('[name=preview_token]')['value']}, page


def test_filters_roles_edit_and_company_scope(portfolio):
    client, csrf, transport = portfolio
    for area in ('83','83480','puget','83 puget','Var','83 · Var','Provence-Alpes-Côte d’Azur'):
        response = client.get('/admin/entreprises', query_string=dict(area=area, activity='securite'))
        assert [x['value'] for x in BeautifulSoup(response.data, 'html.parser').select('[name=company_id]')] == ['a']
    fields = dict(csrf_token=csrf, name='Lou Martin', role='Maître d’apprentissage', phone='0612345678', email='')
    assert client.post('/admin/entreprises/a/interlocuteurs/nouveau', data=fields).status_code == 303
    with application.db() as conn:
        cid = conn.execute('SELECT id FROM company_contacts').fetchone()[0]
    doc = client.get('/admin/entreprises/a?tab=contacts')
    assert 'tel:0612345678' in doc.text and 'Maître d’apprentissage' in doc.text
    edit_url = '/admin/entreprises/a/interlocuteurs/' + cid
    assert client.post(edit_url.replace('/a/', '/b/'), data={**fields, 'version': 1}).status_code == 404
    assert client.post(edit_url, data={**fields, 'role':'Recrutement', 'version':1}).status_code == 303
    assert client.post(edit_url, data={**fields, 'version':1}).status_code == 409
    assert client.get('/admin/entreprises', query_string={'q':'lou martin'}).text.count('name="company_id"') == 1
    assert client.post(edit_url, data=dict(csrf_token=csrf,action='delete',version=2)).status_code == 303
    assert not transport.called


@pytest.mark.parametrize(('sender','layout'), [('aurelie','crm'),('clement','letter')])
def test_private_recipients_cv_history_and_double_submit(portfolio, sender, layout):
    from school_email import SENDERS, render_school_email
    client, csrf, transport = portfolio
    client.post('/admin/entreprises/a/interlocuteurs/nouveau', data=dict(csrf_token=csrf, name='RH', role='Recrutement', email='B@example.test'))
    fields = dict(prepare(client, csrf), sender_id=sender, layout=layout, accent_title='À votre rencontre',
                  action_label='Découvrir nos BTS', action_url='https://example.test/alternance')
    fields, preview = preview_mailing(client, fields)
    html = preview.select_one('#message-preview-frame')['srcdoc']
    assert html == render_school_email(fields['subject'], fields['body'], sender, layout,
        accent_title=fields['accent_title'], action_label=fields['action_label'], action_url=fields['action_url'],
        eyebrow='RELATIONS ENTREPRISES')[0]
    assert preview.select_one('[name=sender_id]:checked')['value'] == sender
    assert preview.select_one('[name=layout]:checked')['value'] == layout
    cv_link = preview.select_one('#apercu-email a[href*="/document/"]')
    assert cv_link.text == 'CV_Camille_TEST.pdf' and client.get(cv_link['href']).data == b'%PDF-1.4 example CV'
    assert not transport.called
    with application.db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM company_mailings').fetchone()[0] == 0
    sent = client.post('/admin/entreprises/diffusions/envoyer', data=fields)
    assert sent.status_code == 303
    payload = transport.call_args.kwargs['json']
    assert payload['htmlContent'] == html
    assert payload['sender'] == payload['replyTo'] == {'email': SENDERS[sender]['email'], 'name':SENDERS[sender]['name']+' · Intégrale Academy'}
    assert payload['to'] == [{'email':utils.MAIL_FROM}] and 'cc' not in payload
    assert sorted(x['email'] for x in payload['bcc']) == ['a@example.test','b@example.test']
    assert base64.b64decode(payload['attachment'][0]['content']) == b'%PDF-1.4 example CV'
    assert payload['attachment'][0]['name'] == 'CV_Camille_TEST.pdf'
    assert all(email not in payload['htmlContent'] for email in ('a@example.test','b@example.test'))
    assert client.post('/admin/entreprises/diffusions/envoyer', data=fields).location == sent.location
    transport.assert_called_once()
    detail = client.get(sent.location)
    assert BeautifulSoup(detail.data, 'html.parser').select_one('iframe')['srcdoc'] == html
    assert 'Accepté par Brevo' in detail.text and '2 adresses distinctes' in detail.text
    assert 'Camille TEST' in detail.text and 'RH' in detail.text
    for suffix in ('','?entreprise=a','?entreprise=b'):
        assert 'CV en alternance' in client.get('/admin/entreprises/diffusions'+suffix).text
    anonymous = application.app.test_client()
    assert anonymous.get(sent.location).status_code == 403
    assert anonymous.get('/admin/entreprises/diffusions').status_code == 403


def test_invalid_or_missing_cv_and_changed_email_do_not_send(portfolio):
    client, csrf, transport = portfolio
    fields = prepare(client, csrf)
    route = '/admin/entreprises/diffusions/envoyer'
    assert client.post(route, data={**fields,'csrf_token':''}).status_code == 400
    assert client.post(route, data={**fields,'cv':json.dumps(['candidate-a','identity.pdf'])}).status_code == 400
    (Path(application.UPLOAD_DIR) / 'candidate-a' / 'cv.pdf').unlink()
    assert client.post(route, data=fields).status_code == 400
    with application.db() as conn:
        conn.execute("UPDATE companies SET email='new@example.test' WHERE id='a'")
    assert client.post(route, data={**fields, 'cv':''}).status_code == 400
    assert not transport.called
    with application.db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM company_mailings').fetchone()[0] == 0


@pytest.mark.parametrize('timeout,label', [(False,'Échec de l’envoi'),(True,'À vérifier auprès de Brevo')])
def test_failure_history_and_replay(portfolio, timeout, label):
    client, csrf, transport = portfolio
    if timeout:
        transport.side_effect = requests.Timeout()
    else:
        transport.return_value = Mock(ok=False, status_code=400)
    fields = {**prepare(client, csrf), 'cv':''}
    fields, _ = preview_mailing(client, fields)
    sent = client.post('/admin/entreprises/diffusions/envoyer', data=fields)
    assert sent.status_code == 303 and label in client.get(sent.location).text
    assert 'attachment' not in transport.call_args.kwargs['json']
    assert client.post('/admin/entreprises/diffusions/envoyer', data=fields).location == sent.location
    transport.assert_called_once()


def test_only_the_reviewed_message_can_be_sent(portfolio):
    client, csrf, transport = portfolio
    fields = prepare(client, csrf)
    send = '/admin/entreprises/diffusions/envoyer'
    assert client.post(send, data=fields).status_code == 409
    fields, _ = preview_mailing(client, fields)
    for edit in ({'body':'Nouvelle version'}, {'sender_id':'aurelie'}, {'layout':'letter'}, {'cv':''},
                 {'subject':'Nouvel objet'}, {'recipient':fields['recipient'][:1]}, {'preview_token':'périmé'}):
        assert client.post(send, data={**fields, **edit}).status_code == 409
    assert client.post(send, data={**fields, 'sender_id':'inconnu'}).status_code == 400
    cv = Path(application.UPLOAD_DIR) / 'candidate-a' / 'cv.pdf'
    cv.write_bytes(b'%PDF-1.4 second version')
    assert client.post(send, data=fields).status_code == 409
    assert not transport.called
    with application.db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM company_mailings').fetchone()[0] == 0
    fields, _ = preview_mailing(client, fields)
    assert client.post(send, data=fields).status_code == 303
    assert base64.b64decode(transport.call_args.kwargs['json']['attachment'][0]['content']) == cv.read_bytes()


def test_past_plain_text_mailings_remain_readable(portfolio):
    client, _, _ = portfolio
    with application.db() as conn:
        conn.execute("""INSERT INTO company_mailings VALUES('ancien','2026-01-02T10:00:00+00:00',
            'Ancien objet','Ancien message','','','',1,'sent','ancien-id')""")
    response = client.get('/admin/entreprises/diffusions/ancien')
    assert response.status_code == 200 and 'Ancien message' in response.text
    assert not BeautifulSoup(response.data, 'html.parser').select('iframe')


def test_company_drafting_assistant_uses_the_selected_sender(portfolio, monkeypatch):
    import message_assistant
    client, csrf, transport = portfolio
    create = Mock(return_value={'subject':'Notre candidat','body':'Bonjour'})
    monkeypatch.setattr(message_assistant, 'generate_draft', create)
    url = '/admin/entreprises/diffusions/assistant'
    fields = {'instruction':'Présente le CV', 'sender_id':'aurelie'}
    assert client.post(url, json=fields).status_code == 400
    response = client.post(url, json=fields, headers={'X-CSRF-Token':csrf})
    assert response.json['subject'] == 'Notre candidat'
    assert create.call_args.args[2:] == (fields, {'type':'groupe','destinataires':['Entreprises partenaires']})
    assert not transport.called


def test_large_mailing_keeps_all_companies_in_bcc(portfolio):
    _, _, transport = portfolio
    recipients = [f'company{i}@example.test' for i in range(160)]
    utils.send_mail(utils.MAIL_FROM, 'Offres', '<p>Bonjour</p>', bcc=recipients, copy_admin=False, private=True)
    versions = transport.call_args.kwargs['json']['messageVersions']
    assert all(v['to'] == [{'email':utils.MAIL_FROM}] and len(v['bcc']) <= 98 for v in versions)
    assert [r['email'] for v in versions for r in v['bcc']] == recipients
