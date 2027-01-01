"""The three dashboards use only the authenticated person's grants and evidence."""
from datetime import datetime, timedelta, date
from io import BytesIO
import json
from types import SimpleNamespace

from bs4 import BeautifulSoup
from PIL import Image
import pytest

import candidate_calendly
import planning_portal as pp
import portal_roles
import student_hub
import student_pwa
import teaching
import company_portal
from test_admissions_2027 import application, auth, client
from test_student_calendar import assigned, documents
from test_company_portal import env, logged
from test_trainer_home_photos import trainer_home, campus
from trainer_access import _schema as trainer_schema

NOW = datetime(2027,1,16,8,55,tzinfo=pp.PARIS)
HOME = '/espace/mon-dossier'
NEWS = '/espace/tableau/alertes'
PUSH = '/espace/tableau/rappels'
IOS = '/application/ios/student/accueil'
DEVICE = 'https://web.push.apple.com/Qm9uam91ci1maWN0aWYtc2V1bGVtZW50'


@pytest.fixture
def hub(assigned, monkeypatch):
    monkeypatch.setattr(pp,'_now_paris',lambda:NOW)
    monkeypatch.setattr('student_workspace.today',lambda:NOW.date())
    monkeypatch.setattr(application.app,'secret_key','test-only-replaced-session')
    monkeypatch.setenv('STUDENT_PUSH_DISABLED','1')
    with assigned.session_transaction() as state:
        state['_student_auth'] = dict(account_id='alice',candidate_id='alice',version=1,expires_at=4000000000)
        state['_candidate_access_csrf'] = 'hub-csrf'
    with application.db() as conn:
        trainer_schema(conn)
        teaching.schema(conn)
        conn.execute("INSERT INTO trainers(id,nom,prenom,email,created_at,updated_at) VALUES('t1','PROF','Alex','prof@example.test','now','now')")
        conn.execute("INSERT INTO planning_subjects VALUES('s1','alice','Anglais','t1','#123456',20)")
        conn.execute("UPDATE candidats SET mode='distanciel' WHERE id='alice'")
        conn.execute("INSERT INTO planning_subject_catalog(id,name,name_key,color) VALUES('english','Anglais','anglaisfixture','#123456')")
        conn.execute("INSERT INTO planning_subject_catalog_links VALUES('s1','english')")
        for cid,day,title in [('before',14,'Préparation examen'),('unverified',15,'Cours'),('now',16,'Anglais'),('later',17,'Examen blanc')]:
            conn.execute("""INSERT INTO planning_courses(id,promotion_id,subject_id,trainer_id,date,start_min,end_min,title,created_at,updated_at,zoom_url)
                    VALUES(?,'alice','s1','t1',?,540,660,?,'now','now','https://school.zoom.us/j/123')""",
                    (cid,f'2027-01-{day}',title))
            conn.execute("INSERT INTO planning_course_groups VALUES(?,'alice','s1')",(cid,))
        conn.execute("INSERT INTO teaching_rollcalls VALUES('before',1,'2027-01-14','now','t1')")
        conn.execute("INSERT INTO teaching_attendance VALUES('before','alice','late',15,NULL,NULL)")
        conn.execute("INSERT INTO teaching_attendance VALUES('unverified','alice','present',0,NULL,NULL)")
        conn.execute("INSERT INTO student_attendance VALUES('late','alice','2027-01-14',540,555,'late','pending',1,0,'2027-01-14','2027-01-14')")
        conn.execute("INSERT INTO student_attendance VALUES('a','alice','2027-01-14',550,560,'absence','pending',1,0,'2027-01-14','2027-01-14')")
        conn.execute("INSERT INTO student_attendance VALUES('other','bob','2027-01-14',540,555,'absence','pending',1,0,'now','now')")
        for hid,group,score,scale,weight,published in [
            ('anglais','alice',8,10,3,1),('oral','alice',12,20,1,1),
            ('brouillon','alice',0,10,1,0),('secret','bob',0,20,1,1),('dissertation','alice',None,20,1,1)]:
            conn.execute("""INSERT INTO teaching_homework(id,course_id,title,instructions,due_date,scale,coefficient,
                    published,created_at,updated_at,trainer_id,scope_migrated,evaluation_date)
                    VALUES(?,'',?,'','2027-01-18',?,?,?,'2027-01-14','2027-01-14','t1',1,'2027-01-14')""",
                    (hid,hid,scale,weight,published))
            conn.execute("INSERT INTO teaching_homework_groups VALUES(?,?,'english')",(hid,group))
            if score is not None:
                conn.execute("INSERT INTO teaching_grades VALUES(?,'alice',?,'graded','','2027-01-14')",(hid,score))
    return assigned


