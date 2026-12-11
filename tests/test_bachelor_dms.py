from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup
import pytest

from test_admissions_2027 import application, auth, client, payload
from training_programs import BACHELOR_DMS


OPENING = datetime(2026, 12, 10, 23, tzinfo=timezone.utc)
FORM = '/bachelor-dms/candidature'
COUNTDOWN = '/#inscriptions-bachelor-dms'


def test_bachelor_opens_at_paris_midnight_independently_of_other_courses(client):
    with patch('campaign.datetime', wraps=datetime) as clock:
        clock.now.return_value = OPENING - timedelta(microseconds=1)
        home = BeautifulSoup(client.get('/').data, 'html.parser')
        card = home.select_one('#bachelor-dms')
        assert card['href'] == '#inscriptions-bachelor-dms' and '11 décembre 2026 à minuit' in card.text
        period = 'Du 1er septembre 2027 au 31 août 2028, avec juillet et août en entreprise'
        assert period in card.text
        assert {item.text for item in card.select('li strong')} == {'DESP', 'SSIAP 3'}
        assert client.get(card.img['src']).mimetype == 'image/jpeg'
        assert home.select_one('a[href="/candidature"]') and home.select_one('a[href="/parcoursalternance/candidature"]')
        timer, = home.select('[role=timer]')
        assert timer['data-opens'] == '2026-12-11T00:00:00+01:00'
        assert [node['data-unit'] for node in timer.select('[data-unit]')] == ['days', 'hours', 'minutes', 'seconds']
        assert client.get('/bachelor-dms').location == client.get(FORM).location == COUNTDOWN
        choices = BeautifulSoup(client.get('/candidature').data, 'html.parser')
        assert period in choices.select_one(f'.route-option[href="{COUNTDOWN}"]').text
        calendar = client.get(home.select_one('a[href*="formation=bachelor-dms"]')['href'])
        assert calendar.mimetype == 'text/calendar' and b'DTSTART:20261210T230000Z' in calendar.data
        assert b'UID:bachelor-dms-2027-opening@' in calendar.data and FORM.encode() in calendar.data
        assert client.post(FORM).status_code == 403
        assert client.post(FORM + '/brouillon', json={}).status_code == 403
        assert client.post('/submit', data=dict(payload(), bts=BACHELOR_DMS)).status_code == 400
        assert client.post('/save_draft', json={'full_form': {'bts': BACHELOR_DMS, 'email': 'test@example.test'}}).status_code == 400
        assert client.get(FORM + '?preview=1').location.startswith('/login')
        auth(client)
        preview = BeautifulSoup(client.get(FORM + '?preview=1').data, 'html.parser')
        assert preview.select_one('#send-application[disabled]') and not preview.select_one('[name=submission_token]')
        assert period in preview.select_one('#preparation-title').parent.text
        assert f'pour la session {period.lower()}' in preview.select_one('.consent-choice').text
        clock.now.return_value = OPENING
        home = BeautifulSoup(client.get('/').data, 'html.parser')
        card = home.select_one('#bachelor-dms')
        assert card['href'] == FORM and 'Commencer ma candidature' in card.text
        assert card.select_one('#inscriptions-bachelor-dms')
        assert not home.select('[role=timer], a[href*="formation=bachelor-dms"]')
        choices = BeautifulSoup(client.get('/candidature').data, 'html.parser')
        assert period in choices.select_one(f'.route-option[href="{FORM}"]').text
        assert client.get('/bachelor-dms').location == FORM


def test_countdowns_have_separate_opening_dates(client):
    with patch('campaign.datetime', wraps=datetime) as clock:
        clock.now.return_value = datetime(2026, 11, 30, tzinfo=timezone.utc)
        home = BeautifulSoup(client.get('/').data, 'html.parser')
        timers = {node.parent['id']: datetime.fromisoformat(node['data-opens'])
                  for node in home.select('[role=timer]')}
        bts_opening = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
        assert timers == {'inscriptions-bts': bts_opening, 'ouverture-tp': bts_opening,
                          'inscriptions-bachelor-dms': OPENING}


def proof(filename):
    return BytesIO(b'%PDF-1.4\n' + b' ' * 11000), filename


