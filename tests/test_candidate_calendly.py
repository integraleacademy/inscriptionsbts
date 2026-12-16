"""Lecture des RDV, avec un transport isolé du CRM de production."""
from datetime import datetime, timezone
import hmac
import json
from types import SimpleNamespace

import pytest
import requests

from test_admissions_2027 import application, auth, client, seed
import candidate_calendly as cal


NOW = datetime(2026, 12, 16, 10, tzinfo=timezone.utc)


def event(start, **values):
    return {'start': start, 'title': 'Entretien BTS', 'host': 'Conseillère', **values}


def test_agenda_order_results_and_paris_time():
    items = [
        event('2026-12-18T10:00:00Z', canceled=True, rescheduled=True),
        event('2026-12-05T13:00:00Z', response='no_answer'),
        event('2026-12-16T08:00:00Z'),
        event('2026-12-17T08:00:00Z', end='2026-12-17T08:15:00Z'),
        event('2026-12-25T13:00:00Z', canceled=True),
        event('2027-07-12T10:00:00+00:00'),
        event('2026-12-10T10:00:00Z', response='answered'),
    ]
    detail = cal.present({'events': items}, 'ready', NOW, True)
    assert detail['state'] == 'upcoming' and detail['count'] == 7
    assert detail['date'] == '17/12/2026 · 09 h 00'
    assert detail['upcoming'][0]['duration'] == 15
    assert detail['upcoming'][1]['date'].endswith('12 h 00')
    assert [a['state'] for a in detail['history']] == ['canceled', 'rescheduled', 'past', 'answered', 'no_answer']
    assert cal.present({'events': [event('2026-12-16T09:50Z', end='2026-12-16T10:15Z')]},
                       'ready', NOW, False)['state'] == 'current'


@pytest.mark.parametrize('items,coverage,state', [
    ([], 'ready', 'none'), ([], 'offline', 'unavailable'), ([event('?')], 'ready', 'verify'),
    ([event('2026-12-31T12:00Z', canceled=True)], 'ready', 'canceled'),
    ([event('2026-12-05T13:00Z')], 'ready', 'past')])
def test_no_false_future_or_absence(items, coverage, state):
    summary = cal.present({'events': items}, coverage, NOW, False)
    assert summary['state'] == state
    assert not {'upcoming', 'history', 'title', 'host'} & summary.keys()


def test_identity_minimized():
    row = dict(nom="LE-GALL", prenom="Renée", email=" TEST@Example.org ", tel="06 23 45 67 89")
    encoded = cal._identity(row, b'key')
    assert encoded == cal._identity(dict(nom="Le Gall", prenom="Renee", email="test@example.org",
                                          tel="+33 6 23 45 67 89"), b'key')
    assert encoded['names'][0] == hmac.digest(b'key', b'name\0reneelegall', 'sha256').hex()
    assert '@' not in json.dumps(encoded) and 'Renee' not in json.dumps(encoded)


def test_api_is_private_and_never_uses_browser_coordinates(client, monkeypatch):
    seed(2027, 'one', 'preinscription')
    seed(2027, 'two', 'validee')
    address = '/admin/calendly'
    data = {'ids': ['one', 'two'], 'email': 'untrusted@example.org'}
    assert client.post(address, json=data).status_code == 403
    auth(client)
    assert client.post(address, json=data).status_code == 403
    directory = client.get('/admin')
    assert 'RDV Calendly · Aurélie' in directory.text and '#calendly' in directory.text
    sheet = client.get('/admin/candidat/one').text
    assert 'id="panel-calendly"' in sheet and 'Rendez-vous Calendly avec Aurélie' in sheet
    with client.session_transaction() as state:
        headers = {'X-CSRF-Token': state['_candidate_message_csrf']}
    def post(body):
        return client.post(address, json=body, headers=headers)
    assert post({'ids': ['one'] * 201}).status_code == 400
    assert post({'ids': ['one', 'two'], 'detail': True}).status_code == 400
    assert post({'ids': ['missing']}).status_code == 404

    key = 'x' * 40
    monkeypatch.setenv('BTS_CALENDLY_READ_KEY', key)
    calls = []
    def crm(url, *, data, headers, **options):
        assert url == cal.CRM_URL and not options['allow_redirects']
        assert b'@' not in data and b'Camille' not in data
        assert headers['X-BTS-Signature'] == hmac.digest(key.encode(), cal.SIGNING_CONTEXT + data, 'sha256').hex()
        people = json.loads(data)['people']
        calls.append(len(people))
        email = hmac.digest(key.encode(), b'email\0one@example.test', 'sha256').hex()
        outputs = [{'events': [event('2025-11-13T10:00Z', response='answered')] if p['email'] == email else []}
                   for p in people]
        return SimpleNamespace(status_code=200, json=lambda: dict(
            ok=True, host_scope='aurelie', results=outputs, coverage='ready'))

    monkeypatch.setattr(cal.requests, 'post', crm)
    directory = post(data)
    assert directory.headers['Cache-Control'] == 'private, no-store'
    assert directory.json['rows']['one']['state'] == 'answered'
    assert directory.json['rows']['two']['state'] == 'none'
    assert 'Conseillère' not in directory.text and calls == [2]
    single = post({'ids': ['one'], 'detail': True})
    assert single.json['rows']['one']['history'][0]['host'] == 'Conseillère'
    assert calls == [2, 1]

    def down(*args, **kwargs):
        raise requests.Timeout('service unreachable')
    monkeypatch.setattr(cal.requests, 'post', down)
    assert post(data).status_code == 503
    monkeypatch.delenv('BTS_CALENDLY_READ_KEY')
    assert post(data).status_code == 503


@pytest.mark.parametrize('scope', [None, 'organization', 'other'])
def test_refuse_team_calendar_or_old_crm_response(monkeypatch, scope):
    payload = dict(ok=True, results=[{'events': [event('2026-12-31T12:00Z')]}], coverage='ready')
    if scope:
        payload['host_scope'] = scope
    monkeypatch.setattr(cal.requests, 'post', lambda *args, **kwargs: SimpleNamespace(
        status_code=200, json=lambda: payload))
    with pytest.raises(ValueError):
        cal._request(b'x' * 40, [{}])


def test_supplement_sends_only_missing_email_over_signed_connection(monkeypatch):
    monkeypatch.setenv('BTS_CALENDLY_READ_KEY', 'z' * 40)
    calls = []
    def crm(url, *, data, headers, **options):
        assert url.startswith('https://assistance-alw9.onrender.com/') and not options['allow_redirects']
        assert headers['X-BTS-Signature'] == hmac.digest(b'z' * 40, cal.SIGNING_CONTEXT + data, 'sha256').hex()
        calls.append(json.loads(data))
        if len(calls) == 1:
            assert b'@' not in data
        else:
            assert list(calls[-1]['addresses'].values()) == ['other@example.test']
            assert b'Camille' not in data and b'0678787878' not in data
        return SimpleNamespace(status_code=200, json=lambda: dict(
            ok=True, host_scope='aurelie', results=[{'events': []}, {'events': [], 'checking': True}],
            missing=[1] if len(calls) == 1 else [], coverage='partial'))
    monkeypatch.setattr(cal.requests, 'post', crm)
    rows = [dict(nom='TEST', prenom='Camille', tel='0678787878', email=e)
            for e in ('test@example.test', 'OTHER@example.test')]
    result = cal.lookup(rows)
    assert len(calls) == 2
    assert cal.present(result['results'][1], 'partial', NOW, True)['state'] == 'checking'
    assert cal.present(dict(events=[], incomplete=True), 'partial', NOW, False)['state'] == 'unavailable'
