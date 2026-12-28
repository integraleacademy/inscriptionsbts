"""The admin button opens the student's real pages, without borrowing a login."""
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
import pytest
from werkzeug.security import generate_password_hash

from candidate_access import _schema as ensure_account_schema
from student_workspace import ensure_workspace_schema
from test_admissions_2027 import application, auth, client, seed


def page(response):
    assert response.status_code == 200, response.status
    return BeautifulSoup(response.data, 'html.parser')


def open_from_sheet(client, cid):
    sheet = page(client.get(f'/admin/candidat/{cid}?return_to=/admin/inscriptions'))
    button = next(a for a in sheet.select('a[href]') if a.get_text(strip=True) == 'Espace étudiant')
    return client.get(button['href'], follow_redirects=True)


@pytest.fixture
def school(client, monkeypatch):
    monkeypatch.setattr(application.app, 'secret_key', 'student-preview-tests-only')
    from datetime import date
    monkeypatch.setattr('student_workspace.today',lambda:date(2027,1,6))
    seed(2026, 'alice')
    seed(2026, 'bob')
    with application.db() as conn:
        conn.execute("UPDATE candidats SET prenom='Alice',nom='Durand',date_naissance='2005-01-02' WHERE id='alice'")
        conn.execute("UPDATE candidats SET prenom='Bob',nom='Martin',date_naissance='2005-03-04' WHERE id='bob'")
        ensure_workspace_schema(conn)
        for cid in ('alice', 'bob'):
            conn.execute('INSERT INTO companies(id,name,contact,email,created_at,updated_at) VALUES(?,?,?,?,?,?)',
                         (cid, 'Entreprise ' + cid, 'Tuteur', cid + '@entreprise.test', 'now', 'now'))
            conn.execute('INSERT INTO company_students VALUES(?,?,?,?,?,?)', (cid, cid, '2026-10-01', None, 'Tuteur', 'now'))
            conn.execute("INSERT INTO student_attendance VALUES(?,?, '2027-01-05',540,600,'absence','pending',1,0,'now','now')",
                         (f'absence-{cid}', cid))
    return client


