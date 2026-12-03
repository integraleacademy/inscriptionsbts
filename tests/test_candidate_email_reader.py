from datetime import date, datetime, timedelta, timezone
from unittest.mock import Mock

from bs4 import BeautifulSoup

import candidate_email_history as history
import email_archive
import parcoursup
from school_email import render_school_email
from school_messaging import schema as school_schema
from test_admissions_2027 import application, auth, client, seed


def reader(client, cid):
    listing = client.get(f'/admin/candidat/{cid}/emails')
    doc = BeautifulSoup(listing.data, 'html.parser')
    return doc.select_one('details[open] .sent-mail-expand')['href']


def test_sent_copy_keeps_layout_after_dossier_changes(client, monkeypatch):
    auth(client)
    seed(2027, 'camille', 'preinscription')
    seed(2027, 'autre')
    with application.db() as conn:
        row = application.get_candidat(conn, 'camille')
    markup = render_school_email('Mon dossier', 'Bonjour Camille', sender_id='aurelie', action_label='Mon dossier',
                                 action_url='https://school.example.test/espace/personnel')[0]
    delivered = []
    monkeypatch.setattr(application, 'send_mail', lambda to, subject, html: delivered.append(html) or 'delivery')
    application.send_dossier_mail(row, 'Mon dossier', markup, 'accuse_reception')
    with application.db() as conn:
        conn.execute("UPDATE candidats SET prenom='Nouveau' WHERE id='camille'")
        copy = conn.execute('SELECT email_html FROM logs WHERE candidat_id=?', ('camille',)).fetchone()[0]
    url = reader(client, 'camille')
    response = client.get(url)
    assert response.status_code == 200 and 'no-store' in response.headers['Cache-Control']
    assert 'sandbox' in response.headers['Content-Security-Policy']
    document = BeautifulSoup(response.data, 'html.parser')
    sent = BeautifulSoup(delivered[0], 'html.parser')
    assert [tag.get('style') for tag in document.select('td')] == [tag.get('style') for tag in sent.select('td')]
    assert document.select_one('h1').get_text(strip=True) == sent.select_one('h1').get_text(strip=True)
    assert document.title.text == 'Mon dossier'
    assert document.select_one('img[src$="/messaging/aurelie.png"]')
    assert 'Bonjour Camille' in document.get_text() and 'Nouveau' not in document.get_text()
    assert '/espace/personnel' not in copy and not document.select('a[href]')
    assert '<table' not in client.get('/admin/logs/camille').get_json()[0]['payload']
    assert client.get(url.replace('/camille/', '/autre/')).status_code == 404
    assert application.app.test_client().get(url).status_code == 403


def test_recover_original_once_and_check_recipient(client, monkeypatch):
    auth(client)
    seed(2027, 'camille')
    application.log_event('camille', 'MAIL_ENVOYE', dict(objet='Ancien message', destinataire='ancienne@example.test',
                          message='Version texte', message_id='<transaction@brevo>'))
    monkeypatch.setenv('BREVO_API_KEY', 'local-test')
    markup, _ = render_school_email('Courrier de novembre', 'Informations envoyées', layout='letter')
    listed = {'transactionalEmails': [
        dict(email='copie@example.test', messageId='<transaction@brevo>', uuid='other-copy'),
        dict(email='ancienne@example.test', messageId='<transaction@brevo>', uuid='correct-copy')]}
    actual = dict(email='ancienne@example.test', body=markup)
    get = Mock(side_effect=[Mock(status_code=200, json=lambda: listed), Mock(status_code=200, json=lambda: actual)])
    monkeypatch.setattr(email_archive.requests, 'get', get)
    url = reader(client, 'camille')
    assert not get.called
    for _ in range(2):
        response = client.get(url)
        assert response.status_code == 200 and 'Informations envoyées' in response.text
    first, second = get.call_args_list
    assert first.kwargs['params'] == {'messageId': '<transaction@brevo>'}
    assert second.args[0].endswith('/correct-copy')
    actual['email'] = 'autre@example.test'
    get.side_effect = [Mock(status_code=200, json=lambda: listed), Mock(status_code=200, json=lambda: actual)]
    assert not email_archive.brevo_original('<transaction@brevo>', 'ancienne@example.test', date(2026, 12, 3))