def post(c,path,**data):
    return c.post(path,json=data,headers={'X-CSRF-Token':'hub-csrf'})


def test_ios_home_uses_the_portal_identity_and_published_work(hub, monkeypatch):
    response = hub.get(IOS)
    assert response.status_code == 200
    assert response.headers['Cache-Control'] == 'private, no-store'
    assert 'Cookie' in response.headers['Vary']
    assert response.json['firstName'] == 'Alice' and response.json['program'] == 'BTS MOS'
    assert response.json['tasks'] == hub.get(NEWS).json['tasks']
    assert not any(word in response.text for word in ('secret', 'brouillon', 'other', 'example.test', 'slug_public'))
    course = response.json['nextLesson']
    assert (course['subject'], course['live'], course['start']) == ('Anglais', False, '09:00')
    assert course['zoom'] == 'https://school.zoom.us/j/123'
    assert not hub.get('/application/ios/student/semaine').json['message']
    with application.db() as conn:
        conn.execute("UPDATE candidats SET mode='presentiel' WHERE id='alice'")
    monkeypatch.setattr(pp, '_now_paris', lambda: NOW.replace(hour=9))
    current = hub.get(IOS).json['nextLesson']
    assert current['live'] and not current['zoom']
    monkeypatch.setattr(pp, '_now_paris', lambda: NOW.replace(hour=11, minute=0))
    assert hub.get(IOS).json['nextLesson']['title'] == 'Examen blanc'
    monkeypatch.setattr(pp, '_now_paris', lambda: NOW.replace(day=18))
    assert hub.get(IOS).json['nextLesson'] is None


def test_ios_can_refresh_while_a_course_edit_is_uncommitted(hub):
    with application.db() as writer:
        writer.execute("UPDATE planning_courses SET title='En cours de modification' WHERE id='now'")
        try:
            assert hub.get(IOS).json['nextLesson']['title'] == 'Anglais'
            week = hub.get('/application/ios/student/semaine')
            assert week.status_code == 200 and 'En cours de modification' not in week.text
        finally:
            writer.rollback()


def test_ios_rejects_overrides_previews_and_invalid_sessions(hub):
    anon = application.app.test_client()
    auth(anon)
    assert anon.get(IOS).status_code == 401
    assert anon.get('/consultation-etudiant/alice' + IOS).status_code == 404
    assert hub.post(IOS).status_code == 405
    assert hub.get(IOS + '?candidate_id=bob').status_code == 400
    with application.db() as conn:
        conn.execute("UPDATE student_accounts SET must_change=1 WHERE id='alice'")
    assert hub.get(IOS).status_code == 401
    with application.db() as conn:
        conn.execute("UPDATE student_accounts SET must_change=0 WHERE id='alice'")
        conn.execute("UPDATE candidats SET statut='annulee' WHERE id='alice'")
    assert hub.get(IOS).status_code == 403
    with application.db() as conn:
        conn.execute("UPDATE student_accounts SET version=2 WHERE id='alice'")
    assert hub.get(IOS).status_code == 401


def test_app_store_download_only_when_published_and_outside_ios(hub, monkeypatch):
    anon = application.app.test_client()
    monkeypatch.delenv('CAMPUS_TESTFLIGHT_CODE', raising=False)
    monkeypatch.setenv('CAMPUS_APP_STORE_ID', 'invalid-id')
    assert 'en préparation' in anon.get('/application').text
    assert 'apps.apple.com' not in anon.get('/espace/connexion').text
    monkeypatch.setenv('CAMPUS_APP_STORE_ID', '1234567890')
    link = 'https://apps.apple.com/fr/app/id1234567890'
    login = anon.get('/espace/connexion').text
    assert link in login and 'app-id=1234567890' in login
    assert link in hub.get(HOME, follow_redirects=True).text
    native = {'User-Agent': 'Mozilla/5.0 (iPhone) IntegraleCampus/1.0'}
    assert link not in anon.get('/espace/connexion', headers=native).text
    page = BeautifulSoup(hub.get(HOME, headers=native, follow_redirects=True).text, 'html.parser')
    assert link not in str(page) and page.select_one('[data-install][hidden]')
    assert page.select_one('[data-hub][data-csrf]')