def test_first_login_not_needed_and_two_open_tabs_stay_on_their_dossiers(school):
    auth(school)
    with application.db() as conn:
        conn.execute("UPDATE candidats SET slug_public=NULL WHERE id='alice'")
    a = open_from_sheet(school, 'alice')
    home = page(a)
    assert 'Bonjour Alice' in home.h1.get_text() and 'Ton planning' in home.get_text()
    contact = home.select_one('details.bts-contact[open]')
    assert 'Responsable des BTS' in contact.summary.get_text() and contact.summary.img
    assert {a['href'] for a in contact.select('address a')} == {
        'tel:+33487830615', 'tel:+33769390457', 'mailto:aurelie@integraleacademy.com', 'https://wa.me/33744304527',
    }
    assert home.select_one('.academy-header-actions').get_text(strip=True) == 'Consultation · Alice DURAND'
    assert home.select_one('.student-portal-nav a[aria-current="page"]')['href'] == a.request.path
    assert home.select_one('.student-portal-nav a[href="/admin/candidat/alice"]')
    tabs = [anchor['href'] for anchor in home.select('.student-portal-nav a') if '/admin/' not in anchor['href']]
    assert len(tabs) == 9
    assert tabs[4].endswith('/espace/resultats')
    assert 'Bonjour Bob' in page(open_from_sheet(school, 'bob')).h1.get_text()
    for url in tabs:
        response = school.get(url)
        section = page(response)
        contacts = section.select('details.bts-contact')
        assert len(contacts) == 1
        assert section.select_one('main > details.bts-contact:last-child') is contacts[0]
        assert contacts[0].parent.find_next_sibling().name == 'footer'
        active = section.select_one('.student-portal-nav a[aria-current="page"]')
        assert active and active['href'] == url, url
        assert 'Bob MARTIN' not in section.get_text()
        assert response.headers['Cache-Control'] == 'private, no-store'
        for element in section.select('a[href], form[action], [data-planning-sync-url]'):
            href = element.get('href') or element.get('action') or element.get('data-planning-sync-url')
            assert not urlsplit(href).path.startswith(('/espace/', '/planning/sync')), (url, href)
    docs = page(school.get(tabs[1]))
    assert 'Alice DURAND' in docs.get_text()
    certificate = school.get(docs.select_one('a[href*="certificat-scolarite.pdf"]')['href'])
    assert certificate.status_code == 200 and certificate.mimetype == 'application/pdf'
    company = page(school.get(tabs[7])).get_text()
    assert 'Entreprise alice' in company and 'Entreprise bob' not in company
    absences = page(school.get(tabs[6]))
    detail_url = absences.select_one('a[href$="absence-alice"]')['href']
    assert not absences.select_one('a[href$="absence-bob"]')
    assert page(school.get(detail_url)).select_one('form fieldset[disabled]')
    assert school.get(detail_url.replace('absence-alice', 'absence-bob')).status_code == 404
    assert school.post(detail_url).status_code == 405
    assert school.post(tabs[8]).status_code == 405
    assert school.get(tabs[2] + '/mois?month=1&year=2027').location == tabs[2] + '?date=2027-01-01'
    sync = home.body['data-planning-sync-url']
    assert school.get(sync).get_json()['revision']
    assert school.get(sync.replace('student','admin').replace('today','admin')).status_code == 403
    with school.session_transaction() as state:
        assert state['admin_ok'] and '_student_auth' not in state
    with application.db() as conn:
        assert conn.execute("SELECT slug_public FROM candidats WHERE id='alice'").fetchone()[0] is None
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='student_accounts'").fetchone()
    school.get('/logout')
    for url in [a.request.path, *tabs, sync]:
        assert school.get(url).status_code == 403


def test_preview_matches_a_login_and_preserves_existing_student_session(school):
    password = 'Mon mot de passe personnel'
    with application.db() as conn:
        ensure_account_schema(conn)
        conn.execute("INSERT INTO student_accounts VALUES('account',?,0,1,0,0)", (generate_password_hash(password),))
        conn.execute("INSERT INTO student_account_members VALUES('alice','account')")
    student = application.app.test_client()
    login = page(student.get('/espace/connexion'))
    assert student.post('/espace/connexion', data=dict(nom='Durand', password=password,
                        csrf_token=login.select_one('[name=csrf_token]')['value'])).location == '/espace/mon-dossier'
    actual = page(student.get('/espace/mon-dossier', follow_redirects=True))
    assert student.get('/admin/candidat/alice/espace').status_code == 403
    with student.session_transaction() as state:
        original_identity = state['_student_auth'].copy()
    auth(student)
    preview = page(open_from_sheet(student, 'alice'))
    # Staff see the same academic dashboard, excluding the private notebook.
    assert not preview.select_one('#pense-betes, [data-memo-link], [data-memo-api]')
    assert actual.select_one('#pense-betes') and actual.select_one('[data-memo-link]')
    actual.select_one('#pense-betes').decompose()
    assert preview.select_one('.candidate-portal').get_text(strip=True) == actual.select_one('.candidate-portal').get_text(strip=True)
    assert 'Bonjour Bob' in page(open_from_sheet(student, 'bob')).h1.get_text()
    assert 'Bonjour Alice' in page(student.get('/espace/mon-dossier', follow_redirects=True)).h1.get_text()
    with student.session_transaction() as state:
        assert state['_student_auth'] == original_identity
    with application.db() as conn:
        conn.execute("UPDATE student_accounts SET must_change=1 WHERE id='account'")
    assert student.get('/espace/mon-dossier').location == '/espace/mot-de-passe'
    assert 'Bonjour Alice' in page(open_from_sheet(student, 'alice')).h1.get_text()
    with application.db() as conn:
        account = conn.execute("SELECT must_change,version FROM student_accounts WHERE id='account'").fetchone()
        assert tuple(account) == (1, 1)
    assert not page(application.app.test_client().get('/espace/bob')).select_one('.student-portal-nav')
    assert student.get('/admin/candidat/unknown/espace', follow_redirects=True).status_code == 404


