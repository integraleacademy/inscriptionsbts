"""Opt-in student course reminders. A push contains no payload or identity."""
from base64 import urlsafe_b64encode
from contextlib import closing
from datetime import datetime, time as wall_time, timedelta
from functools import lru_cache
import hashlib
import hmac
from io import BytesIO
import json
import os
from pathlib import Path
import re
from threading import Lock, Thread
import time
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils
from flask import abort, jsonify, request, session, send_file
from PIL import Image
import requests

from planning import _has_table
from planning_portal import STUDENT_STATUSES, _now_paris, PARIS
from student_hub import authenticated

HOME = '/espace/mon-dossier'
PUSH_ENDPOINT = re.compile(
    r'https://(?:fcm\.googleapis\.com/(?:fcm/send|wp)/|'
    r'updates\.push\.services\.mozilla\.com/wpush/v[12]/|'
    r'web\.push\.apple\.com/|[a-z0-9-]+\.notify\.windows\.com/)[a-zA-Z0-9._~:/?&=%+-]{16,1900}'
)


def encode(value):
    return urlsafe_b64encode(value).decode('ascii').rstrip('=')


def signing_key(app):
    # Domain separate from session signing. A secret rotation invalidates old devices.
    secret = app.secret_key
    if not secret or secret in ('change-me',b'change-me'):
        return None
    if isinstance(secret,str):
        secret = secret.encode()
    seed = hmac.digest(secret, b'integrale-academy/student-course-webpush/v1', 'sha256')
    return ec.derive_private_key(int.from_bytes(seed,'big'), ec.SECP256R1())


def public_key(key):
    return encode(key.public_key().public_bytes(serialization.Encoding.X962,
                                               serialization.PublicFormat.UncompressedPoint))


def deliver(endpoint, key, ttl):
    """RFC 8292 VAPID, empty body. No student, course, link or timetable goes to the provider."""
    if not PUSH_ENDPOINT.fullmatch(endpoint):
        return 410
    claims = dict(aud='https://'+urlsplit(endpoint).netloc, exp=int(time.time())+3600,
                  sub='mailto:ecole@integraleacademy.com')
    unsigned = encode(b'{"typ":"JWT","alg":"ES256"}')+'.'+encode(json.dumps(claims).encode())
    signature = key.sign(unsigned.encode(), ec.ECDSA(hashes.SHA256()))
    r,s = utils.decode_dss_signature(signature)
    token = unsigned+'.'+encode(r.to_bytes(32,'big')+s.to_bytes(32,'big'))
    headers = {'Authorization':f'vapid t={token}, k={public_key(key)}','TTL':str(ttl),'Urgency':'high'}
    return requests.post(endpoint, data=b'', headers=headers, allow_redirects=False, timeout=(3,5)).status_code