def test_overview_excludes_drafts_and_unverified_hours(hub):
    page = BeautifulSoup(hub.get(HOME,follow_redirects=True).text,'html.parser')
    assert len(page.select('[data-day]'))==7
    assert page.select_one('[data-panel]:not([hidden]) [data-zoom]')['href']=='https://school.zoom.us/j/123'
    stats = [el.get_text(strip=True) for el in page.select('.ia-stats strong')]
    assert stats[:3]==['83,3 %','15 / 20','1 h 40']
    assert 'J−1' in page.get_text()
    assert len(page.select('[data-todo] a'))==3
    assert page.select_one('.ia-adviser [data-book]')['href'].endswith('/aurelie-integraleacademy/bts')
    assert 'secret' not in page.select_one('.ia-home').get_text()
    assert 'brouillon' not in page.select_one('.ia-home').get_text()
    response = hub.get(NEWS)
    assert 'no-store' in response.headers['Cache-Control']
    assert 'secret' not in response.text and 'other' not in response.text
    marks=[a for a in response.json['alerts'] if a['title']=='Note publiée']
    assert len(marks)==2
    assert all(a['detail'].startswith('Anglais · ') and a['href'].startswith('/espace/resultats?semestre=1#note-') for a in marks)
    work=next(t for t in response.json['tasks'] if t['title']=='dissertation')
    assert work['href']=='/espace/devoirs-notes#travail-dissertation' and 'Anglais' in work['detail']
    assert {t['title'] for t in response.json['tasks']}=={'Justifier mon retard','Justifier mon absence','dissertation'}
    assert hub.get('/espace/devoirs-notes').status_code==200
    assert hub.get('/espace/absences/a').status_code==200
    summary = BeautifulSoup(hub.get('/espace/absences').text,'html.parser')
    assert '1Absences à justifier' in summary.select_one('.sw-attendance-stats').get_text(strip=True)


def test_read_marks_stay_private_and_schedule_changes_stay_silent(hub):
    assert hub.post(NEWS,json={}).status_code==403
    assert hub.get(NEWS+'?candidate_id=bob').status_code==403
    first = post(hub,NEWS).json
    assert not any(a['title']=='Planning modifié' for a in first['alerts'])
    assert first['alerts'] and all(a['unread'] for a in first['alerts'])
    read = post(hub,NEWS,read=[a['id'] for a in first['alerts']]).json
    assert not any(a['unread'] for a in read['alerts'])
    with application.db() as conn:
        conn.execute("INSERT INTO planning_rooms(id,name) VALUES('room-c','Salle de test 3C')")
        conn.execute("UPDATE planning_courses SET room_id='room-c',start_min=545 WHERE id='later'")
    assert hub.get(NEWS).json == post(hub,NEWS).json == read
    assert '09:05' in hub.get('/espace/planning?date=2027-01-17').text
    page = BeautifulSoup(hub.get(HOME,follow_redirects=True).text,'html.parser')
    assert page.select_one('.ia-bell [data-count][hidden]')
    with application.db() as conn:
        assert not conn.execute("SELECT name FROM sqlite_master WHERE name='student_schedule_watch'").fetchone()
        conn.execute("UPDATE student_accounts SET version=2 WHERE id='alice'")
    assert hub.get(NEWS).status_code==403


def test_legacy_schedule_alerts_are_ignored_in_student_and_preview_bells(hub):
    baseline = hub.get(NEWS).json
    unread = sum(a['unread'] for a in baseline['alerts'])
    changes = [dict(day=f'2027-01-{day}', at=NOW.isoformat(), version=str(day)) for day in range(17,32)]
    with application.db() as conn:
        conn.execute("CREATE TABLE student_schedule_watch(cid TEXT PRIMARY KEY,scope TEXT,snapshot TEXT,changes TEXT)")
        conn.execute("INSERT INTO student_schedule_watch VALUES('alice',?,'{}',?)",
                     (student_hub.key(['alice']), json.dumps(changes)))
    assert post(hub,NEWS).json == baseline
    auth(hub)
    prefix = '/consultation-etudiant/alice'
    assert hub.get(prefix+NEWS).json == baseline
    for path in (HOME, prefix+HOME):
        page = BeautifulSoup(hub.get(path,follow_redirects=True).text,'html.parser')
        assert page.select_one('.ia-bell [data-count]').get_text(strip=True) == str(unread)