def test_admin_sheet_shows_existing_password_and_only_tracks_real_logins(school):
    auth(school)

    def access_values(cid):
        sheet = page(school.get(f'/admin/candidat/{cid}'))
        card = sheet.select_one('#panel-informations section[aria-labelledby="student-access-title"]')
        return [value.get_text(strip=True) for value in card.select('dd')]

    assert access_values('alice') == ['Aucune connexion enregistrée', 'Non']
    with application.db() as conn:
        ensure_account_schema(conn)
        conn.execute('DROP TABLE student_login_activity')
        conn.execute('INSERT INTO student_accounts VALUES(?,?,0,2,0,1704067200)',
                     ('existing', generate_password_hash('Mot de passe personnel')))
        conn.execute("INSERT INTO student_account_members VALUES('alice','existing')")
    application.init_db()
    historical = ['Aucune connexion enregistrée depuis le début du suivi', 'Oui, le 01/01/2024 à 01h00']
    assert access_values('alice') == historical
    assert open_from_sheet(school, 'alice').status_code == 200
    assert access_values('alice') == historical

    student = application.app.test_client()
    login = page(student.get('/espace/connexion'))
    assert student.post('/espace/connexion', data=dict(nom='Durand', password='Mot de passe personnel',
                        csrf_token=login.select_one('[name=csrf_token]')['value'])).location == '/espace/mon-dossier'
    with application.db() as conn:
        stamp = conn.execute('SELECT last_login_at FROM student_login_activity WHERE account_id=?', ('existing',)).fetchone()[0]
    assert access_values('alice') == [application.paris_stamp(stamp), historical[1]]
    assert access_values('bob') == ['Aucune connexion enregistrée', 'Non']


