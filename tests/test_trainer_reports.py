"""Trainer grading and semester appraisals use the same records as the PDF exports."""
from datetime import datetime
import json
import time
from urllib.parse import parse_qs, urlparse

import pytest

import teaching
from test_teaching import env, logged, portal_db
from test_gradebook import page_state, create
from test_report_cards import application, campus, client, pdf_text, INDEX, SHEET

BASE = '/formateur/devoirs-notes/bulletins'
SCOPE = BASE + '?promotion=p1&semestre=1&matiere=s1'
NEW = SCOPE + '&evaluation=nouvelle'
HEADERS = {'X-CSRF-Token':'csrf'}


def change(cid='c1', text='Participation constructive.', initial=''):
    return dict(id=cid, text=text, initial=initial)


def grades(first='c1', second='c5', **kwargs):
    evaluation = dict(title='Analyse de documents', evaluation_date='2026-12-14', version=0,
        scale=10, coefficient=2, publish=False, students=[
            dict(id=first, score='8,5',status='graded',comment='De bons arguments.'),
            dict(id=second, score=None,status='absent',comment='')])
    return dict(evaluation, **kwargs)


def submit(c, path=SCOPE, changes=None, **extra):
    data = dict(debut='2026-09-01',fin='2027-01-31',
                appreciations=[change()] if changes is None else changes)
    return c.post(path, headers=HEADERS, json=dict(data, **extra))


def test_trainer_page_filters_the_roster_and_subjects(env):
    c = logged(env)
    assert BASE in c.get('/formateur/devoirs-notes').text
    page = c.get(BASE)
    assert page.status_code == 200 and page.headers['Cache-Control']=='private, no-store'
    assert 'Semestre 1' in page.text and 'Semestre 2' in page.text
    assert 'MATIERE LOCALE' in page.text and 'Ajouter des notes' in page.text
    assert page.text.count('data-candidate=') == 2
    for private in ['MATIERE COLLEGUE','MATIERE AUTRE','PROMOTION AUTRE','ETUDIANT C2','ETUDIANT C3','secret-social','secret-bearer']:
        assert private not in page.text
    assert c.get(NEW).status_code==200
    assert env[0].test_client().get(BASE).headers['Location']=='/formateur/connexion'
    assert logged(env,'student','c1').post(SCOPE,headers=HEADERS,json={}).status_code==401
    assert BASE not in logged(env,'student','c1').get('/espace/devoirs-notes').text
    assert c.post(SCOPE,json={}).status_code == 403
    for path in (SCOPE.replace('s1','s3'),SCOPE.replace('p1','p2'),SCOPE.replace('semestre=1','semestre=3')):
        assert c.get(path).status_code==403
        assert submit(c,path).status_code==403
    for cid in ['c2','c3','c4','c6','c7','c8']:
        assert submit(c,changes=[change(cid)]).status_code==409
    assert submit(c,changes=[change(text='x'*501)]).status_code==400


def test_private_draft_then_publish_and_revise_without_creating_another_grade(env):
    c = logged(env)
    res = submit(c, NEW, evaluation=grades())
    assert res.status_code==200
    url = res.json['url']
    hid = parse_qs(urlparse(url).query)['evaluation'][0]
    draft = c.get(url).text
    assert 'De bons arguments.' in draft and 'Participation constructive.' in draft
    assert '8,5 / 10' not in c.get(SCOPE).text
    student = logged(env,'student','c1')
    assert page_state(student)['items']==[]
    assert submit(c,url,[],evaluation=grades(version=1,publish=True)).status_code==409
    assert submit(c,url,[],evaluation=grades(version=2,publish=True)).status_code==200
    assert '17,00' in c.get(SCOPE).text
    assert 'Participation constructive.' not in c.get(SCOPE.replace('semestre=1','semestre=2')).text
    visible = page_state(student)['items']
    assert len(visible)==1 and visible[0]['grades'][0]['comment']=='De bons arguments.'
    assert 'Participation constructive.' not in json.dumps(visible)
    assert submit(c,url,[],evaluation=grades(version=3,publish=False)).status_code==409
    updated = grades(version=3,publish=True)
    updated['students'][0]['score']=0
    assert submit(c,url,[],evaluation=updated).status_code==200
    items = page_state(c,'trainer')['items']
    assert len(items)==1 and items[0]['id']==hid and items[0]['version']==4
    assert '0,00' in c.get(BASE).text


def test_two_teachers_keep_each_others_work_and_the_overall_appraisal(env):
    owner = logged(env)
    colleague = logged(env,identity='t2')
    owner.get(BASE)
    with env[1]() as conn:
        conn.execute("""INSERT INTO report_card_comments VALUES('p1','2026-09-01',1,'c1','Direction','{}',1)""")
    assert submit(owner).status_code==200
    other = SCOPE.replace('s1','s3')
    assert submit(colleague,other,[change(text='Avis du collègue')]).status_code==200
    assert submit(owner,changes=[change(text='Ancienne page')]).status_code==409
    assert submit(owner,changes=[change(text='Mieux',initial='Participation constructive.')]).status_code==200
    assert 'Avis du collègue' not in owner.get(BASE).text
    assert 'Direction' not in owner.get(BASE).text
    assert 'Mieux' not in colleague.get(other).text
    with env[1]() as conn:
        row=conn.execute('SELECT * FROM report_card_comments').fetchone()
        assert row['overall']=='Direction' and row['version']==4
        assert json.loads(row['subjects'])=={'s1':'Mieux','s3':'Avis du collègue'}
    assert submit(colleague,SCOPE).status_code==403
    assert submit(owner,changes=[change(text='',initial='Mieux')]).status_code==200
    assert 'Avis du collègue' in colleague.get(other).text


