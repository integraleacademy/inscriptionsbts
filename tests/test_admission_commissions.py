from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
import json
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup
import pytest

from admission_commission_mail import deliver_commission_mail
from admission_commissions import process_commissions
from admission_journey import PARIS, scheduled_commission
from candidate_workflows import VALIDATION_SUBJECT
from test_admissions_2027 import application, auth, client, seed
from utils import MailOutcomeUnknown


def meeting(opened):
    row = dict(statut='preinscription', bts='MOS', rentree_annee=2027, review_started_at=opened)
    return scheduled_commission(row, {})


@pytest.mark.parametrize(('opened', 'expected'), [
    ('2026-12-03', '2026-12-16'), ('2026-12-15', '2026-12-16'),
    ('2026-12-16', '2026-12-16'), ('2026-12-16T23:10:00Z', '2026-12-30'),
    ('2026-12-17', '2026-12-30'), ('2026-12-31', '2027-01-13'),
    ('2027-03-27', '2027-04-07'),
])
def test_fortnightly_calendar(opened, expected):
    assert meeting(opened) == date.fromisoformat(expected)


def prepare_candidate(cid, opened='2026-12-03', status='preinscription', year=2027):
    seed(year, cid, status)
    with application.db() as conn:
        conn.execute('UPDATE candidats SET created_at=? WHERE id=?', (opened, cid))


def process(instant):
    return process_commissions(application.db, datetime.fromisoformat(instant).astimezone(PARIS))


def test_commission_runs_once_on_thursday_without_a_portal_visit(client):
    prepare_candidate('en-analyse')
    assert process('2026-12-16T23:59:59+01:00') == 0
    assert process('2026-12-17T08:59:59+01:00') == 0
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(process, ['2026-12-17T09:00:00+01:00'] * 2))
    assert sorted(results) == [0, 1]
    with application.db() as conn:
        row = conn.execute("SELECT statut,date_validee FROM candidats WHERE id='en-analyse'").fetchone()
        assert row['statut'] == 'validee' and row['date_validee'].startswith('2026-12-17')
        decisions = conn.execute("SELECT payload FROM logs WHERE candidat_id='en-analyse' AND type='STATUT_CHANGE'").fetchall()
        assert [json.loads(e[0])['commission'] for e in decisions] == ['2026-12-16']
    doc = BeautifulSoup(client.get('/espace/en-analyse').data, 'html.parser')
    assert doc.select_one('[data-step="validated"] time').get_text() == '17/12/2026'
    assert doc.select_one('.admission-commission') is None


def test_manual_validation_wins_and_its_date_is_preserved(client):
    prepare_candidate('manuel')
    auth(client)
    client.get('/admin/candidat/manuel')
    with client.session_transaction() as state:
        headers = {'X-CSRF-Token': state['_candidate_message_csrf']}
    data = dict(id='manuel', value='validee')
    preview = client.post('/admin/update-status', json={**data, 'preview': True}, headers=headers)
    confirmed = client.post('/admin/update-status', json={**data, 'preview_token': preview.json['preview_token']}, headers=headers)
    assert confirmed.status_code == 200
    with application.db() as conn:
        before = conn.execute("SELECT date_validee,token_confirm FROM candidats WHERE id='manuel'").fetchone()
    assert process('2026-12-17T15:00:00+01:00') == 0
    with application.db() as conn:
        assert tuple(conn.execute("SELECT date_validee,token_confirm FROM candidats WHERE id='manuel'").fetchone()) == tuple(before)
        assert conn.execute("SELECT count(*) FROM logs WHERE candidat_id='manuel' AND type='STATUT_CHANGE'").fetchone()[0] == 1


def test_restart_recovers_due_applications_and_respects_other_statuses_and_programs(client):
    prepare_candidate('a-rattraper')
    prepare_candidate('attente-documents', status='docs_non_conformes')
    prepare_candidate('annule', status='annulee')
    prepare_candidate('archive', year=2026)
    prepare_candidate('autre-parcours')
    prepare_candidate('retour-en-analyse', status='docs_non_conformes')
    with application.db() as conn:
        conn.execute("UPDATE candidats SET bts='PARCOURS-SECURITE' WHERE id='autre-parcours'")
        conn.execute("UPDATE candidats SET statut='preinscription' WHERE id='retour-en-analyse'")
        assert conn.execute("SELECT review_started_at FROM candidats WHERE id='retour-en-analyse'").fetchone()[0]
        conn.execute("UPDATE candidats SET review_started_at='2026-12-18T10:00:00Z' WHERE id='retour-en-analyse'")
    assert process('2026-12-19T13:00:00+01:00') == 1
    with application.db() as conn:
        assert [r[0] for r in conn.execute("SELECT id FROM candidats WHERE statut='validee'")] == ['a-rattraper']
    doc = BeautifulSoup(client.get('/espace/retour-en-analyse').data, 'html.parser')
    assert doc.select_one('.admission-commission time').get_text() == '30/12/2026'


