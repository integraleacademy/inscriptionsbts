"""The filtered directory and its KPIs use verified OPCO contracts and portraits."""
import hashlib
from html import unescape
import io
import json
from pathlib import Path
import re
import time
from urllib.parse import parse_qs, urlencode, urlsplit

from bs4 import BeautifulSoup
from flask import url_for
from PIL import Image
import pytest

from test_admissions_2027 import application, auth, client, seed
from test_campus_workspace import campus
from opco_fixtures import complete, contract


def kpis(html):
    return {key: int(value) for key, value in re.findall(r'data-kpi="([^"]+)">(\d+)', html)}


@pytest.fixture
def directory(campus, monkeypatch):
    client, _, _ = campus
    monkeypatch.setenv('WEDOF_API_KEY', 'synthetic-key-never-sent')
    monkeypatch.setattr('wedof_contracts.requests.get', lambda *a, **kw: pytest.fail('A directory GET must not call WEDOF'))
    seed(2027, 'unknown')
    seed(2026, 'pending-contract')
    with application.db() as conn:
        conn.execute("UPDATE candidats SET bts='MOS' WHERE id IN ('unknown','pending-contract')")
        conn.execute("UPDATE candidats SET label_carte_etudiante=1 WHERE id='remote'")
        for contract_id, state in [('new', 'pendingAcceptation'), ('old', 'broken')]:
            contract(conn,'pending-contract',contract_id,state=state)
        complete(conn)
    return client


@pytest.mark.parametrize('query,expected', [
    ('', (4, 2, 1, 1, 2, 1)),
    ('mode=distanciel', (1, 1, 0, 0, 0, 1)),
    ('bts=MOS', (2, 1, 0, 1, 2, 0)),
    ('promotion=none', (2, 1, 0, 1, 2, 0)),
    ('promotion=p1', (2, 1, 1, 0, 0, 1)),
    ('contract=yes', (2, 2, 0, 0, 1, 1)),
    ('contract=no', (1, 0, 1, 0, 0, 0)),
    ('contract=linked', (1, 0, 0, 1, 1, 0)),
    ('rentree=2027', (1, 0, 0, 1, 1, 0)),
    ('q=pending-contract', (1, 1, 0, 0, 1, 0)),
    ('carte_etudiante_manquante=1', (3, 1, 1, 1, 2, 0)),
    ('bts=MOS&rentree=2026&contract=yes&mode=presentiel&promotion=none', (1, 1, 0, 0, 1, 0)),
    ('bts=MOS&mode=distanciel', (0, 0, 0, 0, 0, 0)),
])
def test_every_kpi_matches_all_filters_and_async_refresh(directory, query, expected):
    page = directory.get('/admin/inscriptions?' + query)
    assert page.status_code == 200
    names = ('total', 'with_contract', 'without_contract', 'unverified', 'unassigned', 'remote')
    assert kpis(page.text) == dict(zip(names, expected))
    assert expected[0] == sum(expected[1:4])
    data = directory.get('/admin/inscriptions/donnees?' + query)
    assert data.status_code == 200 and data.headers['Cache-Control'] == 'private, no-store'
    assert kpis(data.json['stats_html']) == kpis(page.text)
    assert len(re.findall('data-enrollment-id=', data.json['rows_html'])) == expected[0]
    assert 'synthetic-key' not in data.text and 'date_naissance' not in data.text


def test_discovery_scope_uses_other_filters_before_contract_filter(directory):
    data = directory.get('/admin/inscriptions/donnees?rentree=2027&contract=yes').json
    assert data['discovery'] == ['unknown']
    assert kpis(data['stats_html'])['total'] == 0
    assert directory.get('/admin/inscriptions/donnees?rentree=2026').json['discovery'] == []


def test_copy_uses_current_promotion_and_valid_student_addresses(directory):
    with application.db() as conn:
        conn.execute("UPDATE candidats SET email=? WHERE id='onsite'", ("  O'Neil+promo@example.test  ",))
        conn.execute("UPDATE candidats SET email='ancienne adresse' WHERE id='remote'")
    page = directory.get('/admin/inscriptions?promotion=p1').text
    assert 'data-copy-emails disabled' in page
    refreshed = directory.get('/admin/inscriptions/donnees?promotion=p1').json['rows_html']
    for html in (page, refreshed):
        addresses = dict(re.findall(r'data-select-student value="([^"]+)" data-email="([^"]*)"', html))
        assert {cid: unescape(email) for cid, email in addresses.items()} == {
            'onsite': "O'Neil+promo@example.test", 'remote': '',
        }