def test_lookup_uses_separate_filters_and_matches_historical_delivery(monkeypatch):
    address = 'archive@example.test'
    today = datetime.now(timezone.utc).date()
    monkeypatch.setenv('BREVO_API_KEY', 'local-test')
    for day in (today, today - timedelta(days=90)):
        item = dict(email=address, messageId='sent@brevo', uuid='matching')
        received = Mock(status_code=200, json=lambda: dict(email=address, body='<p>Courrier archivé</p>'))
        get = Mock(side_effect=[Mock(status_code=200, json=lambda: {'transactionalEmails': []}),
                                Mock(status_code=200, json=lambda: {'transactionalEmails': [item]}), received])
        monkeypatch.setattr(email_archive.requests, 'get', get)
        assert 'Courrier archivé' in email_archive.brevo_original('<sent@brevo>', address, day)
        primary, by_recipient, detail = get.call_args_list
        assert 'email' not in primary.kwargs['params']
        assert ('startDate' in primary.kwargs['params']) == (day != today)
        lookup = by_recipient.kwargs['params']
        assert lookup['email'] == address and 'messageId' not in lookup
        assert lookup['startDate'] <= day.isoformat() <= lookup['endDate'] <= today.isoformat()
        assert detail.args[0].endswith('/matching')


def test_archive_keeps_academy_images_when_provider_rewrites_addresses(client):
    with application.app.test_request_context():
        receipt = application.mail_html('accuse_reception', archived_receipt=True, prenom='Camille')
    original = BeautifulSoup(receipt, 'html.parser')
    expected = original.select_one('img.email-logo')
    expected['src'] = 'https://images.example.test/cached-logo'
    expected_style = expected['style']
    original.body.append(original.new_tag('img', src='https://images.example.test/pixel'))
    for remove_logo in (False, True):
        if remove_logo:
            expected.decompose()
        copy = BeautifulSoup(email_archive.preview_html(str(original)), 'html.parser')
        logos = copy.select('img')
        assert len(logos) == 1 and logos[0]['src'] == '/static/academy-official-logo.png'
        assert logos[0]['style'] == expected_style and logos[0].parent.h1.text == 'Accusé de réception de votre candidature'
        assert not copy.select('img[src*="images.example.test"]')


def test_legacy_receipt_reconstruction_requires_matching_archived_text(client, monkeypatch):
    auth(client)
    seed(2027, 'camille', 'preinscription')
    with application.db() as conn:
        row = application.get_candidat(conn, 'camille')
    with application.app.test_request_context():
        markup = application.mail_html('accuse_reception', archived_receipt=True, **application.get_mail_context(row, lien_espace='https://school.example.test/espace/ancien'))
    assert 'À très bientôt,\n\nL’équipe Intégrale Academy' in history.archived_body(markup)
    application.log_event('camille', 'MAIL_ENVOYE', dict(type='accuse_reception', objet='Votre pré-inscription',
                          destinataire=row['email'], message=history.archived_body(markup), message_id='ancienne-ref'))
    monkeypatch.setattr(history, 'brevo_original', lambda *args: '')
    url = reader(client, 'camille')
    page = BeautifulSoup(client.get(url).data, 'html.parser')
    assert 'reconstituée' in page.aside.text and page.select_one('.email-inner')
    with application.db() as conn:
        conn.execute("UPDATE candidats SET prenom='Différent' WHERE id='camille'")
    page = BeautifulSoup(client.get(url).data, 'html.parser')
    assert 'indisponible' in page.aside.text and 'Bonjour Camille' in page.get_text()
    assert 'Différent' not in page.get_text()


def test_group_and_parcoursup_keep_their_own_sent_designs(client, monkeypatch):
    auth(client)
    seed(2027, 'camille')
    markup, _ = render_school_email('Réunion de promotion', 'Vendredi à 10 h', sender_id='aurelie')
    with application.db() as conn:
        school_schema(conn)
        conn.execute("INSERT INTO school_messages(id,channel,subject,body,html,created_at,owner) VALUES('m','email','Réunion','Infos',?,1,'owner')", (markup,))
        conn.execute("""INSERT INTO school_message_recipients(message_id,recipient,name,kind,status,updated_at,candidate_id)
                     VALUES('m','avant@example.test','Camille TEST','Étudiant','sent',2,'camille')""")
    assert 'Vendredi à 10 h' in client.get(reader(client, 'camille')).text
    monkeypatch.setattr(parcoursup, 'DB_PATH', application.DB_PATH)
    parcoursup.init_parcoursup_table()
    monkeypatch.setattr(parcoursup, 'send_mail', lambda *args: 'parcoursup-delivery')
    with application.db() as conn:
        conn.execute("""INSERT INTO parcoursup_candidats(id,nom,prenom,email) VALUES('pc','TEST','Camille','camille@example.test')""")
        parcoursup._send_parcoursup_email(conn.cursor(), 'pc', 'mail', 'camille@example.test', 'Candidature Parcoursup',
                                         '<p>Votre premier courrier.</p>', '2026-12-01')
    response = client.get(reader(client, 'camille'))
    assert 'Votre premier courrier.' in response.text and 'form-mail' in response.text
    assert 'Aurélie BAYARD-CHAUSSEZ' in response.text
    with application.db() as conn:
        conn.execute("DELETE FROM parcoursup_candidats WHERE id='pc'")
        assert not conn.execute('SELECT 1 FROM parcoursup_email_copies').fetchone()