def deliver(sender, hour=9):
    return deliver_commission_mail(application.db, sender, datetime(2026, 12, 17, hour, tzinfo=PARIS))


def test_commission_mails_one_working_confirmation_and_archives_the_receipt(client):
    prepare_candidate('a-notifier')
    with application.db() as conn:
        conn.execute("UPDATE candidats SET tel='numéro incomplet' WHERE id='a-notifier'")
    calls = []

    def sender(address, subject, html, *, idempotency_key):
        calls.append((address, subject, html))
        return 'brevo-receipt'

    assert deliver(sender) == 0
    assert process('2026-12-17T09:00:00+01:00') == 1
    # A worker restarting with the old decision in its database must also handle this case.
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(deliver, [sender, sender])) == [0, 1]
    assert deliver(sender, 12) == 0
    [(address, subject, html)] = calls
    assert address == 'a-notifier@example.test' and subject == VALIDATION_SUBJECT
    link = BeautifulSoup(html, 'html.parser').select_one('a[href*="/confirm-inscription?"]')['href']
    url = urlsplit(link)
    with application.db() as conn:
        row = conn.execute("SELECT statut,date_validee,token_confirm FROM candidats WHERE id='a-notifier'").fetchone()
        assert row['statut'] == 'validee' and row['date_validee'].startswith('2026-12-17')
        assert parse_qs(url.query)['token'] == [row['token_confirm']]
        event = conn.execute("SELECT payload,email_html FROM logs WHERE type='MAIL_ENVOYE'").fetchone()
        assert json.loads(event['payload'])['message_id'] == 'brevo-receipt'
        assert 'Confirmer mon inscription' in event['email_html'] and row['token_confirm'] not in event['email_html']
    assert client.get(url.path + '?' + url.query).status_code == 200
    auth(client)
    assert VALIDATION_SUBJECT in client.get('/admin/candidat/a-notifier/emails').text


def test_catchup_ignores_manual_decisions_prior_validation_mails_and_changed_statuses(client):
    for cid in ('recu-seulement', 'deja-envoye', 'mail-individuel', 'decision-manuelle',
                'annule-depuis', 'relance-legacy'):
        prepare_candidate(cid)
    assert process('2026-12-17T09:00:00+01:00') == 6
    with application.db() as conn:
        conn.execute("UPDATE candidats SET statut='annulee' WHERE id='annule-depuis'")
        for cid, event, details in (
            ('recu-seulement', 'MAIL_ENVOYE', {'type': 'accuse_reception'}),
            ('deja-envoye', 'MAIL_ENVOYE', {'type': 'resend', 'objet': 'Intégrale Academy – Candidature validee'}),
            ('mail-individuel', 'MAIL_ENVOYE', {'canal': 'email', 'objet': VALIDATION_SUBJECT, 'message_id': 'receipt'}),
            ('decision-manuelle', 'STATUT_CHANGE', {'statut': 'validee'}),
        ):
            conn.execute('INSERT INTO logs(id,cid,type,payload) VALUES(?,?,?,?)',
                         ('ancien-' + cid, cid, event, json.dumps(details)))
        conn.execute("""INSERT INTO logs(id,cid,type,payload) VALUES('relance','relance-legacy',
                     'RELANCE_ENVOYEE','candidature_validee / mail_id: receipt / sms_id: False')""")
    addresses = []

    def sender(address, *args, **kwargs):
        addresses.append(address)
        return 'receipt'

    assert deliver(sender) == 1
    assert addresses == ['recu-seulement@example.test']


def test_certain_rejection_is_retried_and_uncertain_sends_are_flagged(client):
    prepare_candidate('refus')
    prepare_candidate('incertain')
    assert process('2026-12-17T09:00:00+01:00') == 2
    attempts = []

    def sender(address, subject, html, *, idempotency_key):
        attempts.append((address, idempotency_key))
        if address.startswith('incertain'):
            raise MailOutcomeUnknown()
        return 'receipt' if attempts.count((address, idempotency_key)) > 1 else False

    assert deliver(sender) == 0
    assert deliver(sender) == 0
    assert deliver(sender, 10) == 1
    assert deliver(sender, 12) == 0
    assert len(attempts) == 3 and len(set(attempts)) == 2
    with application.db() as conn:
        assert {tuple(row) for row in conn.execute(
            "SELECT candidat_id,type FROM logs WHERE id LIKE 'commission-mail-%'"
        )} == {('refus', 'MAIL_ENVOYE'), ('incertain', 'ENVOI_A_VERIFIER')}