@pytest.mark.parametrize('status', ['preinscription', 'validee', 'docs_non_conformes'])
def test_candidate_button_shows_the_admissions_view_even_with_a_student_login(school, status):
    auth(school)
    with application.db() as conn:
        conn.execute("UPDATE candidats SET statut=? WHERE id='alice'", (status,))
    sheet = page(school.get('/admin/candidat/alice'))
    button = sheet.select_one('a[data-candidate-portal]:not([hidden])')
    assert button.get_text(strip=True) == 'Espace candidat'
    url = button['href']
    public = page(school.get('/espace/alice')).select_one('.candidate-portal')
    with application.db() as conn:
        ensure_account_schema(conn)
        conn.execute("INSERT INTO student_accounts VALUES('account','hash',0,1,0,0)")
        conn.execute("INSERT INTO student_account_members VALUES('alice','account')")
    with school.session_transaction() as state:
        identity = dict(account_id='account', candidate_id='alice', version=1, expires_at=4102444800)
        state['_student_auth'] = identity
    signed_in = page(school.get('/espace/mon-dossier', follow_redirects=True))
    assert signed_in.select_one('.candidate-portal').get_text(strip=True) == public.get_text(strip=True)
    with application.db() as conn:
        conn.execute("UPDATE candidats SET slug_public=NULL WHERE id='alice'")
    actual = page(school.get(url))
    assert actual.select_one('.candidate-portal').get_text(strip=True) == public.get_text(strip=True)
    assert 'Ton espace candidat' in actual.get_text() and not actual.select_one('.student-portal-nav')
    for view in (public, signed_in, actual):
        assert not view.select_one('.portal-today, .portal-account, .portal-return, .student-portal-nav, [data-planning-sync-url]')
        assert not view.select_one('.admission-student-link')
        banner = view.select_one('.candidate-adviser')
        assert banner.find_next_sibling() is None
        assert banner.h2.get_text(strip=True) == 'Aurélie BAYARD-CHAUSSEZ'
        assert 'Responsable des BTS' in banner.get_text()
        assert {link['href'] for link in banner.select('a[href]')} == {
            'tel:+33487830615', 'tel:+33769390457', 'mailto:aurelie@integraleacademy.com',
            'https://wa.me/33744304527',
        }
    assert actual.select_one('a[href="/admin/candidat/alice"]')
    student_preview = page(open_from_sheet(school, 'alice'))
    assert student_preview.select_one('.portal-today') and not student_preview.select_one('.candidate-adviser')
    assert page(school.get('/admin/candidat/bob')).select_one('a[data-candidate-portal]:not([hidden])')
    with school.session_transaction() as state:
        assert state['admin_ok'] and state['_student_auth'] == identity
    with application.db() as conn:
        assert conn.execute("SELECT slug_public FROM candidats WHERE id='alice'").fetchone()[0] is None
    assert school.post(url).status_code == 405
    assert school.get(url.replace('/alice', '/unknown')).status_code == 404
    assert application.app.test_client().get(url).status_code == 403

    # Confirmation switches the same account and public link to the student experience.
    with application.db() as conn:
        conn.execute("UPDATE candidats SET statut='confirmee',slug_public='alice' WHERE id='alice'")
    candidate = page(school.get('/espace/alice'))
    student = page(school.get(candidate.select_one('.admission-student-link')['href'], follow_redirects=True))
    assert student.select_one('.student-portal-nav') and student.select_one('.portal-today')
    assert not student.select_one('.candidate-adviser')
    visitor = page(application.app.test_client().get('/espace/alice'))
    assert visitor.select_one('.admission-student-link')['href'] == '/espace/connexion'
    preview = page(school.get(url))
    preview_link = preview.select_one('.admission-student-link')['href']
    assert page(school.get(preview_link, follow_redirects=True)).select_one('.student-workspace')


def test_student_account_uses_only_the_selected_dossier(school):
    import time
    url = '/espace/mon-compte'
    with application.db() as conn:
        ensure_account_schema(conn)
        conn.execute("INSERT INTO student_accounts VALUES('alice','test',0,1,0,0)")
        conn.execute("INSERT INTO student_account_members VALUES('alice','alice')")
        conn.execute("""UPDATE candidats SET adresse='12 rue du Test',cp='06000',ville='Nice',
                     tel='0612345678',num_secu='private-identifier' WHERE id='alice'""")
        conn.execute("UPDATE candidats SET adresse='Autre adresse' WHERE id='bob'")
    student = application.app.test_client()
    assert student.get(url).location == '/espace/connexion'
    with student.session_transaction() as state:
        state['_student_auth'] = dict(account_id='alice',candidate_id='alice',version=1,expires_at=time.time()+3600)
    response = student.get(url+'?cid=bob')
    assert response.headers['Cache-Control']=='private, no-store'
    profile = page(response)
    assert profile.select_one('a[href="/espace/mot-de-passe"]')
    assert profile.select_one('a.ia-profile')['href']==url
    for value in ('12 rue du Test','06000 Nice','0612345678','alice@example.test','Alice DURAND','02/01/2005','BTS MCO'):
        assert value in profile.get_text()
    assert 'Autre adresse' not in response.text and 'private-identifier' not in response.text
    auth(school)
    preview = page(school.get('/consultation-etudiant/bob'+url))
    assert 'Autre adresse' in preview.get_text() and '12 rue du Test' not in preview.get_text()
    assert not preview.select_one('a[href*="mot-de-passe"]')
    with application.db() as conn:
        conn.execute("UPDATE student_accounts SET must_change=1 WHERE id='alice'")
    assert student.get(url).location == '/espace/mot-de-passe'
