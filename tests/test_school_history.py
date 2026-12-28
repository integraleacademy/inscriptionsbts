"""Administrative import. Entirely synthetic data, including test e-mail domains."""
import json
from bs4 import BeautifulSoup
import pytest
from test_campus_workspace import application, campus, client
from test_admissions_2027 import seed
from campus_admin import sheet_context
from school_history import exists, summary
from teaching import schema

URL = '/admin/historique-scolaire'


@pytest.fixture
def batch(campus,monkeypatch):
    monkeypatch.setattr(application.app,'secret_key','synthetic-test-school-history')
    from test_admissions_2027 import auth
    auth(campus[0])
    campus[0].get('/admin/inscriptions')
    with campus[0].session_transaction() as state:
        campus[1]['X-CSRF-Token']=state['_campus_csrf']
    browser, headers, sent = campus
    seed(2026,'arch','annulee')
    with application.db() as conn:
        schema(conn)
        conn.execute("""INSERT INTO promotions VALUES('p3','BTS MCO 2ème année 2025-2027',
                     'MCO',2,2026,'2026-09-01','2027-07-01',1,0,'now','now')""")
        conn.commit()
    exams = [dict(group='MCO1',subject='Culture générale',source='CULTURE',date='2026-10-12',
                  title='Travail écrit',teacher='Mme Test',kind='Devoir',coef=1,average=10,count=4)]
    def row(source,cid,action,grade):
        return dict(yid=str(source),id=cid,group='MCO1',names=['TEST','Camille'],email=cid+'@example.test',
                    events=[['A','2026-11-02 09:00','2026-11-03 17:00',600,1],
                            ['R','2026-10-10 09:00','2026-10-10 09:10',10,0]],
                    totals=[600,10,0,600,10],action=action,outside=False,grades=[[0,grade]])
    rows = [row(1,'onsite','keep',0),row(2,'arch','archive',20),row(3,'applicant','confirm','Abs'),
            dict(row(4,'','create','-'),birth='2000-01-02',email='new@example.test',names=['NOUVEAU','Lou']),
            dict(row(5,'remote','transfer','-'),group='MCO2',grades=[])]
    return browser,headers,sent,dict(asof='2026-12-01',rows=rows,exams=exams)


def test_preview_rolls_back_then_one_atomic_import(batch):
    browser,headers,sent,data = batch
    assert application.app.test_client().get(URL).status_code==403
    assert browser.post(URL,data={'lot':json.dumps(data)}).status_code==400
    assert browser.get(URL).status_code==200
    preview=browser.post(URL,headers=headers,data={'lot':json.dumps(data)})
    assert 'Vérification terminée' in preview.text, BeautifulSoup(preview.text,'html.parser').get_text(strip=True)[-900:]
    with application.db() as conn:
        assert not exists(conn)
        assert conn.execute("SELECT statut FROM candidats WHERE id='applicant'").fetchone()[0]=='validee'
    lot=BeautifulSoup(preview.text,'html.parser').select_one('input[name=lot]')['value']
    response=browser.post(URL,headers=headers,data={'action':'apply','lot':lot})
    assert response.status_code==303
    assert 'Reprise déjà effectuée' in browser.post(URL,headers=headers,data={'lot':lot}).text
    assert browser.post(URL,headers=headers,data={'action':'apply','lot':lot}).status_code==409
    assert '10 h 00' in browser.get(URL+'?etudiant=arch').text
    assert 'Historique seul' in browser.get(URL).text
    overview=browser.get('/admin/assiduite').text
    assert 'NetYParéo' in overview and '40 h 00' in overview
    assert '10 h 00' in browser.get('/admin/assiduite?student=onsite').text
    sheet=browser.get('/admin/candidat/onsite').text
    assert 'Travail écrit' in sheet and 'Assiduité NetYParéo' in sheet and '10 h 00' in sheet
    with application.db() as conn:
        cid=conn.execute("SELECT id FROM candidats WHERE email='new@example.test'").fetchone()[0]
        fresh=browser.get('/admin/candidat/'+cid).text
        assert 'Modalité à préciser' in fresh and 'Certificat distanciel' not in fresh
    assert 'Travail écrit' in browser.get('/admin/bulletins?promotion=p1&etudiant=onsite&semestre=1').text
    with application.db() as conn:
        assert summary(conn)['stats']['placed']==4
        assert conn.execute("SELECT statut FROM candidats WHERE id='arch'").fetchone()[0]=='annulee'
        assert conn.execute("SELECT statut FROM candidats WHERE id='applicant'").fetchone()[0]=='confirmee'
        assert conn.execute("SELECT rentree_annee FROM candidats WHERE id='remote'").fetchone()[0]==2025
        assert conn.execute("SELECT count(*) FROM school_history").fetchone()[0]==5
        assert conn.execute("SELECT count(*) FROM teaching_grades").fetchone()[0]==0
        assert conn.execute("SELECT count(*) FROM student_attendance").fetchone()[0]==0
        assert sheet_context(conn,'onsite')['student_average']==0
        assert sheet_context(conn,'arch')['student_average'] is None
        assert sheet_context(conn,'arch')['absence_minutes']==0
        assert sheet_context(conn,'onsite')['absence_minutes']==600
    assert not sent