def test_preview_is_read_only_without_device_controls(hub):
    auth(hub)
    prefix = '/consultation-etudiant/alice'
    assert hub.get(prefix+NEWS).status_code==200
    assert hub.post(prefix+NEWS,json={}).status_code in (403,404,405)
    assert hub.get(prefix+PUSH).status_code in (403,404,405)
    page = BeautifulSoup(hub.get(prefix+HOME).text,'html.parser')
    assert not page.select('[data-push], [data-install], [data-hub][data-csrf]')
    assert all(a['href'].startswith(prefix) for a in page.select('[data-todo] a'))
    with application.db() as conn:
        assert not conn.execute("SELECT name FROM sqlite_master WHERE name='student_schedule_watch'").fetchone()


def test_only_next_appointment_with_aurelie(hub,monkeypatch):
    data = dict(host_scope='aurelie',coverage='ready',results=[dict(events=[
        dict(start='2034-01-03T08:30:00Z',title='private'),dict(start='2034-01-01T10:00:00Z',canceled=True)])])
    monkeypatch.setattr(candidate_calendly,'lookup',lambda people:data)
    url = '/espace/tableau/rendez-vous'
    assert hub.get(url).json==dict(state='upcoming',date='03/01/2034 · 09 h 30')
    data['host_scope']='team'
    assert hub.get(url).json==dict(state='unavailable')


def test_pwa_has_no_student_data_or_page_cache(hub):
    anon=application.app.test_client()
    manifest=anon.get('/espace/academy.webmanifest')
    assert manifest.mimetype=='application/manifest+json' and 'alice' not in manifest.text
    for size in (192,512):
        assert Image.open(BytesIO(anon.get(f'/espace/icone-{size}.png').data)).size==(size,size)
    script=anon.get('/espace/campus-sw.js')
    assert 'showNotification' in script.text and 'caches.' not in script.text
    assert anon.get(PUSH).status_code==403
    assert hub.post(PUSH,json=dict(action='subscribe',endpoint=DEVICE)).status_code==403
    for endpoint in ['https://example.test/other','https://web.push.apple.com.evil.example/'+'x'*32]:
        assert post(hub,PUSH,action='subscribe',endpoint=endpoint).status_code==400


def test_reminders_are_opt_in_deduplicated_and_revoked(hub,monkeypatch):
    sent=[]
    monkeypatch.setattr(student_pwa,'deliver',lambda endpoint,key,ttl:sent.append((endpoint,ttl)) or 201)
    key=student_pwa.signing_key(application.app)
    monkeypatch.setattr(student_pwa,'time',SimpleNamespace(time=lambda: NOW.timestamp()))
    def tick(now=NOW):
        student_pwa.reminders(application.db,key,now)
    tick()
    assert not sent
    assert post(hub,PUSH,action='subscribe',endpoint=DEVICE).json['active']
    tick(NOW-timedelta(minutes=6))
    assert not sent
    tick()
    tick()
    assert sent==[(DEVICE,300)]
    with application.db() as conn:
        conn.execute("DELETE FROM student_promotions WHERE candidate_id='alice'")
    tick(NOW+timedelta(days=1))
    assert sent==[(DEVICE,300)]
    assert not post(hub,PUSH,action='remove',endpoint=DEVICE).json['active']
    post(hub,PUSH,action='subscribe',endpoint=DEVICE)
    assert hub.post('/espace/deconnexion',data={'csrf_token':'hub-csrf'}).status_code==302
    with application.db() as conn:
        assert not conn.execute('SELECT 1 FROM student_push_devices').fetchone()


def test_trainer_sees_current_call_and_only_own_missing_journals(trainer_home,monkeypatch):
    c,_=trainer_home
    with application.db() as conn:
        conn.execute("UPDATE planning_courses SET date='2027-04-26' WHERE id='course'")
    now = datetime(2027,4,26,10,30,tzinfo=pp.PARIS)
    monkeypatch.setattr(pp,'_now_paris',lambda:now)
    monkeypatch.setattr(portal_roles,'_now_paris',lambda:now)
    page=c.get('/formateur').text
    assert 'Faire l’appel' in page and 'Aucun cahier de texte en attente' in page
    assert '/formateur/cours/course#appel' in page and 'zoom.us' not in page
    now+=timedelta(hours=1)
    assert 'Faire l’appel' not in c.get('/formateur').text
    assert 'Aucun cahier de texte en attente' not in c.get('/formateur').text
    with application.db() as conn:
        conn.execute("INSERT INTO teaching_journals VALUES('course','Synthèse','[]',1,'now','t1')")
    assert 'Aucun cahier de texte en attente' in c.get('/formateur').text