def bachelor_payload(fields, level='5'):
    data = dict(payload(), **fields, bts=BACHELOR_DMS, dms_niveau=level, dms_diplome=proof('diplome.pdf'),
                diplome_obtenu='BTS MOS' if level == '5' else 'Bac professionnel Métiers de la sécurité')
    for key in ('cherche_idf', 'baccalaureat', 'bac_type'):
        data.pop(key)
    if level == '4':
        data.update(dms_experience_mois='36', dms_experience=[proof('emploi1.pdf'), proof('emploi2.pdf')])
    return data


@pytest.mark.parametrize('level', ['5', '4'])
def test_bachelor_draft_and_submission_reach_the_correct_dossier(client, monkeypatch, level):
    messages = []
    monkeypatch.setattr(application, 'send_mail', lambda *args, **kwargs: messages.append(args) or True)
    with patch('campaign.datetime', wraps=datetime) as clock:
        clock.now.return_value = OPENING
        page = BeautifulSoup(client.get(FORM).data, 'html.parser')
        assert 'Intégrale Academy se charge de la demande auprès du CNAPS' in page.select_one('#application-guide').text
        form = page.select_one('#application-form')
        first_step = form.select_one('[data-step-id="formation"]')
        assert 'Intégrale Academy dépose la demande auprès du CNAPS pour toi' in first_step.text
        assert 'justificatif de secourisme' in first_step.text
        assert 'CNAPS' not in ' '.join(step.text for step in form.select('[data-group="5"]'))
        assert form['action'] == FORM and form['data-draft-url'] == FORM + '/brouillon'
        assert form.select_one('[name=bts][checked]')['value'] == BACHELOR_DMS
        assert not form.select('[name=cherche_idf], [name=mode][value=distanciel]')
        assert not form.select('[name=baccalaureat], [name=bac_type]')
        assert form.select_one('[data-group="5"] [name=dms_diplome][required]')
        assert form.select_one('[data-group="5"][data-step-condition="dms-level4"] [name=dms_experience][multiple][required]')
        fields = {key: form.select_one(f'[name={key}]')['value'] for key in ('csrf', 'submission_token')}
        draft = dict(fields, bts=BACHELOR_DMS, email='camille@example.test', prenom='Camille',
                     dms_niveau=level, diplome_obtenu='Titre professionnel')
        if level == '4':
            draft['dms_experience_mois'] = '36'
        link = client.post(FORM + '/brouillon', json={'full_form': draft}).json['link']
        clock.now.return_value = OPENING - timedelta(seconds=1)
        assert client.get(link).location == COUNTDOWN
        clock.now.return_value = OPENING
        resumed = BeautifulSoup(client.get(link).data, 'html.parser')
        assert resumed.select_one('#application-form')['action'] == FORM
        saved = json.loads(resumed.select_one('#saved-application').text)
        assert saved['prenom'] == 'Camille' and saved['dms_niveau'] == level
        assert saved['diplome_obtenu'] == 'Titre professionnel'
        assert saved.get('dms_experience_mois') == draft.get('dms_experience_mois')
        assert resumed.select_one('[name=submission_token]')['value'] != fields['submission_token']
        assert client.post(FORM, data=dict(payload(), **fields, bts='MOS')).status_code == 400
        assert client.post(FORM, data=dict(payload(), **fields, bts=BACHELOR_DMS, mode='distanciel')).status_code == 400
        for _ in range(2):
            dossier = bachelor_payload(fields, level)
            response = client.post(FORM, data=dossier, headers={'Accept': 'application/json'})
            assert response.json == {'ok': True, 'redirect': '/espace/connexion'}
    with application.db() as conn:
        row, = conn.execute('SELECT * FROM candidats')
        assert (row['bts'], row['rentree_annee'], row['statut']) == (BACHELOR_DMS, 2027, 'preinscription')
        assert row['numero_dossier'].startswith('2027DMS') and row['fichiers_ci'] != '[]'
        assert row['dms_niveau'] == level and row['diplome_obtenu'] == dossier['diplome_obtenu']
        assert row['dms_experience_mois'] == ('36' if level == '4' else '')
        documents = json.loads(row['fichiers_dms_diplome'])
        assert len(documents) == 1
        experience = json.loads(row['fichiers_dms_experience'] or '[]')
        assert len(experience) == (2 if level == '4' else 0)
        assert all(Path(path).is_file() for path in documents + experience)
    assert len(messages) == 3  # Draft, candidate receipt and staff notification.
    assert all('Bachelor DMS' in message[2] for message in messages)
    auth(client)
    listing = BeautifulSoup(client.get('/admin?rentree=2027&bts=' + BACHELOR_DMS).data, 'html.parser')
    assert 'Bachelor DMS' in listing.select_one('[name=bts] option[selected]').text
    assert row['numero_dossier'] in listing.select_one('[data-candidate-url]').text

    sheet = BeautifulSoup(client.get('/admin/candidat/' + row['id']).data, 'html.parser')
    project = sheet.select_one('#candidate-project-form').text
    assert row['diplome_obtenu'] in project and ('36 mois' in project) == (level == '4')
    inventory = client.get('/admin/files/' + row['id']).json
    categories = [item['category'] for item in inventory]
    assert categories.count('dms_diplome') == 1
    assert categories.count('dms_experience') == len(experience)


