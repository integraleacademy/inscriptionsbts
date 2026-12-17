"""Exercise the same portal routes as users, with two disjoint databases."""
from contextlib import closing
from io import BytesIO
from pathlib import Path
import sqlite3

from bs4 import BeautifulSoup
from pypdf import PdfReader
import pytest

from test_admissions_2027 import application, auth, client, seed
from trainer_companies import add_employers

ROOT = '/admin/tests'
CALL = ROOT+'/formateur/cours/cours-21'
GRADE = ROOT+'/formateur/devoirs-notes/devoir-5'


@pytest.fixture
def campus(client, monkeypatch):
    monkeypatch.setattr(application.app, 'secret_key', 'fixture-for-campus-only')
    auth(client)
    seed(2026, 'unrelated')
    response = client.get(ROOT)
    assert response.status_code == 200 and 'no-store' in response.headers['Cache-Control']
    assert 'Contrats d’apprentissage' not in response.text
    with client.session_transaction() as session:
        token = session['_school_test_token']
    yield client, {'X-CSRF-Token':token}
    with client.session_transaction() as session:
        assert session['admin_ok'] and not any(k in session for k in ('_student_auth','_trainer_auth','_company_auth'))
    with closing(application.db()) as db:
        assert [r[0] for r in db.execute('SELECT id FROM candidats')] == ['unrelated']
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='trainers'").fetchone():
            assert not db.execute("SELECT id FROM trainers WHERE id='lucie'").fetchall()


def test_no_unauthenticated_or_public_testing(client):
    assert client.get(ROOT).status_code == 302
    assert client.get(CALL).status_code == 403
    assert client.post(ROOT).status_code == 403
    assert not list(Path(application.DATA_DIR).glob('campus-tests*'))


def test_results_as_first_page_after_creating_demo(campus):
    c,_=campus
    page=BeautifulSoup(c.get(ROOT+'/espace/resultats').data,'html.parser')
    assert [s.contents[0].strip() for s in page.select('.sr-subject summary span')]==[
        'Culture générale et expression','Management opérationnel']
    assert 'Matière non renseignée' not in c.get(
        ROOT+'/admin/bulletins?promotion=mos&semestre=1&etudiant=camille').text
    work=BeautifulSoup(c.get(ROOT+'/formateur/devoirs-notes').data,'html.parser')
    import json
    state=json.loads(work.select_one('#gradebook-state').string)
    assert len(state['items'])==5
    assert {s['name'] for s in state['subjects']}=={'Culture générale et expression','Management opérationnel'}


def test_demo_homework_and_results_links(campus):
    c,_=campus
    with closing(sqlite3.connect(Path(application.DATA_DIR)/'campus-tests-v1.sqlite')) as db, db:
        db.execute("PRAGMA user_version=1")
        db.execute("UPDATE candidats SET commentaires='Pense à préparer ton oral de vendredi. Les consignes sont dans Devoirs et notes.' WHERE id='camille'")
        db.execute("UPDATE candidats SET commentaires='Message personnel' WHERE id='noe'")
    home=c.get(ROOT+'/espace/mon-dossier',follow_redirects=True)
    assert 'Les consignes sont dans « Mes devoirs »' in home.text
    with closing(sqlite3.connect(Path(application.DATA_DIR)/'campus-tests-v1.sqlite')) as db:
        assert db.execute("SELECT commentaires FROM candidats WHERE id='noe'").fetchone()[0]=='Message personnel'
    work=BeautifulSoup(c.get(ROOT+'/espace/devoirs-notes').data,'html.parser')
    assert work.select_one('[data-gradebook]')['data-student-prefix']==ROOT
    assert work.select_one('a[href="'+ROOT+'/espace/resultats"]')
    results=BeautifulSoup(c.get(ROOT+'/espace/resultats').data,'html.parser')
    assert len(results.select('.sr-subject'))==2 and not results.select('.sr-subject[open]')
    assert len(results.select('.sr-mark'))==4
    assert len(results.select('.sr-docs a'))==1 and 'Oral de cinq minutes' not in results.text


