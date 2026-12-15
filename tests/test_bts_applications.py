"""Public BTS retries and strictly reversible grouping, with synthetic data only."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock, patch

import pytest
from admission_commissions import process_commissions
from test_admissions_2027 import application, auth, client, payload


@pytest.fixture
def deliveries(client, monkeypatch):
    monkeypatch.setattr(application, 'campaign_is_open', lambda: True)
    monkeypatch.setenv('BASE_URL', 'https://admissions.example.test')
    mail, sms = Mock(return_value='email-ok'), Mock(return_value='sms-ok')
    monkeypatch.setattr(application, 'send_mail', mail)
    monkeypatch.setattr(application, 'send_sms_brevo', sms)
    return mail, sms


def post(visitor, **overrides):
    response = visitor.post('/submit', data=dict(payload(), **overrides),
                            base_url='http://backend.test', headers={'Accept': 'application/json'})
    assert response.status_code == 200 and response.json['ok'], response.text
    return response.json


def dossiers():
    with closing(application.db()) as conn:
        return [dict(r) for r in conn.execute('SELECT * FROM candidats ORDER BY created_at')]


def test_retry_preserves_original_files_answers_and_private_link(client, deliveries):
    mail, sms = deliveries
    receipt = post(client, mode='distanciel', bts_duplicate_of='ignored', statut='confirmee')
    original, = dossiers()
    assert original['statut'] == 'preinscription' and original['bts_duplicate_of'] is None
    assert receipt['redirect'] == '/espace/' + original['slug_public']
    link = 'https://admissions.example.test' + receipt['redirect']
    assert link in mail.call_args.args[2] and link in sms.call_args.args[1]
    assert client.get(receipt['redirect']).status_code == 200
    files = set(Path(application.UPLOAD_DIR).rglob('*'))
    assert post(application.app.test_client(), email='CAMILLE@EXAMPLE.TEST', tel='0612345678',
                nom=' test  ', prenom='  cAMiLLe ', projet_pourquoi='Autre réponse') == {
                    'ok': True, 'already_received': True, 'redirect': '/espace/connexion'}
    assert post(client, email='autre@example.test', email_confirm='autre@example.test')['already_received']
    assert client.post('/submit', data=payload()).location == '/espace/connexion'
    assert dossiers() == [original] and set(Path(application.UPLOAD_DIR).rglob('*')) == files
    assert mail.call_count == sms.call_count == 1


def test_concurrent_retries_have_only_one_deposit_and_notification_pair(client, deliveries):
    ready = Barrier(4)
    def submit(_):
        visitor = application.app.test_client()
        ready.wait(timeout=10)
        return post(visitor)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(submit, range(4)))
    assert sum(r['already_received'] for r in results) == 3
    assert len(dossiers()) == len(list(Path(application.UPLOAD_DIR).iterdir())) == 1
    assert all(sender.call_count == 1 for sender in deliveries)
    with closing(application.db()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM logs WHERE type='PREINSCRIPTION_RECU'").fetchone()[0] == 1


def test_distinct_people_courses_and_cohorts_remain_separate(client, deliveries):
    post(client)
    with closing(application.db()) as conn, conn:
        conn.execute("UPDATE candidats SET rentree_annee=2026")
    assert not post(client)['already_received']
    assert not post(client, bts='CG')['already_received']
    assert not post(client, prenom='Autre')['already_received']
    assert not post(client, date_naissance='2008-01-02')['already_received']
    assert len({r['numero_dossier'] for r in dossiers()}) == 5


def test_provider_failure_does_not_invalidate_commit_or_trigger_a_second_send(client, deliveries):
    for sender in deliveries:
        sender.side_effect = TimeoutError()
    assert not post(client)['already_received']
    assert post(client)['already_received']
    assert len(dossiers()) == 1 and all(sender.call_count == 1 for sender in deliveries)
    with closing(application.db()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM logs WHERE type='MESSAGE_ECHEC'").fetchone()[0] == 2


def test_upload_exception_rolls_back_sql_and_only_new_files(client, deliveries, monkeypatch):
    save = application.guided_uploads
    def fail(*args, **kwargs):
        save(*args, **kwargs)
        raise OSError('upload failed')
    with monkeypatch.context() as m:
        m.setattr(application, 'guided_uploads', fail)
        m.setitem(application.app.config, 'PROPAGATE_EXCEPTIONS', True)
        with pytest.raises(OSError):
            post(client)
    assert not dossiers() and not list(Path(application.UPLOAD_DIR).iterdir())
    assert not post(client)['already_received']


@pytest.fixture
def pair(client, deliveries):
    post(client)
    with patch('bts_applications.already_received', return_value=False):
        post(client)
    return dossiers()


def admin_form(client, pair):
    first, second = pair
    path = '/admin/candidat/' + first['id']
    auth(client)
    page = client.get(path)
    assert page.status_code == 200 and 'Regrouper les deux dépôts' in page.text, page.status_code
    with client.session_transaction() as state:
        return path + '/doublon', dict(action='group', other_id=second['id'], csrf_token=state['_candidate_message_csrf'])


def test_one_active_dossier_two_valid_links_and_reversible_grouping(client, pair, deliveries):
    first, second = pair
    path, fields = admin_form(client, pair)
    assert application.app.test_client().post(path, data=fields).status_code == 403
    assert client.post(path, data=dict(fields, csrf_token='invalid')).status_code == 400
    assert client.post(path, data=fields).status_code == 303
    assert client.post(path, data=fields).status_code == 409
    assert client.get('/admin/candidat/' + second['id']).location == '/admin/candidat/' + first['id']
    assert 'Dissocier les deux dossiers' in client.get('/admin/candidat/' + first['id']).text
    assert client.get('/api/kpi').json['preinscription'] == 1
    assert client.get('/data.json').json == dict(a_traiter=1, total=1)
    assert [r['id'] for r in client.get('/admin/json?q=' + second['numero_dossier']).json['rows']] == [first['id']]
    assert len(client.get('/admin/export.json').json) == 1
    assert post(client)['already_received']
    assert all(sender.call_count == 2 for sender in deliveries)
    assert dossiers() == [first, dict(second, bts_duplicate_of=first['id'])]
    assert client.post(path, data=dict(fields, action='restore')).status_code == 303
    assert dossiers() == pair and client.get('/api/kpi').json['preinscription'] == 2
    assert client.post(path, data=fields).status_code == 303
    assert process_commissions(application.db, datetime.fromisoformat('2028-01-01T10:00:00+01:00')) == 1
    assert [r['statut'] for r in dossiers()] == ['validee', 'preinscription']
    for row in pair:
        page = client.get('/espace/' + row['slug_public'])
        assert 'Ta candidature est validée' in page.text
        assert all(Path(path).exists() for path in json.loads(row['fichiers_ci']))


@pytest.mark.parametrize('change', ['answer', 'file', 'status', 'delay', 'missing'])
def test_grouping_rechecks_identity_files_activity_and_delay_under_lock(client, pair, change):
    path, fields = admin_form(client, pair)
    second = pair[1]
    if change in ('file','missing'):
        file = Path(json.loads(second['fichiers_cv'])[0])
        if change == 'file':
            file.write_bytes(b'%PDF-other')
        else:
            file.unlink()
    else:
        statement = {'answer':"projet_objectif='Autre'", 'status':"statut='validee'",
                     'delay':"created_at='2030-01-01',updated_at='2030-01-01'"}[change]
        with closing(application.db()) as conn, conn:
            conn.execute(f'UPDATE candidats SET {statement} WHERE id=?', (second['id'],))
    assert client.post(path, data=fields).status_code == 409
    assert all(not row['bts_duplicate_of'] for row in dossiers())