def schema(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS student_push_devices(
        token TEXT PRIMARY KEY, endpoint TEXT NOT NULL, account_id TEXT NOT NULL,
        cid TEXT NOT NULL, version INTEGER NOT NULL, public_key TEXT NOT NULL,
        expires INTEGER NOT NULL, last_course TEXT DEFAULT '', retry_after INTEGER DEFAULT 0)''')


def reminders(db, key, now):
    """Claim each device/start once across workers. Never hold the database during I/O."""
    end = now + timedelta(minutes=10)
    epoch = int(now.timestamp())
    with closing(db()) as conn:
        if not _has_table(conn,'student_push_devices') or not conn.execute(
                'SELECT 1 FROM student_push_devices LIMIT 1').fetchone():
            return
        stale = '''DELETE FROM student_push_devices WHERE expires<=? OR public_key<>? OR NOT EXISTS (
            SELECT 1 FROM student_accounts a JOIN student_account_members m ON a.id=m.account_id
            JOIN candidats c ON c.id=m.candidate_id WHERE a.id=student_push_devices.account_id
            AND a.version=student_push_devices.version AND a.must_change=0 AND c.id=student_push_devices.cid
            AND lower(trim(c.statut)) IN (?,?,?))'''
        if now.minute%15==0:
            conn.execute(stale,(epoch,public_key(key),*STUDENT_STATUSES))
            conn.commit()
        rows = conn.execute('''SELECT DISTINCT d.token,d.endpoint,d.cid,d.version,c.date,c.start_min
            FROM student_push_devices d JOIN student_account_members m
                ON m.account_id=d.account_id AND m.candidate_id=d.cid
            JOIN student_accounts a ON a.id=d.account_id AND a.version=d.version AND a.must_change=0
            JOIN candidats s ON s.id=d.cid JOIN student_promotions sp ON sp.candidate_id=s.id
            JOIN promotions p ON p.id=sp.promotion_id AND p.active=1 AND p.bts=upper(trim(s.bts))
                AND p.rentree_annee=coalesce(s.rentree_annee,2026)
            JOIN planning_course_groups g ON g.promotion_id=p.id
            JOIN planning_courses c ON c.id=g.course_id AND c.kind='course'
            WHERE lower(trim(s.statut)) IN (?,?,?) AND d.expires>? AND d.public_key=?
              AND (c.date,c.start_min)>(?,?) AND (c.date,c.start_min)<=(?,?)
              AND d.retry_after<=? ORDER BY c.date,c.start_min''',
            (*STUDENT_STATUSES,epoch,public_key(key),now.date().isoformat(),now.hour*60+now.minute,
             end.date().isoformat(),end.hour*60+end.minute,epoch)).fetchall()
        for row in rows:
            slot = f"{row['date']}-{row['start_min']}"
            at = datetime.combine(datetime.fromisoformat(row['date']).date(),wall_time.min,PARIS)
            ttl = int((at+timedelta(minutes=row['start_min'])-now).total_seconds())
            if ttl<=0:
                continue
            device = (row['token'],row['cid'],row['version'])
            changed = conn.execute('''UPDATE student_push_devices SET last_course=? WHERE token=? AND cid=?
                     AND version=? AND last_course<>? AND retry_after<=?''',(slot,*device,slot,epoch))
            conn.commit()
            if not changed.rowcount:
                continue
            try:
                status = deliver(row['endpoint'],key,min(ttl,600))
            except requests.RequestException:
                status = 503
            if status in (404,410):
                conn.execute('DELETE FROM student_push_devices WHERE token=? AND cid=? AND version=?',device)
            elif status==429 or status>=500:
                conn.execute("""UPDATE student_push_devices SET retry_after=?, last_course=''
                    WHERE token=? AND cid=? AND version=? AND last_course=?""",(epoch+120,*device,slot))
            conn.commit()


@lru_cache(maxsize=2)
def logo(folder, size):
    with Image.open(Path(folder)/'academy-favicon.png') as image:
        output = BytesIO()
        image.resize((size,size),Image.Resampling.LANCZOS).save(output,format='PNG')
        return output.getvalue()


def register_student_pwa(app, db):
    @app.get('/espace/academy.webmanifest')
    def student_manifest():
        response = jsonify(name='Intégrale Academy · Espace étudiant',short_name='Intégrale',
            id=HOME,start_url=HOME,scope='/espace/',lang='fr',display='standalone',
            theme_color='#1f354f',background_color='#f4f6f9',
            icons=[dict(src=f'/espace/icone-{n}.png',sizes=f'{n}x{n}',type='image/png') for n in (192,512)])
        response.mimetype = 'application/manifest+json'
        return response

    @app.get('/espace/icone-<int:size>.png')
    def student_icon(size):
        if size not in (192,512):
            abort(404)
        return send_file(BytesIO(logo(app.static_folder,size)),mimetype='image/png',max_age=86400)

    @app.get('/espace/campus-sw.js')
    def student_worker():
        return send_file(Path(app.static_folder)/'js/campus-sw.js',mimetype='application/javascript',max_age=0)

    lock = Lock()
    worker = None
    def run():
        while True:
            try:
                key = signing_key(app)
                if key:
                    reminders(db,key,_now_paris())
            except Exception:
                # Do not log capability URLs, which may be part of a network exception.
                app.logger.warning("Rappels étudiants temporairement indisponibles")
            time.sleep(45)

    def start():
        nonlocal worker
        if app.testing or os.getenv('STUDENT_PUSH_DISABLED')=='1':
            return
        with lock:
            if not worker or not worker.is_alive():
                worker = Thread(target=run,name='course-reminders',daemon=True)
                worker.start()

    app.extensions['student_push_start'] = start

    @app.after_request
    def forget_device(response):
        if request.endpoint=='student_logout' and response.status_code in (302,303):
            token = session.pop('_campus_push',None)
            if token:
                with closing(db()) as conn:
                    if _has_table(conn,'student_push_devices'):
                        conn.execute('DELETE FROM student_push_devices WHERE token=?',(token,))
                        conn.commit()
        return response

    @app.route('/espace/tableau/rappels',methods=['GET','POST'])
    def student_reminders():
        identity = authenticated(app,db)
        key = signing_key(app)
        if not key:
            abort(503)
        public = public_key(key)
        if request.method=='GET':
            return jsonify(publicKey=public,active=False)
        data = request.get_json(silent=True)
        if not isinstance(data,dict) or set(data)!={'endpoint','action'}:
            abort(400)
        endpoint, action = data['endpoint'], data['action']
        if (not isinstance(endpoint,str) or not PUSH_ENDPOINT.fullmatch(endpoint)
                or action not in ('status','subscribe','remove')):
            abort(400)
        token = hashlib.sha256(endpoint.encode()).hexdigest()
        account = (identity['account_id'],identity['candidate_id'],identity['version'])
        now = int(time.time())
        with closing(db()) as conn:
            conn.execute('BEGIN IMMEDIATE')
            schema(conn)
            if action=='subscribe':
                count = conn.execute('''SELECT COUNT(*) FROM student_push_devices
                    WHERE account_id=? AND token<>? AND expires>?''',(account[0],token,now)).fetchone()[0]
                if count>=5:
                    abort(429)
                conn.execute('''INSERT INTO student_push_devices(token,endpoint,account_id,cid,version,public_key,expires)
                    VALUES(?,?,?,?,?,?,?) ON CONFLICT(token) DO UPDATE SET account_id=excluded.account_id,
                    cid=excluded.cid,version=excluded.version,public_key=excluded.public_key,expires=excluded.expires''',
                    (token,endpoint,*account,public,now+365*86400))
            elif action=='remove':
                conn.execute('DELETE FROM student_push_devices WHERE token=? AND account_id=?',(token,account[0]))
            active = bool(conn.execute('''SELECT 1 FROM student_push_devices WHERE token=? AND account_id=?
                AND cid=? AND version=? AND public_key=? AND expires>?''',(token,*account,public,now)).fetchone())
            conn.commit()
        if active:
            session['_campus_push'] = token
            start()
        elif session.get('_campus_push')==token:
            session.pop('_campus_push',None)
        return jsonify(publicKey=public,active=active)