def test_formation_limits_promotion_choices_and_clears_incompatible_filter(directory):
    def options(query):
        html = directory.get('/admin/inscriptions' + query).text
        select = re.search(r'<select name="promotion">(.*?)</select>', html, re.S)[1]
        return set(re.findall(r'<option value="([^"]*)"', select))

    assert options('') >= {'', 'none', 'p1', 'p2'}
    assert 'p2' in options('?bts=MOS') and 'p1' not in options('?bts=MOS')
    assert 'p1' in options('?bts=MCO') and 'p2' not in options('?bts=MCO')
    assert options('?bts=MOS&promotion=none') >= {'', 'none', 'p2'}
    query = '?bts=MOS&rentree=2026&promotion=p1'
    response = directory.get('/admin/inscriptions' + query)
    assert response.status_code == 302
    assert parse_qs(urlsplit(response.location).query) == {'bts': ['MOS'], 'rentree': ['2026']}
    assert kpis(directory.get(response.location).text)['total'] == 1
    refresh = directory.get('/admin/inscriptions/donnees' + query)
    assert kpis(refresh.json['stats_html'])['total'] == 1


def test_a_link_appears_immediately_and_multiple_contracts_count_one_student(directory):
    assert kpis(directory.get('/admin/inscriptions').text)['with_contract'] == 2
    with application.db() as conn:
        contract(conn,'unknown','found')
        complete(conn)
    data = directory.get('/admin/inscriptions/donnees?contract=yes').json
    assert kpis(data['stats_html'])['with_contract'] == 3
    assert 'data-enrollment-id="unknown"' in data['rows_html']
    assert 'En instruction' in data['rows_html'] and 'Rompu' in data['rows_html']
    assert not data['discovery']


def test_current_employer_is_separate_from_contract_status_and_refreshes(directory):
    with application.db() as conn:
        conn.execute("UPDATE companies SET active=0, name=? WHERE id='co'", ('Ateliers <Nord> & Cie',))
        conn.execute("INSERT INTO company_students VALUES('onsite','co','2020-01-01',NULL,'','now')")
        conn.execute("INSERT INTO company_students VALUES('remote','co','2020-01-01','2021-01-01','','now')")
        contract(conn, 'remote', 'duplicate', employer_name='ENTREPRISE EXEMPLE')
        contract(conn, 'remote', 'ended', state='broken', employer_name='Ancien employeur')
        contract(conn, 'unknown', 'future', contract_start='2098-09-01', contract_end='2099-08-31')
    page = BeautifulSoup(directory.get('/admin/inscriptions').text, 'html.parser')
    assert len(page.select('.campus-table thead th')) == 8
    assert page.select_one('th.enrollment-login-col').text == 'Espace étudiant'
    for doc in (page, BeautifulSoup(directory.get('/admin/inscriptions/donnees').json['rows_html'], 'html.parser')):
        cells = {r['data-enrollment-id']: r.select_one('.enrollment-apprenticeship')
                 for r in doc.select('tr[data-enrollment-id]')}
        assert 'Ateliers <Nord> & Cie' in cells['onsite'].select_one('.is-positive').text
        assert not cells['onsite'].find('nord')
        assert cells['remote'].select_one('.is-positive').text.casefold().count('entreprise exemple') == 1
        assert 'Ancien employeur' not in cells['remote'].text
        assert 'Rompu' in cells['pending-contract'].text
        assert cells['pending-contract'].select_one('.is-unknown')
        assert 'À venir · Entreprise Exemple' in cells['unknown'].select_one('.is-upcoming').text
        assert not cells['unknown'].select_one('.is-positive')
    with application.db() as conn:
        conn.execute("UPDATE company_students SET end_date=NULL WHERE candidate_id='remote'")
    refreshed = directory.get('/admin/inscriptions/donnees?q=remote').json['rows_html']
    assert 'Ateliers &lt;Nord&gt; &amp; Cie' in refreshed and 'Entreprise Exemple' not in refreshed
    assert 'colspan="8"' in directory.get('/admin/inscriptions?q=absent-test').text