def test_scope_and_write_guards(campus):
    c, headers = campus
    for url in ('/formateur','/espace/mon-dossier','/entreprise','/formateur/appreciations',
                '/espace/documents','/formateur/indisponibilites','/formateur/devoirs-notes'):
        r = c.get(ROOT+url,follow_redirects=True)
        assert r.status_code == 200 and 'unrelated' not in r.text
        page = BeautifulSoup(r.data,'html.parser')
        links = page.select('.ia-shortcuts nav a')
        assert len(links)>=4 and all(a['href'].startswith(ROOT+'/') for a in links)
        assert page.select_one('[data-test-root]')
        brand = page.select_one('#academy-header .academy-header-brand')
        logo = brand.select_one('img.academy-full-logo')
        assert logo['src'].endswith('/static/academy-official-logo.png')
        assert (logo['width'], logo['height'], logo['alt']) == ('5906', '1772', 'Intégrale Academy')
        assert not brand.select('.academy-wordmark, .academy-sigle') and not brand.get_text(strip=True)
        if page.select_one('#ia-welcome'):
            assert page.select_one('#ia-welcome .ia-launch-logo')['src'] == logo['src']
    assert c.get(ROOT+'/entreprise?tab=results&student=noe').status_code==404
    assert c.get(ROOT+'/admin').status_code==404
    assert c.post(CALL+'/appel',json={}).status_code==403
    assert c.post(CALL+'/assistant',headers=headers,json={}).status_code==403
    assert c.post(ROOT+'/formateur/appreciations/proposer',headers=headers,json={}).status_code==403
    assert c.post(ROOT+'/espace/documents',headers=headers,json={}).status_code==403
    assert c.post(ROOT,data={'token':'wrong'}).status_code==403


def visible(response):
    return ' '.join(BeautifulSoup(response.data,'html.parser').stripped_strings)


def test_attendance_grades_and_reset_for_all_three_spaces(campus):
    c, headers = campus
    r = c.get(CALL+'/state').json['attendance']
    assert r['version']==0
    by_id={s['id']:s['employer'] for s in r['students']}
    assert by_id['camille']['name']=='Horizon Sécurité' and by_id['camille']['tutor']=='Alex Lemaire'
    assert by_id['noe']['state']=='none'
    assert 'Horizon Sécurité' in c.get(ROOT+'/formateur').text
    response=c.post(CALL+'/appel',headers=headers,json=dict(version=0,students=[
        dict(id='camille',status='absent',late_minutes=0),dict(id='noe',status='present',late_minutes=0)]))
    assert response.status_code==200 and response.json['attendance']['version']==1
    assert '3 absences enregistrées' in visible(c.get(ROOT+'/entreprise?tab=attendance'))
    assert '6 h 00' in visible(c.get(ROOT+'/espace/absences'))
    course=c.get(ROOT+'/espace/cours/cours-21')
    assert course.status_code==200 and 'Noé' not in course.text
    grade=c.get(GRADE+'/state').json['item']
    response=c.post(GRADE+'/notes',headers=headers,json=dict(version=grade['version'],students=[
        dict(id='camille',score=18,status='graded',comment='Excellent exemple'),
        dict(id='noe',score=11,status='graded',comment='Avis privé')]))
    assert response.status_code==200
    for url in ('/espace/resultats','/entreprise?tab=results'):
        page=c.get(ROOT+url).text
        assert 'Excellent exemple' in page and 'Avis privé' not in page
        assert '15,25' in page
    admin=ROOT+'/admin/bulletins?promotion=mos&semestre=1&etudiant=camille'
    docs=ROOT+'/espace/resultats?semestre=1&document='
    assert c.get(docs+'releve.pdf').status_code==200
    assert c.get(docs+'bulletin.pdf').status_code==404
    form=BeautifulSoup(c.get(admin).data,'html.parser').select_one('#rc-publish form')
    data={i['name']:i['value'] for i in form.select('input')}
    assert c.post(admin,data=dict(data,csrf_token='wrong')).status_code==400
    assert c.post(admin,data=data).status_code==303
    assert 'Excellent exemple' in c.get(ROOT+'/espace/resultats').text
    assert c.get(docs+'releve.pdf').status_code==200
    pdf=c.get(docs+'bulletin.pdf')
    assert pdf.status_code==200 and pdf.mimetype=='application/pdf'
    for page in PdfReader(BytesIO(pdf.data)).pages:
        assert 'DOCUMENT FICTIF' in page.extract_text()
    assert c.post(ROOT,data={'token':headers['X-CSRF-Token']}).status_code==303
    assert c.get(CALL+'/state').json['attendance']['version']==0
    assert '2 absences enregistrées' in visible(c.get(ROOT+'/entreprise?tab=attendance'))
    assert '14,5' in c.get(ROOT+'/espace/resultats').text
    assert c.get(docs+'bulletin.pdf').status_code==404


def test_private_specimens(campus):
    c,_=campus
    soup=BeautifulSoup(c.get(ROOT+'/espace/documents').data,'html.parser')
    assert len(soup.select('img[data-student-card-image]'))==2
    for image in soup.select('img[data-student-card-image]'):
        assert c.get(image['src']).mimetype=='image/png'
    assert not soup.select('[href*=wallet]')
    for link in soup.select('.sw-school-document-actions a, .sw-card-tools a, .sw-face-links a'):
        assert link['target']=='_blank'
        doc=c.get(link['href'])
        assert doc.status_code==200
        if doc.mimetype=='application/pdf':
            for page in PdfReader(BytesIO(doc.data)).pages:
                assert 'SPÉCIMEN' in page.extract_text()
    assert c.get(ROOT+'/admin/bulletins/promotion.zip?promotion=mos&semestre=1').status_code==403
    assert c.get(ROOT+'/admin/candidat/camille').status_code==404


