"""Private student data is reached through the student's own authenticated home."""
from bs4 import BeautifulSoup
import pytest

from candidate_access import _schema as ensure_accounts
from test_admissions_2027 import application, client, seed


@pytest.fixture
def home(client, monkeypatch):
    monkeypatch.setattr(application.app, 'secret_key', 'student-home-test-only')
    with application.db() as conn:
        ensure_accounts(conn)
    for cid in ('student-a', 'student-b'):
        seed(2027, cid)
        with application.db() as conn:
            conn.execute('INSERT INTO student_accounts VALUES(?,?,0,1,0,0)', (cid, 'test-only'))
            conn.execute('INSERT INTO student_account_members VALUES(?,?)', (cid, cid))
    calls = []
    real_today = application.get_portal_today

    def today(conn, role, who):
        calls.append((role, who))
        return real_today(conn, role, who)

    monkeypatch.setattr(application, 'get_portal_today', today)
    return client, calls


def sign_in(client, who):
    with client.session_transaction() as state:
        state['_student_auth'] = dict(account_id=who, candidate_id=who, version=1, expires_at=4102444800)


@pytest.mark.parametrize('other', [False, True])
def test_candidate_link_requires_matching_student_login_for_planning(home, other):
    client, calls = home
    if other:
        sign_in(client, 'student-b')
    for path in ('/espace/student-a', '/espace/student-a?vue=etudiant'):
        response = client.get(path)
        doc = BeautifulSoup(response.data, 'html.parser')
        assert response.status_code == 200 and calls == []
        assert doc.select_one('.admission-student-link')['href'] == '/espace/connexion'
        assert not doc.select_one('.student-portal-nav, .portal-today, [data-planning-sync-url]')
        assert response.headers['Cache-Control'] == 'private, no-store'
        assert 'Cookie' in response.headers['Vary']
        assert response.headers['Referrer-Policy'] == 'no-referrer'


def test_current_student_opens_own_planning_from_admissions(home):
    client, calls = home
    sign_in(client, 'student-a')
    candidate = BeautifulSoup(client.get('/espace/student-a').data, 'html.parser')
    assert calls == [] and not candidate.select_one('.portal-today')
    response = client.get(candidate.select_one('.admission-student-link')['href'], follow_redirects=True)
    student = BeautifulSoup(response.data, 'html.parser')
    assert calls == [('student', 'student-a')]
    assert student.select_one('.portal-today') and student.select_one('[data-planning-sync-url]')


def test_unknown_student_link_remains_not_found(home):
    client, calls = home
    assert client.get('/espace/not-a-student').status_code == 404
    assert calls == []
