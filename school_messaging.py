"""Previewed school communications with frozen recipients and durable delivery claims."""
from person_names import person_name
from contextlib import closing
import json
import secrets
import time

from flask import abort, jsonify, render_template, request, session
from lxml import html as html_parser

from branded_email import FORM_MARKER, render_branded_email
from school_email import BTS_MARKER, SENDERS, LAYOUTS, DEFAULT_ACCENT, message_paragraphs, school_message_content
from candidate_messages import _equal, _recipient
from campus_admin import ENROLLED, csrf
from promotions import list_promotions
from training_programs import is_bts_program


def schema(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS school_messages(
        id TEXT PRIMARY KEY,channel TEXT NOT NULL,subject TEXT NOT NULL,body TEXT NOT NULL,
        html TEXT NOT NULL,created_at REAL NOT NULL,started_at REAL,owner TEXT NOT NULL,
        sender_json TEXT NOT NULL DEFAULT '{}')''')
    conn.execute('''CREATE TABLE IF NOT EXISTS school_message_recipients(
        message_id TEXT NOT NULL,recipient TEXT NOT NULL,name TEXT NOT NULL,kind TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',provider_id TEXT,updated_at REAL NOT NULL,mode TEXT NOT NULL DEFAULT '',
        PRIMARY KEY(message_id,recipient))''')
    if 'candidate_id' not in {r[1] for r in conn.execute('PRAGMA table_info(school_message_recipients)')}:
        conn.execute('ALTER TABLE school_message_recipients ADD COLUMN candidate_id TEXT')
    if 'mode' not in {r[1] for r in conn.execute('PRAGMA table_info(school_message_recipients)')}:
        conn.execute("ALTER TABLE school_message_recipients ADD COLUMN mode TEXT NOT NULL DEFAULT ''")
    if 'sender_json' not in {r[1] for r in conn.execute('PRAGMA table_info(school_messages)')}:
        conn.execute("ALTER TABLE school_messages ADD COLUMN sender_json TEXT NOT NULL DEFAULT '{}'")
    conn.commit()


def audience(conn, data):
    if not isinstance(data,dict): raise ValueError('Requête invalide.')
    channel = data.get('channel','email')
    if channel not in ('email','sms'): raise ValueError('Choisissez un e-mail ou un SMS.')
    groups=data.get('groups',[])
    promotions=data.get('promotions',[])
    if not isinstance(groups,list) or not groups or any(g not in ('students','trainers','companies') for g in groups):
        raise ValueError('Choisissez au moins un groupe de destinataires.')
    if not isinstance(promotions,list) or len(promotions)>500 or not all(isinstance(p,str) for p in promotions):
        raise ValueError('Vérifiez les promotions choisies.')
    mode=data.get('mode','')
    if mode not in ('','presentiel','distanciel'): raise ValueError('Choisissez une modalité valide.')
    tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    people=[]
    if 'students' in groups:
        for r in conn.execute('''SELECT c.id,c.prenom,c.nom,c.email,c.tel,c.mode,c.bts,s.promotion_id FROM candidats c
            LEFT JOIN student_promotions s ON s.candidate_id=c.id WHERE c.statut IN (?,?) ORDER BY c.nom,c.prenom''',ENROLLED):
            if promotions and r['promotion_id'] not in promotions: continue
            if mode and r['mode']!=mode: continue
            people.append(dict(r,kind='Étudiant',name=person_name(r['nom'],r['prenom'])))
    if 'trainers' in groups and 'trainers' in tables:
        phones={r['trainer_id']:r['phone'] for r in conn.execute('SELECT * FROM teaching_contacts')} if 'teaching_contacts' in tables else {}
        for r in conn.execute('SELECT id,nom,prenom,email FROM trainers WHERE active=1 ORDER BY nom,prenom'):
            people.append(dict(r,tel=phones.get(r['id'],''),kind='Formateur',name=person_name(r['nom'],r['prenom'])))
    if 'companies' in groups and 'companies' in tables:
        people += [dict(r,tel=r['phone'],kind='Entreprise') for r in conn.execute('SELECT name,email,phone FROM companies ORDER BY name')]
    recipients, invalid, duplicate = {}, [], 0
    for person in people:
        try: contact=_recipient(person,channel)
        except ValueError:
            invalid.append(dict(name=person['name'],kind=person['kind']))
            continue
        normalized=contact.casefold() if channel=='email' else contact
        bts = person['kind'] == 'Étudiant' and is_bts_program(person.get('bts'))
        if normalized in recipients:
            if bts:
                recipients[normalized]['bts'] = True
            duplicate+=1
            continue
        recipients[normalized]=dict(recipient=contact,bts=bts,name=person['name'],kind=person['kind'],mode=person.get('mode',''),candidate_id=person['id'] if person['kind']=='Étudiant' else None)
    return list(recipients.values()),invalid,duplicate


def pending_bts(conn, message_id):
    courses = conn.execute("""SELECT DISTINCT c.bts FROM school_message_recipients r
        LEFT JOIN candidats c ON c.id = r.candidate_id OR (r.candidate_id IS NULL AND lower(c.email) = lower(r.recipient))
        WHERE r.message_id=? AND r.kind='Étudiant' AND r.status='pending'""", (message_id,))
    return any(is_bts_program(row['bts']) for row in courses)


def needs_new_preview(conn, message):
    if message['channel'] != 'email' or BTS_MARKER in message['html']:
        return False
    if FORM_MARKER in message['html']:
        return pending_bts(conn, message['id'])
    return conn.execute("SELECT 1 FROM school_message_recipients WHERE message_id=? AND status='pending' LIMIT 1",
                        (message['id'],)).fetchone() is not None


def renew_preview(conn, message):
    """Delivered copies keep their original HTML. Move only unclaimed recipients."""
    sender = json.loads(message['sender_json'])
    data = dict(subject=message['subject'], body=message['body'], accent_title='', sender_id=sender.get('id', 'clement'))
    if message['html'].strip():
        doc = html_parser.document_fromstring(message['html'])
        accents = doc.find_class('email-accent') or doc.find_class('cover-caption')
        if accents:
            data['accent_title'] = accents[0].text_content().strip()
        headers = doc.find_class('email-hero')
        if doc.find_class('email-title') and headers and headers[0].find('.//h1') is None:
            data['layout'] = 'letter'
        # Both former layouts kept the optional button in the message body.
        blocks = doc.find_class('email-message') or doc.xpath('//td[@class="inset"][p and table]')
        for block in blocks:
            button = block.find('.//a[@href]')
            if button is not None:
                data.update(action_url=button.get('href'), action_label=button.text_content().rstrip(' →'))
                break
    bts = pending_bts(conn, message['id'])
    if sender or bts:
        revised = school_message_content(data, bts=bts)
    else:
        # Very early previews used the school mailbox and had no individual sender.
        html = render_branded_email(data['subject'], message_paragraphs(data['body']),
                                    accent_title=data['accent_title'], action_url=data.get('action_url'),
                                    action_label=data.get('action_label'))
        revised = dict(subject=data['subject'], body=data['body'], html=html, sender={})
    mid = secrets.token_urlsafe(24)
    conn.execute("""INSERT INTO school_messages(id,channel,subject,body,html,created_at,owner,sender_json)
                    VALUES(?,'email',?,?,?,?,?,?)""", (mid, revised['subject'], revised['body'], revised['html'],
                    time.time(), message['owner'], json.dumps(revised['sender'])))
    conn.execute("UPDATE school_message_recipients SET message_id=? WHERE message_id=? AND status='pending'", (mid, message['id']))
    return mid


def register_school_messaging(app, db_connect, require_admin, send_mail, send_sms):
    def guard(write=False):
        if not require_admin(): abort(403)
        if write and not _equal(request.headers.get('X-CSRF-Token'),session.get('_campus_csrf')):
            abort(400,'La page a expiré. Rechargez-la.')

    def state(conn, mid):
        row=conn.execute('SELECT * FROM school_messages WHERE id=?',(mid,)).fetchone()
        if not row: abort(404)
        recipients=[dict(r) for r in conn.execute('SELECT recipient,name,kind,status,updated_at,mode FROM school_message_recipients WHERE message_id=? ORDER BY name',(mid,))]
        counts={name:sum(r['status']==name for r in recipients) for name in ('pending','sending','sent','failed')}
        return dict(id=mid,channel=row['channel'],subject=row['subject'],body=row['body'],html=row['html'],
                    sender=json.loads(row['sender_json']),
                    started=bool(row['started_at']),recipients=recipients,counts=counts,total=len(recipients),
                    can_send=_equal(row['owner'],csrf()) and (bool(row['started_at']) or time.time()-row['created_at']<900),
                    refresh_preview=bool(counts['pending']) and needs_new_preview(conn, row), done=not counts['pending'])

    @app.get('/admin/messagerie')
    def admin_school_messages():
        guard()
        with closing(db_connect()) as conn:
            schema(conn)
            promotions=list_promotions(conn,active_only=True)
            bts_audiences = [dict(promotion=r['promotion_id'], mode=r['mode']) for r in conn.execute(
                '''SELECT DISTINCT s.promotion_id, c.mode, c.bts FROM candidats c
                   LEFT JOIN student_promotions s ON s.candidate_id=c.id WHERE c.statut IN (?, ?)''', ENROLLED)
                if is_bts_program(r['bts'])]
            history=[dict(r) for r in conn.execute('''SELECT m.id,m.subject,m.channel,m.created_at,m.started_at,
                COUNT(r.recipient) AS total,SUM(r.status='sent') AS sent,SUM(r.status='failed') AS failed,
                SUM(r.status='pending') AS pending,SUM(r.status='sending') AS sending
                FROM school_messages m JOIN school_message_recipients r ON r.message_id=m.id
                GROUP BY m.id ORDER BY m.created_at DESC LIMIT 30''')]
        return render_template('school_messages.html',title='Messagerie · Intégrale Academy',
                               promotions=promotions,history=history,senders=SENDERS.values(),layouts=LAYOUTS,
                               default_accent=DEFAULT_ACCENT,bts_audiences=bts_audiences)

    @app.post('/admin/messagerie/destinataires')
    def school_message_audience():
        guard(True)
        try:
            with closing(db_connect()) as conn:
                list_promotions(conn)
                recipients,invalid,duplicate=audience(conn,request.get_json(silent=True) or {})
            return jsonify(ok=True,recipients=recipients,invalid=invalid,duplicate=duplicate)
        except ValueError as error: return jsonify(ok=False,error=str(error)),400

    @app.post('/admin/messagerie/apercu')
    def school_message_preview():
        guard(True)
        data=request.get_json(silent=True) or {}
        try:
            with closing(db_connect()) as conn:
                schema(conn)
                list_promotions(conn)
                recipients,invalid,duplicate=audience(conn,data)
                if not recipients: raise ValueError('Aucun destinataire joignable dans cette sélection.')
                message=school_message_content(data, bts=any(r['bts'] for r in recipients))
                mid,now=secrets.token_urlsafe(24),time.time()
                conn.execute('INSERT INTO school_messages(id,channel,subject,body,html,created_at,owner,sender_json) VALUES(?,?,?,?,?,?,?,?)',
                             (mid,message['channel'],message['subject'],message['body'],message['html'],now,csrf(),json.dumps(message['sender'])))
                conn.executemany('INSERT INTO school_message_recipients(message_id,recipient,name,kind,updated_at,mode,candidate_id) VALUES(?,?,?,?,?,?,?)',
                                 [(mid,p['recipient'],p['name'],p['kind'],now,p.get('mode',''),p['candidate_id']) for p in recipients])
                conn.commit()
                snapshot=state(conn,mid)
            return jsonify(ok=True,**snapshot,invalid=invalid,duplicate=duplicate)
        except ValueError as error: return jsonify(ok=False,error=str(error)),400

    @app.post('/admin/messagerie/assistant')
    def school_message_assistant():
        guard(True)
        data = request.get_json(silent=True)
        try:
            with closing(db_connect()) as conn:
                list_promotions(conn)
                recipients, _, _ = audience(conn, data)
            if not recipients:
                raise ValueError('Choisissez des destinataires joignables pour rédiger le message.')
            # The model needs the audience type, never the address book itself.
            context = dict(type='groupe', destinataires=sorted({r['kind'] for r in recipients}),
                           nombre=len(recipients), modalite=data.get('mode', ''))
        except ValueError as error:
            return jsonify(ok=False, error=str(error)), 400
        from message_assistant import draft_response
        return draft_response(app, db_connect, data, context, bts=any(r['bts'] for r in recipients))

    @app.get('/admin/messagerie/<mid>')
    def school_message_state(mid):
        guard()
        with closing(db_connect()) as conn:
            schema(conn)
            return jsonify(ok=True,**state(conn,mid))

    @app.post('/admin/messagerie/<mid>/envoyer')
    def school_message_send(mid):
        guard(True)
        with closing(db_connect()) as conn:
            schema(conn)
            conn.execute('BEGIN IMMEDIATE')
            message=conn.execute('SELECT * FROM school_messages WHERE id=?',(mid,)).fetchone()
            if not message: abort(404)
            if not _equal(message['owner'],csrf()): abort(403)
            if not message['started_at']:
                if time.time()-message['created_at']>=900:
                    return jsonify(ok=False,error='L’aperçu a expiré. Prévisualisez à nouveau.'),400
                if (request.get_json(silent=True) or {}).get('confirm') is not True:
                    return jsonify(ok=False,error='Confirmez l’envoi après avoir relu l’aperçu.'),400
            if needs_new_preview(conn, message):
                new_id = renew_preview(conn, message)
                conn.commit()
                return jsonify(ok=True, requires_confirmation=True, **state(conn, new_id))
            if not message['started_at']:
                conn.execute('UPDATE school_messages SET started_at=? WHERE id=?',(time.time(),mid))
            recipient=conn.execute("SELECT * FROM school_message_recipients WHERE message_id=? AND status='pending' ORDER BY name LIMIT 1",(mid,)).fetchone()
            if not recipient:
                conn.commit()
                return jsonify(ok=True,**state(conn,mid))
            conn.execute("UPDATE school_message_recipients SET status='sending',updated_at=? WHERE message_id=? AND recipient=?",(time.time(),mid,recipient['recipient']))
            conn.commit()
        provider=None
        try:
            if message['channel']=='email':
                sender=json.loads(message['sender_json'])
                # Send the identity frozen with the preview, never a new client value.
                # Historical previews retain the school's original sender.
                options=dict(sender_email=sender['email'],sender_name=sender['name']+' · Intégrale Academy',
                             reply_to=sender['email']) if sender else {}
                provider=send_mail(recipient['recipient'],message['subject'],message['html'],**options)
            else:
                provider=send_sms(recipient['recipient'],message['body'])
        except Exception:
            app.logger.warning('School message delivery unconfirmed; no automatic retry (%s)',message['channel'])
        with closing(db_connect()) as conn:
            conn.execute('UPDATE school_message_recipients SET status=?,provider_id=?,updated_at=? WHERE message_id=? AND recipient=?',
                         ('sent' if provider else 'failed',str(provider) if provider else None,time.time(),mid,recipient['recipient']))
            conn.commit()
            return jsonify(ok=True,**state(conn,mid))

    @app.after_request
    def private_messages(response):
        if request.path.startswith('/admin/messagerie'):
            response.headers['Cache-Control']='private, no-store'
        return response