@pytest.mark.parametrize('key, value', [
    ('dms_niveau', None), ('dms_niveau', 'aucun'), ('dms_niveau', '3'),
    ('diplome_obtenu', '   '), ('dms_experience_mois', None), ('dms_experience_mois', '35'),
    ('dms_experience_mois', '36.5'), ('dms_experience_mois', 'trois ans'),
    ('dms_diplome', None), ('dms_experience', None),
])
def test_bachelor_incomplete_or_ineligible_dossier_is_not_saved(client, monkeypatch, key, value):
    monkeypatch.setattr('formation_intake.bachelor_is_open', lambda: True)
    form = BeautifulSoup(client.get(FORM).data, 'html.parser')
    fields = {name: form.select_one(f'[name={name}]')['value'] for name in ('csrf', 'submission_token')}
    data = bachelor_payload(fields, '4')
    if value is None:
        data.pop(key)
    else:
        data[key] = value
    response = client.post(FORM, data=data)
    assert response.status_code == 400 and response.json['error']
    with application.db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM candidats').fetchone()[0] == 0
    assert not list(Path(application.UPLOAD_DIR).glob('*/*'))


def test_bachelor_checks_each_attachment_and_ignores_irrelevant_experience(client, monkeypatch):
    monkeypatch.setattr('formation_intake.bachelor_is_open', lambda: True)
    form = BeautifulSoup(client.get(FORM).data, 'html.parser')
    fields = {name: form.select_one(f'[name={name}]')['value'] for name in ('csrf', 'submission_token')}
    data = bachelor_payload(fields, '4')
    data['dms_experience'].append((BytesIO(b'invalide'), 'invalide.pdf'))
    assert client.post(FORM, data=data).status_code == 400
    data = bachelor_payload(fields)
    data.pop('dms_diplome')
    assert client.post(FORM, data=data).status_code == 400
    data = bachelor_payload(fields)
    data.update(dms_experience_mois='12', dms_experience=proof('inutile.pdf'))
    assert client.post(FORM, data=data).status_code == 303
    with application.db() as conn:
        row, = conn.execute('SELECT * FROM candidats')
        assert not row['dms_experience_mois'] and not row['fichiers_dms_experience']
    assert not list(Path(application.UPLOAD_DIR).glob('*/ExperienceSecuritePrivee*'))


def small_pdf():
    from reportlab.pdfgen.canvas import Canvas
    content = BytesIO()
    pdf = Canvas(content)
    pdf.drawString(55, 700, 'Document de test')
    pdf.save()
    assert 0 < content.tell() < 10 * 1024
    return content.getvalue()


