"""Admission milestones use the dates of the dossier and its own promotion."""
from datetime import date
import json
import sqlite3

from bs4 import BeautifulSoup
import pytest

from admission_journey import admission_day, admission_journey
from test_admissions_2027 import application, client, seed


@pytest.fixture
def database():
    conn = sqlite3.connect(':memory:')
    conn.executescript('''CREATE TABLE logs (candidat_id TEXT, cid TEXT, type TEXT, payload TEXT, created_at TEXT);
        CREATE TABLE student_promotions(candidate_id TEXT, promotion_id TEXT);
        CREATE TABLE promotions(id TEXT, date_debut TEXT);''')
    yield conn
    conn.close()


def dossier(status, **extra):
    return dict(id='test', statut=status, created_at='2026-12-03T08:12:34', **extra)


def test_received_and_review_share_receipt_date_in_the_actual_page(client):
    seed(2027, 'demande', 'preinscription')
    with application.db() as conn:
        conn.execute("UPDATE candidats SET created_at='2026-12-03T08:30:00Z',mode='distanciel' WHERE id='demande'")
    doc = BeautifulSoup(client.get('/espace/demande').data, 'html.parser')
    steps = doc.select('.admission-timeline > li')
    assert [s.h3.get_text(strip=True) for s in steps] == [
        'Candidature reçue', 'Analyse de ton dossier', 'Candidature validée',
        'Inscription confirmée', 'Présence confirmée pour la rentrée', 'Bienvenue à Intégrale Academy',
    ]
    assert [s.time.get_text() for s in steps[:2]] == ['03/12/2026', '03/12/2026']
    assert steps[1]['aria-current'] == 'step' and 'En cours' in steps[1].get_text()
    assert steps[1].select_one('.admission-commission time').get_text() == '16/12/2026'
    assert 'En ligne - 100% à distance en visioconférence' in doc.get_text()
    assert all(s.time is None for s in steps[2:])
    assert doc.select_one('.admission-intake').get_text(strip=True) == 'Rentrée septembre 2027'


def test_legacy_status_events_and_scheduled_welcome(database):
    for cid, status, stamp in [('test', 'validee', '2027-01-03T08:10:00'),
                               ('test', 'confirmee', '2027-01-06T23:40:00Z'),
                               ('test', 'reconf_en_cours', '2027-04-01T11:00:00'),
                               ('test', 'reconf_en_cours', '2027-04-04T11:00:00'),
                               ('other', 'reconfirmee', '2027-04-05')]:
        database.execute('INSERT INTO logs VALUES(NULL,?,?,?,?)', (cid, 'STATUT_CHANGE', json.dumps({'statut': status}), stamp))
    database.execute("INSERT INTO promotions VALUES('groupe', '2027-09-06')")
    database.execute("INSERT INTO student_promotions VALUES('test', 'groupe')")
    row = dossier('reconf_en_cours', date_validee='illisible')
    journey = admission_journey(database, row, today=date(2027, 4, 6))
    assert journey['enrolled'] and journey['completed'] == 4
    assert [step['day'] for step in journey['steps']] == [
        date(2026, 12, 3), date(2026, 12, 3), date(2027, 1, 3), date(2027, 1, 7), date(2027, 4, 4), date(2027, 9, 6)]
    assert journey['steps'][4]['prefix'] == 'Demandée le' and journey['steps'][4]['state'] == 'active'
    assert journey['steps'][5]['state'] == 'pending'
    row.update(statut='reconfirmee', date_reconfirmee='06/04/2027')
    assert admission_journey(database, row, today=date(2027, 9, 5))['completed'] == 5
    started = admission_journey(database, row, today=date(2027, 9, 6))
    assert started['completed'] == 6 and started['steps'][4]['day'] == date(2027, 4, 6)


def test_manual_confirmation_does_not_invent_a_validation_date(database):
    row = dossier('confirmee', date_confirmee='2027-02-01', updated_at='2027-02-14')
    journey = admission_journey(database, row)
    assert journey['steps'][2]['state'] == 'done' and journey['steps'][2]['day'] is None
    assert journey['steps'][3]['day'] == date(2027, 2, 1)
    assert journey['steps'][5]['day'] is None


def test_replacement_documents_preserve_actual_confirmation_but_cancellation_closes_access(database):
    database.execute("INSERT INTO logs VALUES('test',NULL,'STATUT_CHANGE',?, '2027-01-02')", (json.dumps({'statut': 'confirmee'}),))
    assert admission_journey(database, dossier('docs_non_conformes'))['enrolled']
    cancelled = admission_journey(database, dossier('annulee'))
    assert not cancelled['enrolled'] and not any(s['state'] == 'active' for s in cancelled['steps'])
    assert not admission_journey(database, dossier('preinscription'))['enrolled']


@pytest.mark.parametrize(('route', 'token_field', 'day_field', 'milestone'), [
    ('/confirm-inscription', 'token_confirm', 'date_confirmee', 'confirmed'),
    ('/reconfirm-validate', 'token_reconfirm', 'date_reconfirmee', 'reconfirmed'),
    ('/reconfirm', 'token_reconfirm', 'date_reconfirmee', 'reconfirmed'),
])
def test_candidate_action_records_first_date_and_shows_it_in_the_journey(client, route, token_field, day_field, milestone):
    seed(2027, 'demande', 'validee' if milestone == 'confirmed' else 'reconf_en_cours')
    with application.db() as conn:
        conn.execute(f'UPDATE candidats SET {token_field}=? WHERE id=?', ('mon-lien', 'demande'))
    fields = dict(token='mon-lien', sig=application.sign_token('mon-lien'), c1='on', c2='on', c3='on')

    def submit():
        return client.get(route, query_string=fields) if route == '/reconfirm' else client.post(route, data=fields)

    assert submit().status_code == 200
    with application.db() as conn:
        stored = conn.execute(f'SELECT {day_field} FROM candidats WHERE id=?', ('demande',)).fetchone()[0]
        assert admission_day(stored)
        conn.execute(f'UPDATE candidats SET {day_field}=? WHERE id=?', ('2026-01-17', 'demande'))
    assert submit().status_code == 200
    doc = BeautifulSoup(client.get('/espace/demande').data, 'html.parser')
    assert doc.select_one(f'[data-step="{milestone}"] time').get_text() == '17/01/2026'
    assert doc.select_one('.admission-student-link')