def test_directory_tracks_only_successful_student_logins(directory, monkeypatch):
    monkeypatch.setattr(application.app, 'secret_key', 'directory-login-tests-only')
    auth(directory)
    student = application.app.test_client()

    def login(password):
        form = BeautifulSoup(student.get('/espace/connexion').text, 'html.parser')
        return student.post('/espace/connexion', data=dict(nom='onsite@example.test', password=password,
            csrf_token=form.select_one('[name=csrf_token]')['value']))

    def cell(cid, refresh=False):
        html = (directory.get('/admin/inscriptions/donnees').json['rows_html'] if refresh
                else directory.get('/admin/inscriptions').text)
        return BeautifulSoup(html, 'html.parser').select_one(f'[data-enrollment-id="{cid}"] .enrollment-login-col')

    assert cell('onsite').select_one('.is-negative')
    assert login('incorrect').status_code == 200
    assert cell('onsite', True).select_one('.is-negative')
    with application.db() as conn:
        conn.execute('DELETE FROM student_login_activity')
        conn.execute('UPDATE student_accounts SET must_change=0')
    assert 'Depuis le début du suivi' in cell('onsite').text
    assert login('01012000').status_code == 302
    with application.db() as conn:
        stamp = conn.execute('SELECT last_login_at FROM student_login_activity').fetchone()[0]
    for refresh in (True, False):
        status = cell('onsite', refresh)
        assert status.select_one('.is-positive').text == 'Déjà connecté'
        assert application.paris_stamp(stamp) in status.text
        assert cell('remote', refresh).select_one('.is-negative')


def test_uploaded_photo_uses_existing_private_cropped_portrait(directory):
    folder = Path(application.UPLOAD_DIR) / 'onsite'
    folder.mkdir(parents=True)
    Image.new('RGB', (80, 100), '#416f89').save(folder / 'portrait.png')
    with application.db() as conn:
        conn.execute("UPDATE candidats SET fichiers_photo=? WHERE id='onsite'", (json.dumps(['portrait.png']),))
    page = directory.get('/admin/inscriptions?q=onsite').text
    assert 'src="/admin/candidat/onsite/photo"' in page and 'data-student-photo' in page
    response = directory.get('/admin/candidat/onsite/photo')
    assert response.status_code == 200 and response.mimetype == 'image/jpeg'
    assert response.headers['Cache-Control'] == 'private, no-store'
    assert Image.open(io.BytesIO(response.data)).size == (80, 100)
    assert 'data-student-photo' not in directory.get('/admin/inscriptions?q=remote').text


@pytest.mark.parametrize('stored', ['invalid-json', '{}', '[null, 1]', 'null'])
def test_invalid_photo_metadata_keeps_initials(directory, stored):
    with application.db() as conn:
        conn.execute("UPDATE candidats SET fichiers_photo=? WHERE id='onsite'", (stored,))
    page = directory.get('/admin/inscriptions?q=onsite')
    assert page.status_code == 200 and 'data-student-photo' not in page.text


def test_directory_data_and_portraits_remain_admin_only(directory):
    anonymous = application.app.test_client()
    for route in ['/admin/inscriptions', '/admin/inscriptions/donnees']:
        assert anonymous.get(route).status_code == 302
    assert anonymous.get('/admin/candidat/onsite/photo').status_code == 403


@pytest.mark.parametrize('cid', ['onsite', 'remote'])
def test_return_from_enrolled_student_sheet_opens_directory(directory, cid):
    sheet = directory.get('/admin/candidat/' + cid)
    assert sheet.status_code == 200
    back_url = re.search(r'class="sheet-back" href="([^"]+)"', sheet.text).group(1)
    assert back_url == '/admin/inscriptions'
    page = directory.get(back_url)
    assert page.status_code == 200 and page.mimetype == 'text/html'
    assert 'data-enrollments' in page.text and 'js/campus.js' in page.text
    with application.app.test_request_context():
        assert url_for('admin_enrollments') == '/admin/inscriptions'
        assert url_for('admin_enrollments_data') == '/admin/inscriptions/donnees'


@pytest.mark.parametrize('headers', [
    {'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'},
    {'Sec-Fetch-Mode': 'navigate', 'Accept': '*/*'},
])
@pytest.mark.parametrize('query', ['', '?mode=distanciel&rentree=2026&q=Camille+TEST&contract=yes'])
def test_browser_navigation_to_data_returns_directory_with_filters(directory, headers, query):
    response = directory.get('/admin/inscriptions/donnees' + query, headers=headers)
    assert response.status_code == 302
    assert response.headers['Cache-Control'] == 'private, no-store'
    destination = urlsplit(response.headers['Location'])
    assert destination.path == '/admin/inscriptions'
    assert parse_qs(destination.query) == parse_qs(query.lstrip('?'))
    page = directory.get(response.headers['Location'], headers=headers)
    assert page.status_code == 200 and page.mimetype == 'text/html'
    assert 'data-enrollments' in page.text


