"""Look up our own app in France. Do not send any part of a visitor's request."""
import os
import re
from threading import Lock, Thread
from time import monotonic

import requests

APPLE_ID = '6843347477'
BUNDLE = 'com.integraleacademy.campus'


def _in_france():
    response = requests.get('https://itunes.apple.com/lookup',
                            params={'id': APPLE_ID, 'country': 'fr'},
                            timeout=(3, 5), allow_redirects=False)
    if response.status_code != 200:
        raise ValueError('Store temporarily unavailable')
    result = response.json()
    if not isinstance(result, dict) or not isinstance(result.get('results'), list):
        raise ValueError('Unexpected Store response')
    return any(isinstance(item, dict) and str(item.get('trackId')) == APPLE_ID
               and item.get('bundleId') == BUNDLE and item.get('kind') == 'software'
               for item in result['results'])


class FrenchStore:
    """Lazy, non-blocking cache per web process. No polling without visits."""

    def __init__(self):
        self._lock = Lock()
        self._next = 0
        self._valid_until = 0
        self._busy = False

    def _refresh(self):
        available = None
        try:
            available = _in_france()
        except (requests.RequestException, ValueError):
            available = None
        finally:
            with self._lock:
                now = monotonic()
                self._busy = False
                self._next = now + (900 if available is None else 3600)
                if available is not None:
                    self._valid_until = now + 7200 if available else 0

    def published_id(self):
        configured = os.getenv('CAMPUS_APP_STORE_ID', '')
        if configured:
            return configured if re.fullmatch(r'[0-9]{6,14}', configured) else None
        if os.getenv('CAMPUS_STORE_LOOKUP_FR') != '1':
            return None
        with self._lock:
            now = monotonic()
            start = not self._busy and now >= self._next
            if start:
                self._busy = True
            visible = now < self._valid_until
        if start:
            try:
                Thread(target=self._refresh, name='campus-store-fr', daemon=True).start()
            except RuntimeError:
                with self._lock:
                    self._busy = False
                    self._next = now + 900
        return APPLE_ID if visible else None


published_store_id = FrenchStore().published_id
