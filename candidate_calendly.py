"""Calendly dans les admissions. Lecture groupée, aucun changement de dossier."""
from contextlib import closing
from datetime import datetime, timezone
import hmac
import json
import os
import re
import time
import unicodedata
from zoneinfo import ZoneInfo

from flask import abort, jsonify, request, session
import requests

from candidate_messages import _equal

CRM_URL = 'https://assistance-alw9.onrender.com/api/integrations/bts-appointments'
SIGNING_CONTEXT = b'integrale-bts-appointments-v1\0'
PARIS = ZoneInfo('Europe/Paris')
BATCH_SIZE = 200


def _identity(row, secret):
    # Même normalisation que dans Assistance. Le premier appel ne transmet
    # que des empreintes, sans identifiant de dossier.
    def digest(kind, value):
        if not value:
            return ''
        return hmac.digest(secret, f'{kind}\0{value}'.encode(), 'sha256').hex()

    def name(part):
        value = unicodedata.normalize('NFKD', str(part or '').casefold())
        return re.sub('[^a-z0-9]', '', value)

    first, last = name(row['prenom']), name(row['nom'])
    email = str(row['email'] or '').strip().casefold()
    phone = re.sub(r'\D', '', str(row['tel'] or ''))
    if phone.startswith('0033'):
        phone = phone[2:]
    if re.fullmatch('0[1-9][0-9]{8}', phone):
        phone = '33' + phone[1:]
    return {
        'email': digest('email', email) if '@' in email else '',
        'phone': digest('phone', phone) if 8 <= len(phone) <= 15 else '',
        'names': [digest('name', first + last), digest('name', last + first)] if first and last else [],
    }


def _request(secret, people, addresses=None):
    query = {'ts': int(time.time()), 'people': people}
    if addresses:
        query['addresses'] = addresses
    body = json.dumps(query, separators=(',', ':'), ensure_ascii=False).encode()
    headers = {'Content-Type': 'application/json',
               'X-BTS-Signature': hmac.digest(secret, SIGNING_CONTEXT + body, 'sha256').hex()}
    response = requests.post(CRM_URL, data=body, headers=headers, allow_redirects=False, timeout=(3, 7))
    if response.status_code != 200:
        raise ValueError('Lecture indisponible')
    payload = response.json()
    # Refuse an older, team-wide response even during a service rollback.
    if (not isinstance(payload, dict) or payload.get('ok') is not True
            or payload.get('host_scope') != 'aurelie'
            or payload.get('coverage') not in ('ready', 'partial', 'offline')
            or not isinstance(payload.get('results'), list) or len(payload['results']) != len(people)):
        raise ValueError('Lecture incomplète')
    return payload


def lookup(rows):
    secret = os.environ.get('BTS_CALENDLY_READ_KEY', '').strip().encode()
    if len(secret) < 32:
        raise ValueError('Connexion indisponible')
    people = [_identity(row, secret) for row in rows]
    response = _request(secret, people)
    # Le filtre Calendly par invité exige son e-mail. Pour les seuls dossiers
    # non couverts, demander une vérification par la même liaison HTTPS signée.
    if response['coverage'] == 'partial' and response.get('missing'):
        addresses = {people[pos]['email']: str(rows[pos]['email'] or '').strip().casefold()
                     for pos in response['missing'] if type(pos) is int and 0 <= pos < len(rows)}
        if addresses:
            try:
                return _request(secret, people, addresses)
            except (requests.RequestException, ValueError):
                for record in response['results']:
                    record['incomplete'] = True
    return response


def _date(value):
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return (stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def _stamp(date):
    return date.astimezone(PARIS).strftime('%d/%m/%Y · %H h %M') if date else ''


def present(result, coverage, now, detail):
    if not isinstance(result, dict) or not isinstance(result.get('events'), list):
        raise ValueError('Historique illisible')
    verify = bool(result.get('verify'))
    upcoming, history = [], []
    for event in result['events']:
        if not isinstance(event, dict):
            raise ValueError('Créneau illisible')
        start, end = _date(event.get('start')), _date(event.get('end'))
        if not start:
            verify = True
            continue
        if event.get('canceled'):
            state = 'rescheduled' if event.get('rescheduled') else 'canceled'
        elif event.get('response') in ('answered', 'no_answer'):
            state = event['response']
        elif start > now:
            state = 'upcoming'
        elif end and now < end:
            state = 'current'
        else:
            state = 'past'
        info = {'state': state, 'date': _stamp(start)}
        if detail:
            info.update(title=event.get('title') or 'Rendez-vous Calendly', host=event.get('host') or '',
                        booked=_stamp(_date(event.get('booked'))), canceled_at=_stamp(_date(event.get('canceled_at'))),
                        duration=int((end - start).total_seconds() // 60) if end and end > start else None)
        target = upcoming if state in ('upcoming', 'current') else history
        target.append((start, info))
    upcoming.sort(key=lambda pair: pair[0])
    history.sort(key=lambda pair: pair[0], reverse=True)
    if upcoming or history:
        summary = (upcoming or history)[0][1]
    else:
        if result.get('checking'):
            state = 'checking'
        elif verify:
            state = 'verify'
        elif coverage == 'offline' or result.get('incomplete'):
            state = 'unavailable'
        else:
            state = 'none'
        summary = {'state': state, 'date': ''}
    data = dict(state=summary['state'], date=summary['date'], verify=verify,
                checking=bool(result.get('checking')), incomplete=bool(result.get('incomplete')),
                count=len(upcoming) + len(history))
    if detail:
        data.update(upcoming=[item for _, item in upcoming], history=[item for _, item in history])
    return data


def register_candidate_calendly(app, db, require_admin):
    @app.post('/admin/calendly')
    def admin_candidate_calendly():
        if not require_admin() or not _equal(request.headers.get('X-CSRF-Token'), session.get('_candidate_message_csrf')):
            abort(403)
        if request.content_length and request.content_length > 40000:
            abort(413)
        body = request.get_json(silent=True)
        ids = body.get('ids') if isinstance(body, dict) else None
        if (not isinstance(ids, list) or not 1 <= len(ids) <= BATCH_SIZE
                or any(not isinstance(cid, str) or not 1 <= len(cid) <= 128 for cid in ids)
                or len(set(ids)) != len(ids)):
            abort(400)
        detail = body.get('detail') is True
        if detail and len(ids) != 1:
            abort(400)
        with closing(db()) as conn:
            rows = conn.execute('SELECT id,nom,prenom,email,tel FROM candidats WHERE bts_duplicate_of IS NULL '
                                'AND id IN (' + ','.join('?' for _ in ids) + ')', ids).fetchall()
        if not rows:
            abort(404)
        try:
            payload = lookup(rows)
            now = datetime.now(timezone.utc)
            coverage = payload['coverage']
            records = {row['id']: present(result, coverage, now, detail)
                       for row, result in zip(rows, payload['results'])}
        except (requests.RequestException, ValueError, TypeError, OverflowError) as exc:
            app.logger.warning('Lecture Calendly indisponible (%s)', type(exc).__name__)
            return jsonify(ok=False), 503, {'Cache-Control': 'private, no-store'}
        return jsonify(ok=True, rows=records, coverage=coverage,
                       checked_at=_stamp(now)), 200, {'Cache-Control': 'private, no-store'}
