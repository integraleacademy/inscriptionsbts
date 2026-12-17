"""Private grade sheets and approved semester reports across the four portals."""
from datetime import date
import time
from bs4 import BeautifulSoup
import pytest

import company_portal
from test_campus_workspace import account_schema
from test_report_cards import (application, campus, client, reports, INDEX, SHEET,
                               TERM, APPRAISAL, pdf_text)


HOME = '/espace/resultats?semestre=1'
EMP = '/entreprise?tab=results&student=onsite&semestre=1'
DOC = '&document=bulletin.pdf'
DETAIL = '&document=releve.pdf'
STAFF = {'X-CSRF-Token':'csrf'}


@pytest.fixture
def users(reports,monkeypatch):
    admin,_,sent = reports
    monkeypatch.setattr(application.app,'secret_key','offline-portal-results-secret')
    monkeypatch.setattr(company_portal,'today',lambda:date(2027,1,16))
    with admin.session_transaction() as state:
        state.update(admin_ok=True,_campus_csrf='csrf')
    with application.db() as conn:
        account_schema(conn)
        for cid in ['onsite','remote']:
            conn.execute("INSERT INTO student_accounts VALUES(?,'test-unused',0,1,0,0)",(cid,))
            conn.execute("INSERT INTO student_account_members VALUES(?,?)",(cid,cid))
        conn.execute("UPDATE trainers SET password_hash='fixture-only' WHERE id='t1'")
        conn.execute("UPDATE companies SET password_hash='fixture-only' WHERE id='co'")
        conn.execute("INSERT OR REPLACE INTO company_students VALUES('onsite','co','2026-09-01','2028-07-01','Tutor','now')")
    student,employer,trainer = (application.app.test_client() for i in range(3))
    expiry = time.time()+3600
    with student.session_transaction() as state:
        state['_student_auth']=dict(account_id='onsite',candidate_id='onsite',version=1,expires_at=expiry)
    with employer.session_transaction() as state:
        state['_company_auth']=dict(company_id='co',version=1,expires_at=expiry)
    with trainer.session_transaction() as state:
        state['_trainer_csrf']='csrf'
        state['_trainer_auth']=dict(trainer_id='t1',version=1,expires_at=expiry)
    return admin,student,employer,trainer,sent


def fields(admin,path=SHEET,action='publier'):
    page = admin.get(INDEX+path)
    assert page.status_code==200
    forms = BeautifulSoup(page.text,'html.parser').select('form.rc-publish-form')
    for form in forms:
        data={e['name']:e['value'] for e in form.select('input[name]')}
        if data['action']==action:
            return data
    raise AssertionError('No matching publication control')


def release(admin,path=SHEET,action='publier'):
    assert admin.post(INDEX+path,data=fields(admin,path,action),headers=STAFF).status_code in (302,303)


def test_current_results_then_individual_approval_and_withdrawal(users):
    admin,student,employer,_,sent = users
    assert admin.post(INDEX+SHEET,headers=STAFF,data=APPRAISAL).status_code in (302,303)
    for who,path in [(student,HOME),(employer,EMP),(admin,'/consultation-etudiant/onsite'+HOME),
                     (admin,EMP.replace('/entreprise','/entreprise/consultation/co'))]:
        page=who.get(path)
        assert page.status_code==200
        assert 'Devoir initial' in page.text and 'Avis individuel' in page.text
        assert 'document=releve.pdf' in page.text and 'document=bulletin.pdf' not in page.text
        link=BeautifulSoup(page.text,'html.parser').select_one('a[href*="document=releve.pdf"]')
        assert link['target']=='_blank' and link['href']==path+DETAIL
        for secret in ['Confidentiel','Non communiqué','BÊTA','Semestre suivant','Bilan positif','Participation active']:
            assert secret not in page.text
        assert who.get(path+DOC).status_code==404
        detail=pdf_text(who.get(path+DETAIL))
        assert 'Devoir initial' in detail and 'Avis individuel' in detail
        for secret in ['Confidentiel','Non communiqué','BÊTA','Bilan positif','Participation active','Travail en attente','Semestre suivant','Document validé par la direction']:
            assert secret not in detail
    release(admin)
    for who,path in [(student,HOME),(employer,EMP)]:
        detail=pdf_text(who.get(path+DETAIL))
        assert 'Avis individuel' in detail and 'BÊTA' not in detail and 'Bilan positif' not in detail
    assert admin.post(INDEX+SHEET,headers=STAFF,data=dict(APPRAISAL,version='1',generale='Nouveau texte')).status_code in (302,303)
    for who,path in [(student,HOME),(employer,EMP)]:
        for content in [who.get(path).text,pdf_text(who.get(path+DOC))]:
            assert 'Bilan positif' in content and 'Participation active' in content
            assert 'Nouveau texte' not in content and 'BÊTA' not in content
    release(admin,action='retirer')
    for who,path in [(student,HOME),(employer,EMP)]:
        assert who.get(path+DETAIL).status_code==200
        assert who.get(path+DOC).status_code==404 and 'Bilan positif' not in who.get(path).text
    assert not sent