def test_reject_modified_totals_or_status(batch):
    browser,headers,sent,data = batch
    data['rows'][-1]['totals'][0]=40
    assert 'les durées par type' in browser.post(URL,headers=headers,data={'lot':json.dumps(data)}).text
    data['rows'][1]['action']='confirm'
    assert 'candidature modifiée' in browser.post(URL,headers=headers,data={'lot':json.dumps(data)}).text
    with application.db() as conn:
        assert not exists(conn)
        assert conn.execute("SELECT statut FROM candidats WHERE id='arch'").fetchone()[0]=='annulee'
        assert conn.execute("SELECT count(*) FROM candidats WHERE email='new@example.test'").fetchone()[0]==0
    assert not sent


@pytest.fixture
def portal_history(batch, monkeypatch):
    from datetime import date, datetime
    import time
    import company_portal
    import planning_portal
    import student_workspace
    import teaching
    from test_campus_workspace import account_schema

    admin, headers, sent, data = batch
    today = date(2026,12,17)
    instant = datetime(2026,12,17,14,0,tzinfo=planning_portal.PARIS)
    monkeypatch.setattr(student_workspace,'today',lambda:today)
    monkeypatch.setattr(company_portal,'today',lambda:today)
    monkeypatch.setattr(teaching,'now_paris',lambda:instant)
    monkeypatch.setattr(planning_portal,'_now_paris',lambda:instant)
    data['exams'][0]['teacher']='M. PROF Alex'
    data['exams'].append(dict(data['exams'][0], title='Oral individuel',date='2026-11-03',count=1,average=16))
    data['rows'][0]['grades'].append([1,16])
    data['rows'][0]['events'].append(['D','2026-10-12 11:15','2026-10-12 11:45',30,0])
    data['rows'][0]['totals']=[600,10,30,600,40]
    data['rows'][2].update(events=[],totals=[0]*5)
    raw = json.dumps(data)
    assert 'Vérification terminée' in admin.post(URL,headers=headers,data={'lot':raw}).text
    assert admin.post(URL,headers=headers,data={'action':'apply','lot':raw}).status_code==303
    with application.db() as conn:
        account_schema(conn)
        for cid in ('onsite','applicant'):
            conn.execute("INSERT INTO student_accounts VALUES(?,'test',0,1,0,0)",(cid,))
            conn.execute("INSERT INTO student_account_members VALUES(?,?)",(cid,cid))
        conn.execute("UPDATE companies SET password_hash='test' WHERE id='co'")
        conn.execute("INSERT OR REPLACE INTO company_students VALUES('onsite','co','2026-09-01','2028-07-01','Tutor','now')")
    expiry = time.time()+3600
    student, other, company = (application.app.test_client() for i in range(3))
    for client_,cid in ((student,'onsite'),(other,'applicant')):
        with client_.session_transaction() as state:
            state['_student_auth']=dict(account_id=cid,candidate_id=cid,version=1,expires_at=expiry)
    with company.session_transaction() as state:
        state['_company_auth']=dict(company_id='co',version=1,expires_at=expiry)
    return admin,student,other,company,sent