@pytest.mark.parametrize('accept', ['*/*', 'application/json'])
def test_background_data_refresh_still_returns_json(directory, accept):
    response = directory.get('/admin/inscriptions/donnees?mode=distanciel',
                             headers={'Accept': accept, 'Sec-Fetch-Mode': 'cors'})
    assert response.status_code == 200 and response.mimetype == 'application/json'
    assert response.json['ok']
    assert kpis(response.json['stats_html'])['total'] == 1
    assert 'data-enrollment-id="remote"' in response.json['rows_html']


def test_anonymous_browser_cannot_open_data_or_directory(directory):
    anonymous = application.app.test_client()
    for route in ['/admin/inscriptions', '/admin/inscriptions/donnees']:
        response = anonymous.get(route, headers={'Accept': 'text/html', 'Sec-Fetch-Mode': 'navigate'})
        assert response.status_code == 302 and response.headers['Location'] == '/login'


@pytest.mark.parametrize('source', ['/admin/inscriptions', '/admin/inscriptions/donnees'])
def test_filtered_directory_survives_photo_change_and_sheet_reload(directory, source):
    with application.db() as conn:
        conn.execute("UPDATE candidats SET nom=? WHERE id='onsite'", ('Élise & Dupont',))
    filters = dict(q='Élise & Dupont', bts='MCO', mode='presentiel', promotion='p1',
                   contract='linked', rentree='2026', carte_etudiante_manquante='1')
    response = directory.get(source + '?' + urlencode(filters))
    html = response.json['rows_html'] if response.is_json else response.text
    links = [unescape(link) for link in re.findall(r'href="([^"]+)"', html)
             if urlsplit(unescape(link)).path == '/admin/candidat/onsite']
    assert [urlsplit(link).fragment for link in links] == ['', 'contrat-apprentissage', 'cyclades', '']
    for link in links:
        sheet = directory.get(link)
        back = unescape(re.search(r'class="sheet-back" href="([^"]+)"', sheet.text).group(1))
        assert urlsplit(back).path == '/admin/inscriptions'
        assert parse_qs(urlsplit(back).query) == {name: [value] for name, value in filters.items()}
    with directory.session_transaction() as state:
        headers = {'X-CSRF-Token': state['_candidate_message_csrf']}
    portrait = io.BytesIO()
    Image.new('RGB', (80, 100), '#416f89').save(portrait, 'PNG')
    portrait.seek(0)
    upload = directory.post('/admin/candidat/onsite/photo',
                            data={'photo': (portrait, 'portrait.png')}, headers=headers)
    assert upload.status_code == 200 and upload.json['ok']
    reloaded = directory.get(links[0])
    back = unescape(re.search(r'class="sheet-back" href="([^"]+)"', reloaded.text).group(1))
    sidebar = unescape(re.search(r'href="([^"]+)" title="Inscriptions"', reloaded.text).group(1))
    assert sidebar == back
    assert parse_qs(urlsplit(back).query) == {name: [value] for name, value in filters.items()}
    returned = directory.get(back)
    assert re.findall(r'data-enrollment-id="([^"]+)"', returned.text) == ['onsite']
    assert 'data-student-photo' in returned.text
    reset = unescape(re.search(r'href="([^"]+)">Réinitialiser</a>', returned.text).group(1))
    assert reset == '/admin/inscriptions'
    assert kpis(directory.get(reset).text)['total'] == 4


def test_two_filtered_tabs_keep_independent_return_links(directory):
    destinations = ['/admin/inscriptions?bts=MCO', '/admin/inscriptions?bts=MOS&promotion=none']
    sheets = []
    for destination in destinations:
        page = directory.get(destination)
        sheets.append(unescape(re.search(r'class="campus-person" href="([^"]+)"', page.text).group(1)))
    for sheet_url, destination in zip(sheets, destinations):
        # Reload the first sheet after another filtered list has been opened.
        page = directory.get(sheet_url)
        back = unescape(re.search(r'class="sheet-back" href="([^"]+)"', page.text).group(1))
        assert back == destination


@pytest.mark.parametrize('return_to', [
    'https://outside.example/admin/inscriptions?bts=MOS',
    '//outside.example/admin/inscriptions?bts=MOS',
    'javascript:alert(1)', '/admin/inscriptions/donnees?bts=MOS', '/admin/delete/onsite',
    'http://[invalid',
])
def test_sheet_rejects_unsafe_return_destinations(directory, return_to):
    page = directory.get('/admin/candidat/onsite?' + urlencode({'return_to': return_to}))
    assert page.status_code == 200
    assert 'class="sheet-back" href="/admin/inscriptions"' in page.text