def test_shared_release_stale_data_sessions_contract_and_company_scope(users):
    admin,student,employer,_,sent = users
    data=fields(admin,TERM)
    assert admin.post(INDEX+TERM,headers=STAFF,data=dict(data,validation='')).status_code==409
    assert admin.post(INDEX+SHEET,headers=STAFF,data=APPRAISAL).status_code in (302,303)
    assert admin.post(INDEX+TERM,headers=STAFF,data=data).status_code==409
    release(admin,TERM)
    assert 'ALPHA' in pdf_text(employer.get(EMP+DOC))
    assert 'BÊTA' in pdf_text(admin.get('/consultation-etudiant/remote'+HOME+DOC))
    assert employer.get(EMP.replace('onsite','remote')+DOC).status_code==404
    assert employer.get(EMP+'&student=remote').status_code==400
    assert student.get(HOME+'&student=remote').status_code==400
    assert student.get(HOME+'&semestre=2').status_code==400
    assert student.get(HOME.replace('=1','=2')+DOC).status_code==404
    assert application.app.test_client().get(HOME+DOC).status_code in (302,303)
    assert application.app.test_client().get(EMP+DOC).status_code in (302,303)
    with application.db() as conn:
        conn.execute("UPDATE company_students SET start_date='2026-11-30' WHERE candidate_id='onsite'")
    assert employer.get(EMP+DOC).status_code==404
    # Live marks follow the school year, the signed bulletin retains its own checks.
    full=pdf_text(employer.get(EMP+DETAIL))
    assert 'Devoir initial' in full and 'Evaluation collective' in full
    assert 'Devoir initial' in employer.get(EMP).text
    assert 'Confidentiel' not in full and 'BÊTA' not in full
    with application.db() as conn:
        conn.execute("UPDATE company_students SET end_date='2026-12-15' WHERE candidate_id='onsite'")
    assert employer.get(EMP).status_code==404
    assert employer.get(EMP+DETAIL).status_code==404
    assert student.get(HOME+DOC).status_code==200
    with application.db() as conn:
        conn.execute("UPDATE candidats SET statut='annulee' WHERE id='onsite'")
    assert student.get(HOME+DOC).status_code!=200
    assert not sent


def test_trainer_concerns_stay_in_the_office(users):
    admin,student,employer,trainer,sent=users
    form = dict(student='onsite',category='Pédagogie',content='Observation interne uniquement',csrf_token='csrf')
    assert trainer.post('/formateur/signalement',data=dict(form,student='pending'),headers=STAFF).status_code==403
    assert trainer.post('/formateur/signalement',data=form,headers=STAFF).status_code in (302,303)
    assert form['content'] in admin.get(INDEX+TERM).text
    assert form['content'] not in student.get(HOME).text and form['content'] not in employer.get(EMP).text
    with application.db() as conn:
        record=conn.execute('SELECT id FROM teaching_concerns').fetchone()[0]
    assert admin.post(INDEX+'/signalements/'+record+'/traiter',headers=STAFF).status_code==303
    assert form['content'] not in admin.get(INDEX+TERM).text and not sent


def test_new_employer_does_not_inherit_publication_and_dates_are_checked(users):
    admin,student,employer,_,_=users
    release(admin)
    with application.db() as conn:
        conn.execute("""INSERT INTO companies(id,name,contact,email,phone,created_at,updated_at,password_hash)
                        VALUES('co2','Autre société','Contact','co2@example.test','0600000002','now','now','fixture')""")
        conn.execute("UPDATE company_students SET company_id='co2' WHERE candidate_id='onsite'")
    assert employer.get(EMP+DOC).status_code==404
    with employer.session_transaction() as state:
        state['_company_auth']=dict(company_id='co2',version=1,expires_at=time.time()+1800)
    assert employer.get(EMP+DOC).status_code==404
    assert student.get(HOME+DOC).status_code==200
    release(admin)
    assert employer.get(EMP+DOC).status_code==200
    with application.db() as conn:
        conn.execute("INSERT OR REPLACE INTO report_card_dates VALUES('p1','2026-09-01','2027-01-30')")
    assert student.get(HOME+DOC).status_code==404 and employer.get(EMP+DOC).status_code==404


