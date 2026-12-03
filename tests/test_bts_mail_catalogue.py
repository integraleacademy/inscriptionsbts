from unittest.mock import Mock

from bs4 import BeautifulSoup
import pytest

from test_admissions_2027 import application, auth, client
from test_campus_workspace import campus, message
from branded_email import email_plain_text
from mail_catalogue import catalogue
from mail_templates import mail_html
from email_archive import preview_html
from candidate_messages import access_mail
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
        with application.app.test_request_context():
            original = model['render']()
        assert page.iframe['srcdoc'] == preview_html(original)
        assert document.select_one('.form-mail .academy-wordmark')
        assert document.select_one('.signature-panel')['bgcolor'] == '#ffffff'
        signature = document.select_one('.email-signature')
        assert len(document.select('.email-signature')) == 1
        assert signature.img['width'] == '56' and '54 chemin du Carreou' in signature.text
        assert document.select_one('.email-footer')['bgcolor'] == '#111c28'
        assert 'Contacter l’assistance' not in original and 'Vous avez des questions' not in original
        if model['group'] in ('Parcours sécurité', 'Titres professionnels'):
            assert signature.strong.text == BTS_ADVISER['name']
            cover = 'parcours-securite' if model['group'] == 'Parcours sécurité' else 'titres-professionnels'
            assert document.select_one('.cover-art')['src'] == '/static/emails/' + cover + '.jpg'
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

@pytest.mark.parametrize('stage', ['accuse_reception', 'candidature_validee', 'relance_candidature_validee', 'inscription_confirmee'])
@pytest.mark.parametrize('mode', ['presentiel', 'distanciel'])
def test_admissions_dossier_and_candidate_actions(stage, mode):
    portal = 'https://school.example.test/espace/prive'
    confirm = 'https://school.example.test/confirm-inscription?token=x&sig=y'
    markup = mail_html(stage, program_code='MOS', prenom='Camille', form_mode_label=mode,
                       lien_candidat=portal, lien_espace=confirm, lien_confirmation=confirm, rentree_annee=2027)
    doc = BeautifulSoup(markup, 'html.parser')
    assert doc.find('a', string='Ouvrir mon espace candidat')['href'] == portal
    assert 'mon espace étudiant' not in doc.text.casefold()
    assert '04 22 47 07 68' not in doc.text
    brochure = doc.select_one('.dossier-section')
    assert brochure.h2.em.text == 'de présentation'
    assert brochure.a.text == 'Télécharger le dossier de présentation'
    assert brochure.a['href'] == 'https://www.integraleacademy.com/dossiersbts'
    assert 'border-radius:25px' in brochure.a.parent['style']
    assert bool(doc.find('a', string='Confirmer mon inscription')) == ('validee' in stage)
    if 'validee' in stage:
        assert doc.find('a', string='Confirmer mon inscription')['href'] == confirm
    assert (' visioconférence sur Zoom' in doc.text) == (mode == 'distanciel')


def test_access_button_opens_admissions_or_enrolled_workspace(client):
    from test_admissions_2027 import seed
    from urllib.parse import urlsplit
    seed(2027, 'candidat', 'confirmee')
    with application.db() as conn:
        row = dict(conn.execute('SELECT * FROM candidats WHERE id=?', ('candidat',)).fetchone())
        conn.execute('UPDATE candidats SET slug_public=? WHERE id=?', ('lien-personnel', 'candidat'))
    student = access_mail(row)
    assert student['action_label'] == 'Me connecter' and student['action_url'].endswith('/espace/connexion')
    candidate = access_mail(dict(row, statut='preinscription', slug_public='lien-personnel'))
    assert candidate['action_label'] == 'Ouvrir mon espace candidat'
    link = urlsplit(candidate['action_url'])
    # An admission link keeps opening the candidature even after enrollment.
    page = client.get(link.path)
    assert page.status_code == 200 and 'Mon espace candidat' in page.text
    assert link.path == '/espace/lien-personnel' and not link.query
    assert BeautifulSoup(page.data, 'html.parser').select_one('.admission-student-link')['href'] == '/espace/connexion'


def test_pending_company_letter_keeps_its_sender_and_action_after_layout_change(campus):
    c, headers, sent = campus
    data = message(sender_id='clement', layout='letter')
    data['groups'] = ['companies']
    previous = c.post('/admin/messagerie/apercu', json=data, headers=headers).json
    legacy = ('<html><body><div class="email-hero"></div><h1 class="email-title">Objet</h1>'
              '<p class="email-accent">Notre rentrée.</p><div class="email-message">'
              '<a href="https://school.example.test/contact">Prendre rendez-vous →</a></div></body></html>')
    with application.db() as conn:
        conn.execute('UPDATE school_messages SET html=? WHERE id=?', (legacy, previous['id']))
    refreshed = c.post('/admin/messagerie/' + previous['id'] + '/envoyer', json={'confirm':True}, headers=headers).json
    assert refreshed['requires_confirmation'] and not sent
    doc = BeautifulSoup(refreshed['html'], 'html.parser')
    assert not doc.h1.em and doc.select_one('em.email-accent').text == 'Notre rentrée.'
    assert doc.find('a', string='Prendre rendez-vous')['href'] == 'https://school.example.test/contact'
    assert doc.select_one('.email-signature strong').text == 'Clément VAILLANT'
