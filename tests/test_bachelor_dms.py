from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from bs4 import BeautifulSoup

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


def test_bachelor_draft_and_submission_reach_the_correct_dossier(client, monkeypatch):
    messages = []
    monkeypatch.setattr(application, 'send_mail', lambda *args, **kwargs: messages.append(args) or True)
    with patch('campaign.datetime', wraps=datetime) as clock:
        clock.now.return_value = OPENING
        form = BeautifulSoup(client.get(FORM).data, 'html.parser').select_one('#application-form')
        assert form['action'] == FORM and form['data-draft-url'] == FORM + '/brouillon'
        assert form.select_one('[name=bts][checked]')['value'] == BACHELOR_DMS
        assert not form.select('[name=cherche_idf], [name=mode][value=distanciel]')
        fields = {key: form.select_one(f'[name={key}]')['value'] for key in ('csrf', 'submission_token')}
        draft = dict(fields, bts=BACHELOR_DMS, email='camille@example.test', prenom='Camille')
        link = client.post(FORM + '/brouillon', json={'full_form': draft}).json['link']
        clock.now.return_value = OPENING - timedelta(seconds=1)
        assert client.get(link).location == COUNTDOWN
        clock.now.return_value = OPENING
        resumed = BeautifulSoup(client.get(link).data, 'html.parser')
        assert resumed.select_one('#application-form')['action'] == FORM
        assert 'Camille' in resumed.select_one('#saved-application').text
        assert resumed.select_one('[name=submission_token]')['value'] != fields['submission_token']
        assert client.post(FORM, data=dict(payload(), **fields, bts='MOS')).status_code == 400
        assert client.post(FORM, data=dict(payload(), **fields, bts=BACHELOR_DMS, mode='distanciel')).status_code == 400
        for _ in range(2):
            dossier = dict(payload(), **fields, bts=BACHELOR_DMS)
            dossier.pop('cherche_idf')
            response = client.post(FORM, data=dossier, headers={'Accept': 'application/json'})
            assert response.json == {'ok': True, 'redirect': '/espace/connexion'}
    with application.db() as conn:
        row, = conn.execute('SELECT bts, rentree_annee, numero_dossier, statut, fichiers_ci FROM candidats')
        assert (row['bts'], row['rentree_annee'], row['statut']) == (BACHELOR_DMS, 2027, 'preinscription')
        assert row['numero_dossier'].startswith('2027DMS') and row['fichiers_ci'] != '[]'
    assert len(messages) == 3  # Draft, candidate receipt and staff notification.
    assert all('Bachelor DMS' in message[2] for message in messages)
    auth(client)
    listing = BeautifulSoup(client.get('/admin?rentree=2027&bts=' + BACHELOR_DMS).data, 'html.parser')
    assert 'Bachelor DMS' in listing.select_one('[name=bts] option[selected]').text
    assert row['numero_dossier'] in listing.select_one('[data-candidate-url]').text