def test_private_results_and_transcript_before_bulletin(portal_history):
    from test_report_cards import pdf_text
    admin,student,other,company,sent=portal_history
    for client_,prefix in [(admin,'/consultation-etudiant/onsite'),(student,'')]:
        path=prefix+'/espace/resultats?semestre=1'
        response=client_.get(path)
        assert response.status_code==200 and 'no-store' in response.headers['Cache-Control']
        page=BeautifulSoup(response.text,'html.parser')
        assert '8,00' in page.select_one('.sr-score').text and '2 notes' in page.select_one('.sr-score').text
        assert 'Oral individuel' in page.text and '0 / 20' in page.text
        assert not page.select('.sr-subject[open]')
        assert 'document=bulletin.pdf' not in response.text
        assert client_.get(path+'&document=bulletin.pdf').status_code==404
        assert 'Oral individuel' not in client_.get(prefix+'/espace/resultats?semestre=2').text
        detail=pdf_text(client_.get(path+'&document=releve.pdf'))
        assert 'Oral individuel' in detail and '8,00' in detail and '0 / 20' in detail
        home=client_.get(prefix+'/espace/mon-dossier',follow_redirects=True)
        assert '2 notes' in home.text and '8 / 20' in home.text and '1 départ anticipé' in home.text
        assert 'Justifier mon' not in home.text and 'Note publiée' not in home.text
    theirs=other.get('/espace/resultats?semestre=1')
    assert 'Oral individuel' not in theirs.text and 'Absent' in theirs.text and '0 notes' in theirs.text
    assert 'Oral individuel' not in pdf_text(other.get('/espace/resultats?semestre=1&document=releve.pdf'))
    assert student.get('/espace/resultats?etudiant=applicant').status_code==400
    assert 'Oral individuel' not in admin.get('/consultation-etudiant/arch/espace/resultats').text
    assert not sent


def test_attendance_actions_are_scoped_and_survive_launch(portal_history,monkeypatch):
    from datetime import date
    import student_workspace
    admin,student,other,company,sent=portal_history
    for client_,path in [(student,'/espace/absences'),(admin,'/consultation-etudiant/onsite/espace/absences')]:
        reply=client_.get(path)
        assert reply.status_code==200 and 'no-store' in reply.headers['Cache-Control']
        content=BeautifulSoup(reply.text,'html.parser').select_one('#historique')
        assert len(content.select('.history-events li'))==3
        assert all(t in content.text for t in ('02/11/2026','03/11/2026','10 h 00','0 h 10','0 h 30','Départ anticipé'))
        actions = content.select('a[href*="/espace/absences/history."]')
        assert len(actions) == 1 and 'Justifier' in actions[0].text
        assert 'Retard' in actions[0].find_parent('li').text
        assert not content.select('form,button')
        assert 'Justifiée' in content.text and 'Non justifié' in content.text
    assert 'Aucune absence, aucun retard' in other.get('/espace/absences?student=onsite').text
    assert 'id="historique"' not in admin.get('/consultation-etudiant/arch/espace/absences').text
    monkeypatch.setattr(student_workspace,'today',lambda:date(2027,1,15))
    with application.db() as conn:
        conn.execute("""INSERT INTO student_attendance VALUES('live','onsite','2027-01-08',540,600,
                     'absence','unjustified',1,0,'now','now')""")
    page=student.get('/espace/absences').text
    assert '10 h 00' in page and '08/01/2027' in page and '/espace/absences/live' in page
    assert len(BeautifulSoup(page,'html.parser').select('.history-events li'))==3
    with application.db() as conn:
        conn.execute("UPDATE candidats SET statut='annulee' WHERE id='onsite'")
    assert 'id="historique"' not in student.get('/espace/absences').text
    assert 'Oral individuel' not in student.get('/espace/resultats').text
    assert not sent