def test_employer_enrollment_and_month_filter(env,monkeypatch):
    monkeypatch.setattr(company_portal,'today',lambda:date(2027,4,20))
    c=logged(env)
    first=c.get('/entreprise?month=2027-04').text
    assert 'En formation aujourd’hui' in first and '1 h 30' in first
    assert 'Tuteur 2' not in first and 'secret-' not in first
    assert '1 h 30' not in c.get('/entreprise?month=2027-05').text
    assert c.get('/entreprise?tab=attendance&student=s2').status_code in (400,403,404)
def test_school_news_and_documents_do_not_cross_accounts(hub):
    import school_messaging
    with application.db() as conn:
        school_messaging.schema(conn)
        for cid,status,course in [('alice','sent','before'),('bob','sent','private'),('alice','pending','secret')]:
            conn.execute("""INSERT INTO school_messages(id,channel,subject,body,html,created_at,owner)
                VALUES(?,'email',?,'texte','',?,'test')""",(course,course,NOW.timestamp()))
            conn.execute("""INSERT INTO school_message_recipients(message_id,recipient,name,kind,status,updated_at,candidate_id)
                VALUES(?,'test@example.test','Exemple','Étudiant',?,?,?)""",(course,status,NOW.timestamp(),cid))
            conn.execute("""INSERT INTO teaching_documents VALUES(?,?,?,'opaque',1,'2027-01-15','t1')""",
                         (course,course,course+'.pdf'))
    items=hub.get(NEWS).json['alerts']
    assert [a['detail'] for a in items if a['title']=='E-mail de l’école']==['before']
    assert [a['detail'] for a in items if a['title']=='Nouveau support de cours']==['before.pdf']
    assert 'opaque' not in str(items)
    with application.db() as conn:
        conn.execute("DELETE FROM student_promotions WHERE candidate_id='alice'")
    assert not any(a['title'] in ('Note publiée','Nouveau support de cours') for a in hub.get(NEWS).json['alerts'])


def test_push_signature_is_scoped_and_body_empty(monkeypatch):
    from base64 import urlsafe_b64decode
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec,utils
    key=student_pwa.signing_key(SimpleNamespace(secret_key='testing-only'))
    captured={}
    def send(url,**options):
        captured.update(url=url,**options)
        return SimpleNamespace(status_code=201)
    monkeypatch.setattr(student_pwa.requests,'post',send)
    assert student_pwa.deliver(DEVICE,key,120)==201
    assert captured['data']==b'' and not captured['allow_redirects'] and captured['url']==DEVICE
    jwt=captured['headers']['Authorization'].split('t=')[1].split(',')[0]
    meta,payload,sig=jwt.split('.')
    assert json.loads(urlsafe_b64decode(payload+'=='))['aud']=='https://web.push.apple.com'
    raw=urlsafe_b64decode(sig+'==')
    signature=utils.encode_dss_signature(int.from_bytes(raw[:32],'big'),int.from_bytes(raw[32:],'big'))
    key.public_key().verify(signature,(meta+'.'+payload).encode(),ec.ECDSA(hashes.SHA256()))
