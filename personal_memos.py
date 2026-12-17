"""Private, account-scoped notes, tasks and reminders for the BTS portals."""
from contextlib import closing
from datetime import datetime
import hmac
import re
import secrets
import time
from zoneinfo import ZoneInfo

from flask import abort, g, jsonify, request, session

PARIS = ZoneInfo('Europe/Paris')
CSRF = {'student': '_candidate_access_csrf', 'trainer': '_trainer_csrf', 'company': '_company_csrf'}


def schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS portal_memos(
        id TEXT PRIMARY KEY, role TEXT NOT NULL, owner_id TEXT NOT NULL,
        kind TEXT NOT NULL, body TEXT NOT NULL, color TEXT NOT NULL,
        remind_at INTEGER, done INTEGER NOT NULL DEFAULT 0,
        updated_at INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1)""")
    conn.execute("""CREATE INDEX IF NOT EXISTS portal_memos_owner
                    ON portal_memos(role,owner_id,done,remind_at)""")


def _owner(role, app, db):
    from candidate_access import get_authenticated_student
    from trainer_access import admin_trainer_preview, get_authenticated_trainer
    from company_portal import get_authenticated_company
    if not app.secret_key or app.secret_key in ('change-me', b'change-me'):
        abort(503)
    if role == 'student':
        if getattr(g, 'student_preview', None):
            abort(403)
        person = get_authenticated_student(app, db)
        return person and person['account_id']
    if role == 'trainer':
        if admin_trainer_preview():
            abort(403)
        person = get_authenticated_trainer(app, db)
    else:
        with closing(db()) as conn:
            person = get_authenticated_company(conn)
    return person and person['id']


def _fields(data, now, original=None):
    kind, body, color = (data.get(key) for key in ('kind', 'body', 'color'))
    if kind not in ('note', 'task', 'reminder') or color not in ('sun', 'mint', 'sky', 'rose'):
        raise ValueError('Choisissez un type et une couleur')
    if not isinstance(body, str) or not body.strip() or len(body) > 2000 or '\x00' in body:
        raise ValueError('Saisissez un texte de 1 à 2 000 caractères')
    raw = data.get('when', '')
    due = None
    if raw != '':
        if kind == 'note' or not isinstance(raw, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}', raw):
            raise ValueError('Vérifiez la date et l’heure du rappel')
        try:
            local = datetime.fromisoformat(raw).replace(tzinfo=PARIS)
            due = int(local.timestamp())
            paris_day = datetime.fromtimestamp(due, PARIS).strftime('%Y-%m-%dT%H:%M')
        except (ValueError, OverflowError, OSError):
            raise ValueError('Vérifiez la date et l’heure du rappel') from None
        if paris_day != raw:
            raise ValueError('Cette heure n’existe pas à Paris en raison du changement d’heure')
        # A snoozed reminder keeps its exact second if only its text/colour changes.
        if original and original['remind_at'] and original['remind_at'] // 60 == due // 60:
            due = original['remind_at']
        elif due <= now:
            raise ValueError('Choisissez une date et une heure à venir')
    elif kind == 'reminder':
        raise ValueError('Indiquez la date et l’heure du rappel')
    return kind, body.strip(), color, due


def _change(conn, owner, data, now):
    action = data.get('action')
    if action == 'create':
        fields = _fields(data, now)
        conn.execute("""INSERT INTO portal_memos
                        (id,role,owner_id,kind,body,color,remind_at,updated_at)
                        VALUES (?,?,?,?,?,?,?,?)""", (secrets.token_urlsafe(18), *owner, *fields, now))
        return
    if not isinstance(data.get('id'), str) or type(data.get('version')) is not int:
        abort(400)
    key = (*owner, data['id'])
    row = conn.execute('SELECT * FROM portal_memos WHERE role=? AND owner_id=? AND id=?', key).fetchone()
    if not row:
        abort(404)
    if row['version'] != data['version']:
        abort(409)
    if action == 'delete':
        conn.execute('DELETE FROM portal_memos WHERE role=? AND owner_id=? AND id=?', key)
        return
    if action == 'edit':
        fields = _fields(data, now, row)
        done = row['done'] if fields[0] == row['kind'] and fields[3] == row['remind_at'] else 0
    else:
        fields = (row['kind'], row['body'], row['color'], row['remind_at'])
        if action == 'check' and row['kind'] != 'note' and type(data.get('done')) is bool:
            done = int(data['done'])
        elif action == 'snooze' and row['remind_at'] and row['remind_at'] <= now and not row['done']:
            fields = (*fields[:3], now + 600)
            done = 0
        else:
            abort(400)
    conn.execute("""UPDATE portal_memos SET kind=?,body=?,color=?,remind_at=?,done=?,
                    updated_at=?,version=version+1 WHERE role=? AND owner_id=? AND id=?""",
                 (*fields, done, now, *key))


def _state(conn, owner, now, alerts_only):
    # Other pages only need the next timer and a badge, never the text of notes.
    if alerts_only:
        rows = conn.execute("""SELECT id,remind_at,done FROM portal_memos
            WHERE role=? AND owner_id=? AND done=0 AND remind_at IS NOT NULL ORDER BY remind_at,id""", owner)
    else:
        rows = conn.execute("""SELECT id,kind,body,color,remind_at,done,version FROM portal_memos
            WHERE role=? AND owner_id=? ORDER BY done,remind_at IS NULL,remind_at,updated_at DESC,rowid DESC""", owner)
    result = dict(now=now, due=0, latest='', upcoming=None)
    if not alerts_only:
        result['items'] = []
    for row in rows:
        at = row['remind_at']
        if at and not row['done']:
            if at <= now:
                result['due'] += 1
                result['latest'] = f"{row['id']}-{at}"
            elif not result['upcoming']:
                result['upcoming'] = at
        if not alerts_only:
            when = datetime.fromtimestamp(at, PARIS).strftime('%Y-%m-%dT%H:%M') if at else ''
            result['items'].append(dict(row, when=when, done=bool(row['done'])))
    return result


def register(app, db):
    @app.route('/espace/pense-betes', defaults={'role': 'student'}, methods=['GET', 'POST'])
    @app.route('/formateur/pense-betes', defaults={'role': 'trainer'}, methods=['GET', 'POST'])
    @app.route('/entreprise/pense-betes', defaults={'role': 'company'}, methods=['GET', 'POST'])
    def personal_memos(role):
        identity = _owner(role, app, db)
        if not identity:
            abort(403)
        owner = (role, identity)
        write = request.method == 'POST'
        if request.args and (write or list(request.args.lists()) != [('alerts', ['1'])]):
            abort(400)
        # A dashboard left open during an account switch must not load the
        # next user's notes into the previous user's page.
        if write or 'X-CSRF-Token' in request.headers:
            csrf = session.get(CSRF[role])
            if not csrf or not hmac.compare_digest(csrf.encode(), request.headers.get('X-CSRF-Token','').encode()):
                abort(403)
        if write:
            if not request.is_json or (request.content_length or 0) > 32768:
                abort(400)
            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                abort(400)
        with closing(db()) as conn, conn:
            # Also initialise databases created before the feature, including isolated test profiles.
            schema(conn)
            if write:
                conn.execute('BEGIN IMMEDIATE')
            now = int(time.time())
            if write:
                try:
                    _change(conn, owner, data, now)
                except ValueError as error:
                    return jsonify(message=str(error)), 400
            result = _state(conn, owner, now, bool(request.args))
        response = jsonify(result)
        response.headers.update({'Cache-Control': 'private, no-store', 'X-Content-Type-Options':'nosniff'})
        response.vary.add('Cookie')
        return response