def test_company_can_read_covered_marks_and_attendance_after_import(portal_history):
    from test_report_cards import pdf_text
    from test_school_results import fields
    admin,student,other,company,sent=portal_history
    for client_,url in [(company,'/entreprise'),(admin,'/entreprise/consultation/co')]:
        results=url+'?tab=results&student=onsite&semestre=1'
        page=client_.get(results)
        assert page.status_code==200 and 'Oral individuel' in page.text and 'Travail écrit' in page.text
        assert '8,00' in page.text and '2 notes' in page.text and 'document=bulletin.pdf' not in page.text
        assert 'Oral individuel' in pdf_text(client_.get(results+'&document=releve.pdf'))
        assert client_.get(results+'&document=bulletin.pdf').status_code==404
        assert client_.get(results.replace('onsite','applicant')).status_code==404
        assert client_.get(url+'?tab=attendance&student=applicant').status_code==404
        home=client_.get(url)
        assert home.status_code==200 and '10 h 00' in home.text and 'tab=attendance' in home.text
        reply=client_.get(url+'?tab=attendance&student=onsite')
        assert reply.status_code==200 and 'no-store' in reply.headers['Cache-Control']
        history=BeautifulSoup(reply.text,'html.parser').select_one('#historique')
        assert len(history.select('.history-events li'))==3
        assert '10 h 00' in history.select_one('.stat-justified').text
        assert '0 h 00' in history.select_one('.stat-unjustified').text
        assert '0 h 10' in history.select_one('.stat-late').text and '0 h 30' in history.select_one('.stat-early').text
        assert not history.select('a,button,form') and 'onsite@example.test' not in reply.text
    path='?promotion=p1&semestre=1&etudiant=onsite'
    # This release only occurs in the synthetic database, after an explicit approval.
    inputs=fields(admin,path,'publier')
    assert admin.post('/admin/bulletins'+path,data=inputs).status_code==303
    assert student.get('/espace/resultats?semestre=1&document=bulletin.pdf').status_code==200
    report='/entreprise?tab=results&student=onsite&semestre=1&document=bulletin.pdf'
    assert company.get(report).status_code==200
    with application.db() as conn:
        conn.execute("UPDATE company_students SET start_date='2026-11-01' WHERE candidate_id='onsite'")
    assert company.get(report).status_code==404
    assert not sent


def test_history_checks_contract_dates_and_revocation(portal_history):
    from test_report_cards import pdf_text
    admin,student,other,company,sent=portal_history
    result='/entreprise?tab=results&student=onsite&semestre=1'
    attendance='/entreprise?tab=attendance&student=onsite'
    with application.db() as conn:
        conn.execute("UPDATE company_students SET start_date='2026-12-01' WHERE candidate_id='onsite'")
    for who, base in ((company, '/entreprise'), (admin, '/entreprise/consultation/co')):
        marks = base + '?tab=results&student=onsite&semestre=1'
        page=BeautifulSoup(who.get(marks).text,'html.parser')
        assert '2 notes' in page.select_one('.sr-score').text and '8,00' in page.select_one('.sr-score').text
        assert '01/09/2026' in page.select_one('.sr-score').text
        detail=pdf_text(who.get(marks+'&document=releve.pdf'))
        assert 'Oral individuel' in detail and 'Travail écrit' in detail
        assert who.get(marks+'&document=bulletin.pdf').status_code==404
        home=who.get(base).text
        assert 'Contrat du 01/12/2026' in home and '10 h 00' in home
        assert '0 h 10' in home and '0 h 30' in home
        history=BeautifulSoup(who.get(base+'?tab=attendance&student=onsite').text,'html.parser').select_one('#historique')
        assert '01/09/2026' in history.text and len(history.select('.history-events li'))==3
        assert '02/11/2026' in history.text and '10 h 00' in history.text
    with application.db() as conn:
        conn.execute("UPDATE company_students SET start_date='2026-12-18' WHERE candidate_id='onsite'")
    for path in [attendance,result,result+'&document=releve.pdf']:
        assert company.get(path).status_code==404
    assert '10 h 00' not in company.get('/entreprise').text
    assert '10 h 00' in student.get('/espace/absences').text
    with application.db() as conn:
        conn.execute("UPDATE company_students SET start_date='2026-09-01',end_date='2026-12-16' WHERE candidate_id='onsite'")
    for path in [attendance,result,result+'&document=releve.pdf']:
        assert company.get(path).status_code==404
    with application.db() as conn:
        conn.execute("UPDATE company_students SET end_date=NULL WHERE candidate_id='onsite'")
        conn.execute("UPDATE candidats SET statut='annulee' WHERE id='onsite'")
    assert company.get(attendance).status_code==404
    assert company.get(result).status_code==404
    assert not sent


