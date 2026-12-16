"""The App Store link only appears for our published iOS app in France."""
import pytest
import requests

import campus_store as store


@pytest.fixture
def discovery(monkeypatch):
    monkeypatch.delenv('CAMPUS_APP_STORE_ID', raising=False)
    monkeypatch.setenv('CAMPUS_STORE_LOOKUP_FR', '1')
    clock = [1000]
    jobs = []

    class Thread:
        def __init__(self, *, target, name, daemon):
            assert daemon
            self.target = target

        def start(self):
            jobs.append(self.target)

    monkeypatch.setattr(store, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(store, 'Thread', Thread)
    return store.FrenchStore(), clock, jobs


def test_non_blocking_link_and_expiry(discovery, monkeypatch):
    lookup, clock, jobs = discovery
    results = [False, True, None, False]

    def response():
        result = results.pop(0)
        if result is None:
            raise requests.Timeout()
        return result

    monkeypatch.setattr(store, '_in_france', response)
    for _ in range(10):
        assert lookup.published_id() is None
    assert len(jobs) == 1
    jobs.pop()()
    assert lookup.published_id() is None and not jobs
    clock[0] += 3600
    assert lookup.published_id() is None
    jobs.pop()()
    assert lookup.published_id() == store.APPLE_ID
    clock[0] += 3600
    assert lookup.published_id() == store.APPLE_ID
    jobs.pop()()
    assert lookup.published_id() == store.APPLE_ID and not jobs
    clock[0] += 3601
    assert lookup.published_id() is None
    jobs.pop()()
    assert lookup.published_id() is None


def test_manual_and_disabled(discovery, monkeypatch):
    lookup, _, jobs = discovery
    monkeypatch.delenv('CAMPUS_STORE_LOOKUP_FR')
    assert lookup.published_id() is None
    monkeypatch.setenv('CAMPUS_APP_STORE_ID', 'invalid')
    assert lookup.published_id() is None
    monkeypatch.setenv('CAMPUS_APP_STORE_ID', '1234567890')
    assert lookup.published_id() == '1234567890' and not jobs


@pytest.mark.parametrize('change, available', [
    ({}, True), ({'trackId': 123456}, False), ({'bundleId': 'other'}, False),
    ({'kind': 'mac-software'}, False), ({'kind': None}, False)])
def test_exact_apple_listing_only(monkeypatch, change, available):
    result = dict(trackId=int(store.APPLE_ID), kind='software', bundleId=store.BUNDLE)
    result.update(change)

    def get(url, **options):
        assert url == 'https://itunes.apple.com/lookup'
        assert options == dict(params={'id': '6843347477', 'country': 'fr'},
                               timeout=(3, 5), allow_redirects=False)
        return type('Response', (), {'status_code': 200, 'json': lambda self: {'results': [result]}})()

    monkeypatch.setattr(store.requests, 'get', get)
    assert store._in_france() is available