def test_active_future_and_expired_employers():
    with closing(sqlite3.connect(':memory:')) as conn:
        conn.executescript("""
            CREATE TABLE companies(id,name,active,email);
            CREATE TABLE company_students(candidate_id,company_id,start_date,end_date,tutor);
            INSERT INTO companies VALUES('one','Employer',1,'private'),('two','Other',0,'private');
            INSERT INTO company_students VALUES
                ('active','one','2026-04-04','2027-01-21','Tutor'),
                ('future','one','2027-02-01',NULL,'Tutor'),
                ('expired','one','2026-04-04','2027-01-20','Tutor'),
                ('disabled','two','2026-04-04',NULL,'Tutor'),
                ('outside','one','2026-04-04',NULL,'Secret');
        """)
        roster = [dict(id=i) for i in ('active','future','expired','disabled','unknown')]
        add_employers(conn, roster, '2027-01-21')
        assert [r['employer']['state'] for r in roster]==['active','future','none','active','none']
        assert 'Secret' not in str(roster) and 'private' not in str(roster)


def test_checked_contract_without_portal_link(client):
    from opco_fixtures import account, contract
    seed(2026, 'cam')
    with closing(application.db()) as db:
        account(db)
        contract(db, 'cam', employer_name='Horizon', employer_email='private@example.invalid')
        contract(db, 'cam', employer_name='Terminated', rupture_notice=True)
        contract(db, 'cam', employer_name='Mismatch', apprentice_last_name='Different')
        rows = [dict(id='cam')]
        add_employers(db, rows, '2027-01-21')
        assert rows[0]['employer']['name']=='Horizon'
        assert 'private' not in str(rows)
        contract(db, 'cam', employer_name='Two employers')
        add_employers(db, rows, '2027-01-21')
        assert rows[0]['employer']['state']=='check'


def test_portal_titles_share_the_documents_style(campus):
    c, _ = campus
    pages = {
        'étudiant': {
            '/espace/documents': 'Mes documents',
            '/espace/pedagogie': 'Mes cours',
            '/espace/resultats': 'Mes résultats',
            '/espace/planning': 'Mon planning',
            '/espace/devoirs-notes': 'Mes devoirs',
            '/espace/entreprise': 'Mon entreprise',
            '/espace/absences': 'Mes absences et retards',
            '/espace/mon-dossier': 'Bonjour Camille',
        },
        'formateur': {
            '/formateur': 'Bonjour Lucie',
            '/formateur/pedagogie': 'Mes cours',
            '/formateur/cours/cours-21': 'Management opérationnel',
            '/formateur/planning': 'Mon planning',
            '/formateur/devoirs-notes': 'Devoirs et notes',
            '/formateur/indisponibilites': 'Mes indisponibilités',
            '/formateur/appreciations': 'Appréciations du semestre',
        },
        'entreprise': {
            '/entreprise': 'Mes alternants',
            '/entreprise?tab=planning': 'Le planning',
            '/entreprise?tab=results': 'Notes et bulletins',
            '/entreprise?tab=attendance': 'Absences et retards',
        },
    }
    for role, routes in pages.items():
        for path, label in routes.items():
            response = c.get(ROOT + path, follow_redirects=True)
            assert response.status_code == 200, path
            page = BeautifulSoup(response.data, 'html.parser')
            assert len(page.select('main h1')) == 1, path
            assert page.select_one('.ia-title-context').get_text(strip=True) == 'Mon espace ' + role, path
            title = page.select_one('.ia-title h1')
            assert title.get_text() == label and title.em.get_text(strip=True), path
            for heading in page.select('main h1, main h2, main h3'):
                assert not heading.get_text(strip=True).endswith('.'), (path, heading)


def test_personal_memos_in_three_demo_profiles(campus):
    c,headers=campus
    for role,home in [('espace','/espace/mon-dossier'),('formateur','/formateur'),('entreprise','/entreprise')]:
        url=ROOT+'/'+role+'/pense-betes'
        page=BeautifulSoup(c.get(ROOT+home,follow_redirects=True).text,'html.parser')
        assert page.select_one('[data-memo-api]')['data-memo-api']==url
        assert page.select_one('#pense-betes')['data-memo-csrf']==headers['X-CSRF-Token']
        assert c.get(url).json['items']==[]
        response=c.post(url,headers=headers,json=dict(action='create',kind='note',body=role,color='mint'))
        assert response.status_code==200 and response.json['items'][0]['body']==role
    assert c.get(ROOT+'/espace/pense-betes').json['items'][0]['body']=='espace'
    with closing(application.db()) as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='portal_memos'").fetchone():
            assert not conn.execute('SELECT 1 FROM portal_memos').fetchone()