def test_same_trainer_not_repeated_in_reports_and_pdf(portal_history):
    from test_report_cards import pdf_text
    from person_names import trainer_list
    admin,student,other,company,sent=portal_history
    assert trainer_list(['M. LE GRAND Paul','Paul LE GRAND','Mme LE GRAND Léa'])=='Léa LE GRAND, Paul LE GRAND'
    assert trainer_list(['Mme. RIVIERE Eva','Éva RIVIÈRE'])=='Éva RIVIÈRE'
    path='/admin/bulletins?promotion=p1&semestre=1&etudiant=onsite'
    page=BeautifulSoup(admin.get(path).text,'html.parser')
    assert page.select_one('.rc-subject').get_text().count('Alex PROF')==1
    assert 'M. PROF Alex' not in page.get_text()
    bulletin=pdf_text(admin.get(path.replace('/admin/bulletins?', '/admin/bulletins/bulletin.pdf?')))
    assert bulletin.count('Alex PROF')==1 and 'M. PROF Alex' not in bulletin
    assert 'M. PROF Alex' not in admin.get(URL+'?etudiant=onsite').text
    assert not sent


def test_justification_totals_exclude_late_early_and_pending(portal_history,monkeypatch):
    from attendance_metrics import totals
    from datetime import date
    import student_workspace
    admin,student,other,company,sent=portal_history
    rows=[dict(kind=k,minutes=m,justification=j) for k,m,j in [
        ('absence',480,'justified'),('absence',120,'justified'),('absence',120,'unjustified'),
        ('late',15,'unjustified'),('early',30,'justified'),('absence',25,'pending')]]
    stats=totals(rows)
    assert stats['absence']['duration']=='12 h 25' and stats['absence']['count']==4
    assert stats['justified']['count']==2 and stats['justified']['duration']=='10 h 00'
    assert stats['unjustified']['count']==1 and stats['unjustified']['duration']=='2 h 00'
    assert stats['pending']['duration']=='0 h 25'
    monkeypatch.setattr(student_workspace,'today',lambda:date(2027,1,15))
    with application.db() as conn:
        for i,event in enumerate(rows):
            if event['kind']=='early':
                continue
            conn.execute("INSERT INTO student_attendance VALUES(?, 'onsite', ?, 540, ?, ?, ?, 1, 0, 'now','now')",
                         ('stat'+str(i),'2027-01-0'+str(i+1),540+event['minutes'],event['kind'],event['justification']))
    page=BeautifulSoup(student.get('/espace/absences').text,'html.parser')
    current=page.select_one('.attendance-figures')
    for key in ['absence','justified','unjustified','pending','late']:
        assert current.select_one('.stat-'+key+' strong').text==str(stats[key]['count'])
        assert current.select_one('.stat-'+key+' small').text==stats[key]['duration']
    assert page.select_one('#historique .stat-justified small').text=='10 h 00'
    assert not sent