def test_private_work_appears_in_teacher_tasks_only(users,monkeypatch):
    from test_trainer_reports import assessment,BOOK
    import planning_portal
    from datetime import datetime
    monkeypatch.setattr(planning_portal,'_now_paris',lambda:datetime(2027,1,16,10,tzinfo=planning_portal.PARIS))
    admin,student,employer,trainer,_=users
    item=assessment(trainer)
    start=trainer.get('/formateur').text
    assert 'Appréciations à compléter' in start and '?noter='+item['id'] in start
    data=dict(version=item['version'],rows=[dict(id='onsite',status='graded',score='9',comment='Privé')])
    assert trainer.post(BOOK+'/'+item['id']+'/brouillon',json=data,headers=STAFF).status_code==200
    assert 'Reprendre le brouillon' in trainer.get('/formateur').text
    assert 'Privé' not in admin.get(INDEX+SHEET).text
    for who,path in [(student,HOME),(employer,EMP)]:
        assert 'Privé' not in who.get(path).text
    with application.db() as conn:
        conn.execute("DELETE FROM trainer_promotions WHERE trainer_id='t1'")
    assert '?noter='+item['id'] not in trainer.get('/formateur').text
    assert trainer.get(BOOK+'/'+item['id']+'/state').status_code in (403,404)


def test_publish_from_default_dashboard_has_explicit_promotion_and_term(users):
    admin,student,_,_,_=users
    for action in ('publier','retirer'):
        soup=BeautifulSoup(admin.get(INDEX).text,'html.parser')
        form=soup.select_one('.rc-publish-form [name=action][value='+action+']').find_parent('form')
        assert form['action']==INDEX+TERM
        assert admin.post(form['action'],data=fields(admin,'',action),headers=STAFF).status_code==303
        assert student.get(HOME+DOC).status_code==(200 if action=='publier' else 404)


def test_live_feedback_updates_while_signed_report_waits_for_republication(users):
    admin,student,employer,_,_=users
    release(admin)
    with application.db() as conn:
        conn.execute("UPDATE teaching_grades SET comment='Mise à jour' WHERE candidate_id='onsite' AND homework_id='Devoir initial'")
    assert 'Mise à jour' in student.get(HOME).text
    for who,path in [(student,HOME),(employer,EMP)]:
        assert 'Mise à jour' in pdf_text(who.get(path+DETAIL))
    assert 'À republier' in admin.get(INDEX+TERM).text
    release(admin)
    assert 'Mise à jour' in student.get(HOME).text
    assert 'Mise à jour' in pdf_text(student.get(HOME+DETAIL))


def test_published_marks_by_subject_then_newest_first(users):
    admin,student,_,_,_=users
    with application.db() as conn:
        conn.execute("UPDATE planning_subject_catalog SET name='Zoologie' WHERE id='s1'")
        conn.execute("UPDATE planning_subject_catalog SET name='Économie' WHERE id='s2'")
        conn.execute("UPDATE teaching_grades SET comment='' WHERE status='pending'")
    page=BeautifulSoup(student.get(HOME).text,'html.parser')
    subjects=page.select('.sr-subject')
    assert [s.select_one('summary span').contents[0].strip()
            for s in subjects]==['Économie','Zoologie']
    assert all(not s.has_attr('open') for s in subjects)
    assert [m.text for m in subjects[0].select('.sr-mark strong')]==['Evaluation collective']
    assert [m.text for m in subjects[1].select('.sr-mark strong')]==['Oral de janvier','Sport','Justificatif','Devoir initial']
    assert [m.text for m in subjects[1].select('.sr-mark b')]==['0 / 20','Dispensé','Absent','8 / 10']
    assert '10,67 / 20' in subjects[1].select_one('summary b').text
    assert 'Travail en attente' not in page.text and 'Non communiqué' not in page.text
    assert len(page.select('.sr-docs a'))==1
    assert student.get(HOME.replace('semestre=1','semestre=4')+DETAIL).status_code==404
    assert 'Aucune note publiée' in student.get(HOME.replace('semestre=1','semestre=4')).text
    assert 'data-student-prefix="/consultation-etudiant/onsite"' in admin.get('/consultation-etudiant/onsite/espace/devoirs-notes').text