@pytest.mark.parametrize('level', ['5', '4'])
def test_diploma_in_progress_uses_school_certificate_and_preserves_level_rules(client, monkeypatch, level):
    from pypdf import PdfReader
    monkeypatch.setattr('formation_intake.bachelor_is_open', lambda: True)
    messages = []
    monkeypatch.setattr(application, 'send_mail', lambda *args, **kwargs: messages.append(args[2]) or True)
    page = BeautifulSoup(client.get(FORM).data, 'html.parser')
    guide = page.select_one('#application-guide')
    assert guide.select_one('.dms-start [data-start-application]')
    assert {node['data-picker'] for node in guide.select('[data-picker]')} == {'ci', 'ci2', 'photo', 'cv', 'lm', 'carte_vitale'}
    form = page.select_one('#application-form')
    assert [option.parent.text for option in form.select('[name=dms_statut][required]')] == ['Déjà obtenu', 'Prévu en 2027']
    assert form.select_one('[data-step-condition=dms-pending] [name=dms_scolarite][required]')
    assert form.select_one('[data-step-condition=dms-obtained] [name=dms_diplome][required]')
    fields = {key: form.select_one(f'[name={key}]')['value'] for key in ('csrf', 'submission_token')}
    fields['dms_statut'] = 'prevu'
    draft = dict(fields, bts=BACHELOR_DMS, email='camille@example.test', dms_niveau=level, diplome_obtenu='Titre professionnel')
    link = client.post(FORM + '/brouillon', json={'full_form': draft}).json['link']
    resumed = BeautifulSoup(client.get(link).data, 'html.parser')
    assert json.loads(resumed.select_one('#saved-application').text)['dms_statut'] == 'prevu'
    assert client.post(FORM, data=bachelor_payload(fields, level)).status_code == 400  # Missing certificate.
    if level == '4':
        incomplete = bachelor_payload(fields, level)
        incomplete.update(dms_scolarite=proof('scolarite.pdf'), dms_experience_mois='35')
        assert client.post(FORM, data=incomplete).status_code == 400
        incomplete = bachelor_payload(fields, level)
        incomplete.update(dms_scolarite=proof('scolarite.pdf'))
        del incomplete['dms_experience']
        assert client.post(FORM, data=incomplete).status_code == 400

    data = bachelor_payload(fields, level)
    del data['dms_diplome']
    content = small_pdf()
    for key in ('dms_scolarite', 'cv', 'carte_vitale', 'lm'):
        data[key] = (BytesIO(content), key + '.pdf')
    assert client.post(FORM, data=data, headers={'Accept': 'application/json'}).json['ok']
    with application.db() as conn:
        row, = conn.execute('SELECT * FROM candidats')
        assert row['statut'] == 'preinscription' and row['dms_niveau'] == level
        assert row['dms_diplome_prepare'] == data['diplome_obtenu'] and not row['diplome_obtenu']
        assert not row['fichiers_dms_diplome']
        for key in ('dms_scolarite', 'cv', 'carte_vitale', 'lm'):
            path, = json.loads(row['fichiers_' + key])
            assert Path(path).read_bytes() == content
    assert len(messages) == 3 and all('Diplôme prévu en 2027' in message for message in messages[-2:])
    auth(client)
    sheet = BeautifulSoup(client.get('/admin/candidat/' + row['id']).data, 'html.parser')
    assert 'Prévu en 2027' in sheet.select_one('#candidate-project-form').text
    assert sheet.select_one('option[value=dms_scolarite]')
    categories = [item['category'] for item in client.get('/admin/files/' + row['id']).json]
    assert categories.count('dms_scolarite') == 1 and 'dms_diplome' not in categories
    assert categories.count('dms_experience') == (2 if level == '4' else 0)
    pdf = PdfReader(BytesIO(client.get('/admin/print/' + row['id']).data))
    text = ' '.join(' '.join(page.extract_text() for page in pdf.pages).split())
    assert 'Prévu en 2027' in text and 'Certificat de scolarité' in text


def test_bachelor_rejects_bad_status_wrong_evidence_and_unreadable_pdf(client, monkeypatch):
    monkeypatch.setattr('formation_intake.bachelor_is_open', lambda: True)
    form = BeautifulSoup(client.get(FORM).data, 'html.parser')
    fields = {key: form.select_one(f'[name={key}]')['value'] for key in ('csrf', 'submission_token')}
    for status in ('', 'inconnu'):
        assert client.post(FORM, data=bachelor_payload(dict(fields, dms_statut=status))).status_code == 400
    data = bachelor_payload(dict(fields, dms_statut='obtenu'))
    data['dms_scolarite'] = data.pop('dms_diplome')
    assert client.post(FORM, data=data).status_code == 400
    for attachment in [(BytesIO(b'invalide'), 'faux.pdf'), [proof('a.pdf'), proof('b.pdf')]]:
        data = bachelor_payload(dict(fields, dms_statut='prevu'))
        data['dms_scolarite'] = attachment
        assert client.post(FORM, data=data).status_code == 400
    data = bachelor_payload(dict(fields, dms_statut='obtenu'))
    data['cv'] = BytesIO(b'%PDF-1.4\n'), 'fichier.pdf'
    response = client.post(FORM, data=data)
    assert response.status_code == 400 and 'CV' in response.json['error']
    with application.db() as conn:
        assert not conn.execute('SELECT 1 FROM candidats').fetchone()