def test_current_year_totals_combine_import_and_live_without_extending_past_years(portal_history,monkeypatch):
    from datetime import date
    import company_portal
    admin,student,other,company,sent=portal_history
    monkeypatch.setattr(company_portal,'today',lambda:date(2027,2,10))
    with application.db() as conn:
        conn.execute("UPDATE company_students SET start_date='2027-02-01' WHERE candidate_id='onsite'")
        conn.execute("""INSERT INTO student_attendance VALUES('live','onsite','2027-01-08',540,600,
                     'absence','unjustified',1,0,'now','now')""")
    for path in ['/entreprise','/entreprise?tab=attendance&student=onsite']:
        soup=BeautifulSoup(company.get(path).text,'html.parser')
        assert '11 h 00' in soup.select_one('.stat-absence').text
        assert '10 h 00' in soup.select_one('.stat-justified').text
        assert '1 h 00' in soup.select_one('.stat-unjustified').text
        assert '0 h 30' in soup.select_one('.stat-early').text
        assert '0 h 10' in soup.select_one('.stat-late').text
        assert '01/09/2026' in soup.text
    assert '08/01/2027' in soup.text and len(soup.select('.history-events li'))==3
    assert '2027-01-08' in company.get('/entreprise/absences.csv?month=2027-01').text
    assert '2 notes' in company.get('/entreprise?tab=results&semestre=1').text
    january=BeautifulSoup(company.get('/entreprise?tab=attendance&month=2027-01').text,'html.parser')
    assert '1 h 00' in january.select_one('.stat-absence').text
    # The next September cannot grant retroactive access to last year's data.
    monkeypatch.setattr(company_portal,'today',lambda:date(2027,9,10))
    assert '2027-01-08' not in company.get('/entreprise/absences.csv?month=2027-01').text
    assert 'id="historique"' not in company.get('/entreprise?tab=attendance&month=2027-01').text
    assert company.get('/entreprise?tab=results&student=onsite&semestre=1').status_code==404
    assert company.get('/entreprise?tab=results&student=onsite&semestre=1&document=releve.pdf').status_code==404
    assert not sent


def _historical_absence():
    """A two-hour absence, with adjacent, shared and unrelated courses on that day."""
    with application.db() as conn:
        original = json.loads(conn.execute("SELECT data FROM school_history WHERE candidate_id='onsite'").fetchone()[0])
        original['events'].append(['A','2026-11-27 10:30','2026-11-27 12:30',120,0])
        original['totals'] = [720,10,30,600,160]
        raw = json.dumps(original)
        conn.execute("UPDATE school_history SET data=? WHERE candidate_id='onsite'",(raw,))
        conn.execute("INSERT INTO planning_subjects VALUES('foreign','p2','Autre classe','t1','#123456',20)")
        conn.execute("INSERT INTO planning_subjects VALUES('before','p1','Avant la pause','t1','#123456',20)")
        for cid,pid,sid,start,end,kind in [
            ('shared','p2','foreign',630,750,'course'),('other','p2','foreign',645,750,'course'),
            ('previous','p1','before',540,630,'course'),('after','p1','before',750,800,'course'),
            ('event','p1','before',660,700,'event')]:
            conn.execute("""INSERT INTO planning_courses
                (id,promotion_id,subject_id,trainer_id,date,start_min,end_min,title,kind,created_at,updated_at)
                VALUES(?,?,?,'t1','2026-11-27',?,?,'Confidentiel',?,'now','now')""",(cid,pid,sid,start,end,kind))
            conn.execute("INSERT INTO planning_course_groups VALUES(?,?,?)",(cid,pid,sid))
        conn.execute("INSERT INTO planning_course_groups VALUES('shared','p1','s1')")
    return raw


def _form(client, url, selector):
    soup = BeautifulSoup(client.get(url).text, 'html.parser')
    return {i['name']:i['value'] for i in soup.select(selector+' input[type=hidden]')}