@pytest.mark.parametrize('bad', ['outside','over','missing','scope'])
def test_all_changes_roll_back_if_one_grade_is_invalid(env,bad):
    c=logged(env)
    item=grades(publish=True)
    if bad=='outside': item['evaluation_date']='2027-02-01'
    if bad=='over': item['students'][0]['score']=11
    if bad=='missing': item['students'].pop()
    if bad=='scope': item['students'][1]['id']='c2'
    assert submit(c,NEW,evaluation=item).status_code in (400,409)
    with env[1]() as conn:
        for table in ('report_card_comments','teaching_grades','teaching_homework','teaching_audit'):
            assert conn.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]==0


def test_revocation_changed_dates_and_wrong_evaluation_block_writes(env):
    c=logged(env)
    outsider=logged(env,identity='t2')
    item=create(outsider,subject_id='s3',evaluation_date='2026-12-14').json['item']
    forged = SCOPE+'&evaluation='+item['id']
    assert c.get(forged).status_code==404
    assert submit(c,forged,evaluation=grades()).status_code==404
    with env[1]() as conn:
        conn.execute("INSERT INTO report_card_dates VALUES('p1','2026-09-01','2027-01-07')")
    assert submit(c).status_code==409
    assert submit(c,fin='2027-01-07').status_code==200
    with env[1]() as conn:
        conn.execute("UPDATE planning_subjects SET trainer_id='t2' WHERE id='s1'")
    assert submit(c,NEW,evaluation=grades()).status_code==403
    assert 'Aucune matière ne vous est attribuée' in c.get(BASE).text


def test_second_year_import_publication_reaches_only_enrolled_students(env):
    c=logged(env)
    with env[1]() as conn:
        conn.execute("UPDATE promotions SET nom='BTS MCO 2ème année 2025-2027',niveau=2 WHERE id='p1'")
        conn.execute("UPDATE candidats SET rentree_annee=2025 WHERE id='c1'")
    assert 'Semestre 3' in c.get(BASE).text
    evaluation=grades(publish=True)
    evaluation['students'].pop()
    assert submit(c,NEW.replace('semestre=1','semestre=3'),evaluation=evaluation).status_code==200
    assert page_state(logged(env,'student','c1'))['items'][0]['grades'][0]['score']==8.5
    assert page_state(logged(env,'student','c5'))['items']==[]


def test_trainer_write_to_real_bulletin_and_transcript(campus,monkeypatch):
    admin,_,sent = campus
    monkeypatch.setattr(application.app,'secret_key','offline-portal-reports-secret')
    with admin.session_transaction() as state:
        state['admin_ok']=True
    monkeypatch.setattr(teaching,'now_paris',lambda:datetime(2026,12,16,10))
    with application.db() as conn:
        teaching.schema(conn)
        conn.execute("UPDATE trainers SET password_hash='fixture-only' WHERE id='t1'")
        conn.execute("UPDATE planning_subjects SET trainer_id='' WHERE id IN (SELECT subject_id FROM planning_subject_periods WHERE period_id='p1:2')")
    c = application.app.test_client()
    with c.session_transaction() as state:
        state['_trainer_csrf']='csrf'
        state['_trainer_auth']=dict(trainer_id='t1',version=1,expires_at=time.time()+1800)
    assert BASE in c.get('/formateur').text
    assert 'Semestre 3' not in c.get(BASE).text
    assert submit(c,NEW.replace('semestre=1','semestre=3')).status_code==403
    assert submit(c,NEW,[change('onsite')],evaluation=grades('onsite','remote',publish=True)).status_code==200
    bulletin = pdf_text(admin.get(INDEX+'/bulletin.pdf'+SHEET))
    detail = pdf_text(admin.get(INDEX+'/releve.pdf'+SHEET))
    assert '17,00' in bulletin and 'Participation constructive.' in bulletin
    assert 'De bons arguments.' not in bulletin and 'De bons arguments.' in detail
    assert 'Participation constructive.' not in detail
    assert 'Participation constructive.' not in admin.get(INDEX+SHEET.replace('onsite','remote')).text
    assert 'Participation constructive.' not in admin.get(INDEX+SHEET.replace('semestre=1','semestre=2')).text
    assert not sent


def test_administrator_can_preview_but_not_write_as_trainer(campus,monkeypatch):
    admin,_,sent = campus
    monkeypatch.setattr(application.app,'secret_key','offline-portal-preview-secret')
    with admin.session_transaction() as state:
        state['admin_ok']=True
        state['_trainer_csrf']='csrf'
    assert admin.post('/admin/formateurs/t1/espace', data={'csrf_token':'csrf'}).status_code==303
    page=admin.get(BASE)
    assert page.status_code==200 and 'Consultation administrateur' in page.text
    assert '<fieldset disabled' in page.text
    assert submit(admin,NEW,[change('onsite')],evaluation=grades('onsite','remote',publish=True)).status_code==403
    with application.db() as conn:
        assert not conn.execute('SELECT * FROM report_card_comments').fetchone()
        assert not conn.execute('SELECT * FROM teaching_grades').fetchone()
    assert not sent