def test_personal_zoom_room_photo_and_current_year(hub,monkeypatch):
    from student_course_details import promotion_room
    key = 'BTS_STUDENT_ZOOM_ROOMS'
    first = 'https://campus.zoom.us/j/101?pwd=example'
    second = 'https://campus.zoom.us/j/102?pwd=test'
    monkeypatch.setenv(key,json.dumps({'MOS-1':[first,'010101'],'MOS-2':[first,'010101'],
                                     'MCO-1':[first,'010101'],'MCO-2':[second,'020202']}))
    group = dict(id='test',bts='MCO',niveau=2,date_debut='2026-09-03',date_fin='2028-07-01')
    assert promotion_room(group,'2027-03-04')['url']==first
    assert promotion_room(group,'2027-09-03')['url']==second
    assert promotion_room(group,'2027-08-03') is None
    assert promotion_room(dict(group,bts='CI'),'2027-09-03') is None
    assert promotion_room(dict(group,date_fin='2027-07-01'),'2027-01-10')['url']==second
    html = hub.get(HOME,follow_redirects=True).text
    page = BeautifulSoup(html,'html.parser')
    assert page.select_one('.ia-welcome [data-candidate-photo]')
    assert page.select_one('.ia-room a')['href']==first
    assert page.select_one('#ia-welcome')['data-space']=='student'
    assert 'Responsable des BTS' in html and 'Ta responsable BTS' not in html
    for path in (HOME,'/espace/planning?date=2027-01-16','/espace/cours/now'):
        html = hub.get(path,follow_redirects=True).text
        assert first in html and '010101' in html and second not in html
    with application.db() as conn:
        conn.execute("UPDATE candidats SET mode='presentiel' WHERE id='alice'")
    for path in (HOME,'/espace/planning?date=2027-01-16','/espace/cours/now'):
        html = hub.get(path,follow_redirects=True).text
        assert 'campus.zoom.us' not in html and '010101' not in html


def test_upcoming_lesson_without_teaching_today(trainer_home,monkeypatch):
    c,_=trainer_home
    now = datetime(2026,10,20,10,30,tzinfo=pp.PARIS)
    monkeypatch.setattr(pp,'_now_paris',lambda:now)
    monkeypatch.setattr(portal_roles,'_now_paris',lambda:now)
    monkeypatch.setenv('BTS_STUDENT_ZOOM_ROOMS','{"MCO-1":["https://campus.zoom.us/j/101","010101"]}')
    html = c.get('/formateur').text
    assert 'Aucun cours aujourd’hui' in html and 'Votre prochain cours' in html
    assert '26 octobre 2026' in html and '/formateur/planning?date=2026-10-26' in html
    assert 'Faire l’appel' not in html and 'Cahier de texte à compléter' not in html
    assert 'data-space="trainer"' in html
    assert 'campus.zoom.us' not in html and '010101' not in c.get('/formateur/cours/course').text


def test_employer_never_sees_zoom_details_or_early_statistics(env,monkeypatch):
    monkeypatch.setenv('BTS_STUDENT_ZOOM_ROOMS','{"MOS-1":["https://campus.zoom.us/j/101","010101"]}')
    with env[1]() as conn:
        conn.execute("UPDATE candidats SET mode='distanciel' WHERE id='s1'")
        conn.execute("UPDATE company_students SET start_date='2026-09-01'")
        item = company_portal.scoped_week(conn,dict(id='s1',nom='Nom',prenom='Prénom',start_date='2026-09-01',end_date=''),date(2027,4,19))
        assert item['courses'] and 'campus.zoom.us' not in str(item) and '010101' not in str(item)
    monkeypatch.setattr(company_portal,'today',lambda:date(2026,12,31))
    html = logged(env).get('/entreprise').text
    assert 'data-space="company"' in html and '1er janvier 2027' in html
    assert 'Temps d’absence' not in html and 'Justificatifs en attente' not in html


def test_home_weights_subjects_once_using_the_course_diploma(hub):
    with application.db() as conn:
        conn.execute("""INSERT INTO planning_subject_diplomas VALUES('english','MOS','{"coefficient":4}')""")
        conn.execute("""INSERT INTO planning_subject_diplomas VALUES('english','MCO','{"coefficient":3}')""")
        conn.execute("""INSERT INTO planning_subject_catalog VALUES('security','Sécurité','secfixture','#123456',1)""")
        conn.execute("""INSERT INTO planning_subject_diplomas VALUES('security','MOS','{"coefficient":8}')""")
        conn.execute("""INSERT INTO teaching_homework(id,course_id,title,instructions,due_date,scale,coefficient,
            published,created_at,updated_at,trainer_id,scope_migrated,evaluation_date)
            VALUES('secu','','Sécurité','','2027-01-16',20,12,1,'now','now','t1',1,'2027-01-14')""")
        conn.execute("""INSERT INTO teaching_homework_groups VALUES('secu','alice','security')""")
        conn.execute("""INSERT INTO teaching_grades VALUES('secu','alice',9,'graded','','2027-01-14')""")
    # English 15 x 4, security 9 x 8. The 12 on that single test stays within security.
    page = BeautifulSoup(hub.get(HOME,follow_redirects=True).text,'html.parser')
    assert [el.get_text(strip=True) for el in page.select('.ia-stats strong')][1]=='11 / 20'