def test_history_evidence_from_deposit_to_decision_and_revocation(portal_history):
    from test_student_workspace import pdf
    admin, student, other, company, sent = portal_history
    raw = _historical_absence()
    index, prefix = '/espace/absences', '/consultation-etudiant/onsite'
    def history(browser, url=index):
        response = browser.get(url)
        assert response.status_code == 200
        return BeautifulSoup(response.text, 'html.parser').select_one('#historique')
    initial = history(student)
    first = initial.select_one('.history-events li')
    assert all(v in first.text for v in ('27/11/2026','10:30','12:30','Culture générale','Alex PROF','Justifier'))
    assert all(v not in first.text for v in ('Autre classe','Avant la pause','Confidentiel','example.test'))
    url = first.a['href']
    assert history(admin,prefix+index).select_one('.history-events a')['href'] == prefix+url
    assert 'lecture seule' in admin.get(prefix+url).text
    assert admin.post(prefix+url).status_code == 405
    assert other.get(url).status_code == 404
    assert student.post(url,data={}).status_code == 400
    assert 'Culture générale' in student.get(url).text and 'Alex PROF' in student.get(url).text
    payload = _form(student,url,'form[data-absence-form]')
    payload.update(reason='illness',message='Contenu confidentiel')
    assert student.post(url,data=payload).status_code == 400
    assert student.post(url,data=dict(payload,documents=(pdf(),'preuve.pdf'))).status_code == 303
    assert student.post(url,data=payload).status_code == 409
    assert '2 h 00' in history(student).select_one('.stat-pending').text
    assert 'En cours de traitement' in history(student).text
    assert '1 à traiter' in admin.get('/admin/assiduite').text
    queue = '/admin/assiduite/justificatifs'
    review = BeautifulSoup(admin.get(queue).text,'html.parser').select_one('.sw-event a')['href']
    assert review in admin.get('/admin/candidat/onsite').text
    assert 'Alex PROF' in admin.get(review).text
    assert student.get(review).status_code==403
    evidence = BeautifulSoup(student.get(url).text,'html.parser').select_one('a.sw-document')['href']
    assert student.get(evidence).mimetype=='application/pdf'
    assert other.get(evidence).status_code==404
    assert admin.get(prefix+evidence).mimetype=='application/pdf'
    company_view = '/entreprise?tab=attendance&student=onsite'
    employer = history(company,company_view)
    assert 'En attente' in employer.text
    for private in ('preuve.pdf','Contenu confidentiel',url,'Alex PROF','Justifier','Culture générale'):
        assert private not in str(employer)
    def decide(value):
        data = _form(admin,review,'form[data-review-form]')
        data.update(decision=value,comment='Réponse confidentielle')
        assert admin.post(review,data=data).status_code==303
        assert admin.post(review,data=data).status_code==409
    decide('needs_info')
    assert 'Compléter' in history(student).text
    extra = _form(student,url,'form[data-absence-form]')
    assert student.post(url,data=dict(extra,reason='illness',message='Complément')).status_code==303
    decide('accepted')
    assert '12 h 00' in history(student).select_one('.stat-justified').text
    assert '12 h 00' in history(company,company_view).select_one('.stat-justified').text
    assert 'Voir le suivi' in history(student).text
    assert 'data-absence-form' not in student.get(url).text
    assert 'Réponse confidentielle' not in company.get(company_view).text
    assert '1 à traiter' not in admin.get('/admin/assiduite').text
    with application.db() as conn:
        assert conn.execute("SELECT data FROM school_history WHERE candidate_id='onsite'").fetchone()[0]==raw
        assert conn.execute('SELECT COUNT(*) FROM student_attendance').fetchone()[0]==0
        assert conn.execute('SELECT COUNT(*) FROM absence_requests').fetchone()[0]==1
        conn.execute("DELETE FROM student_promotions WHERE candidate_id='onsite'")
    assert student.get(url).status_code==404
    assert student.get(evidence).status_code==404
    assert not sent


def test_imported_multiday_period_keeps_its_duration_and_each_lesson(portal_history):
    admin, student, *_ = portal_history
    with application.db() as conn:
        data = json.loads(conn.execute("SELECT data FROM school_history WHERE candidate_id='onsite'").fetchone()[0])
        data['events'][0][-1] = 0
        data['totals'] = [600,10,30,0,640]
        conn.execute("UPDATE school_history SET data=? WHERE candidate_id='onsite'",(json.dumps(data),))
        for day in ('2026-11-02','2026-11-03'):
            conn.execute("""INSERT INTO planning_courses
                (id,promotion_id,subject_id,trainer_id,date,start_min,end_min,title,created_at,updated_at)
                VALUES(?,'p1','s1','t1',?,600,720,'Cours','now','now')""",(day,day))
    first = BeautifulSoup(student.get('/espace/absences').text,'html.parser').select_one('.history-events li')
    assert len(first.select('.sw-course'))==2 and '10 h 00' in first.text
    page = student.get(first.a['href'])
    assert '03/11/2026' in page.text and '10 h 00 de cours manqués' in page.text
    assert 'Justifier une période en une seule fois' not in page.text
