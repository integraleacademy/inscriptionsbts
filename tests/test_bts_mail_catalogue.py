from unittest.mock import Mock

from bs4 import BeautifulSoup
import pytest

from test_admissions_2027 import application, auth, client
from test_campus_workspace import campus, message
from branded_email import email_plain_text
from mail_catalogue import catalogue
from mail_templates import mail_html
from school_email import BTS_MARKER, BTS_ADVISER


def test_current_receipt_announces_commissions_every_other_wednesday():
    assert 'un mercredi sur deux' in mail_html('accuse_reception', program_code='MCO')
    archived = mail_html('accuse_reception', program_code='MCO', archived_receipt=True)
    assert 'toutes les semaines' in archived


def test_catalogue_protected_and_every_model_has_its_real_preview(client, monkeypatch):
    path = '/admin/modeles-de-mails'
    assert client.get(path).status_code == 403
    auth(client)
    monkeypatch.setattr(application, 'send_mail', lambda *args, **kwargs: pytest.fail('A preview sent mail'))
    assert 'Modèles de mails' in client.get('/admin').text
    page = BeautifulSoup(client.get(path).data, 'html.parser')
    links = page.select('.mail-model-group a')
    with application.app.test_request_context():
        models, _ = catalogue('presentiel', 2027)
    assert len(links) == len(models) and len(links) == len(set(a['href'] for a in links))
    for model in models.values():
        reply = client.get(path, query_string={'modele': model['key']})
        assert reply.status_code == 200
        page = BeautifulSoup(reply.data, 'html.parser')
        assert page.find(id='mail-title').text == model['title']
        document = BeautifulSoup(page.iframe['srcdoc'], 'html.parser')
        assert document.body and not document.select('script, [href]')
        if model['group'] in ('Candidatures BTS', 'Parcoursup', 'Scolarité BTS'):
            assert document.select_one('.email-signature strong').text == BTS_ADVISER['name']
            assert 'Clément VAILLANT' not in document.get_text()
            assert 'L’équipe Intégrale Academy' not in document.get_text()
            assert document.select_one('img[src="/static/emails/bts-alternance.jpg"]')
    assert client.get(path + '?modele=inconnu').status_code == 404
    assert client.get(path + '?formation=inconnue').status_code == 400
    assert client.get(path + '?modalite=distanciel&formation=MCO&rentree=2026').status_code == 200


def test_bts_envelope_html_and_plain_text_share_aurelie(monkeypatch):
    import utils
    monkeypatch.setattr(utils, 'BREVO_KEY', 'local-test')
    response = Mock(ok=True, text='{}')
    response.json.return_value = {'messageId': 'example'}
    post = Mock(return_value=response)
    monkeypatch.setattr(utils.requests, 'post', post)
    for year in (2026, 2027):
        markup = mail_html('demande_aps', prenom='Camille', rentree_annee=year)
        assert markup.count(BTS_MARKER) == 1
        assert 'Clément VAILLANT' not in email_plain_text(markup)
        assert utils.send_mail('camille@example.invalid', 'Demande APS', markup) == 'example'
        data = post.call_args.kwargs['json']
        assert data['sender'] == data['replyTo']
        assert data['replyTo']['email'] == BTS_ADVISER['email']
        assert data['htmlContent'] == markup and BTS_ADVISER['name'] in data['textContent']


def test_bts_signature_enforced_for_group_and_individual(campus):
    c, headers, sent = campus
    data = message(sender_id='clement', layout='letter')
    data['groups'] = ['students', 'companies']
    preview = c.post('/admin/messagerie/apercu', json=data, headers=headers).json
    assert BTS_MARKER in preview['html'] and preview['sender']['id'] == 'aurelie'
    assert not sent
    c.post('/admin/messagerie/' + preview['id'] + '/envoyer', json={'confirm':True}, headers=headers)
    assert sent[0][1][2] == preview['html'] and sent[0][2]['reply_to'] == BTS_ADVISER['email']
    c.get('/admin/candidat/onsite')
    with c.session_transaction() as session:
        individual_headers = {'X-CSRF-Token': session['_candidate_message_csrf']}
    data.update(type='email')
    individual = c.post('/admin/candidat/onsite/message-preview', json=data, headers=individual_headers).json
    assert individual['sender']['id'] == 'aurelie' and BTS_MARKER in individual['html']


def test_old_group_preview_renews_only_pending_people(campus):
    c, headers, sent = campus
    preview = c.post('/admin/messagerie/apercu', json=message(), headers=headers).json
    mid = preview['id']
    with application.db() as conn:
        old_html = '<p>Ancienne présentation</p>'
        conn.execute('UPDATE school_messages SET html=?, started_at=1 WHERE id=?', (old_html, mid))
        conn.execute("UPDATE school_message_recipients SET status='sent' WHERE message_id=? AND candidate_id='onsite'", (mid,))
    new = c.post('/admin/messagerie/' + mid + '/envoyer', json={'confirm':True}, headers=headers).json
    assert new['requires_confirmation'] and new['id'] != mid and not sent
    assert BTS_MARKER in new['html'] and new['total'] == 1 and new['counts']['pending'] == 1
    assert c.get('/admin/messagerie/' + mid).json['html'] == old_html
    result = c.post('/admin/messagerie/' + new['id'] + '/envoyer', json={'confirm':True}, headers=headers).json
    assert result['done'] and len(sent) == 1 and sent[0][1][0] == 'remote@example.test'
