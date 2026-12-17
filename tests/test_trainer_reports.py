"""Trainer grading and semester appraisals use the same records as the PDF exports."""
from datetime import datetime
import json
import time

import pytest
from bs4 import BeautifulSoup

import teaching
from test_teaching import env as base_env, logged, portal_db
from test_gradebook import page_state, create, grades, student_mark
from test_report_cards import application, campus, client, pdf_text, INDEX, SHEET

BOOK = '/formateur/devoirs-notes'
LEGACY = BOOK + '/bulletins'
BASE = '/formateur/appreciations'
SCOPE = BASE + '?promotion=p1&semestre=1&matiere=s1'
OLD_SCOPE = SCOPE.replace(BASE, LEGACY)
HEADERS = {'X-CSRF-Token':'csrf'}


@pytest.fixture
def env(base_env,monkeypatch):
    monkeypatch.setattr(teaching,'now_paris',lambda:datetime(2027,1,16,10,tzinfo=teaching.PARIS))
    return base_env


def change(cid='c1', text='Participation constructive.', initial=''):
    return dict(id=cid, text=text, initial=initial)


def assessment(c):
    return create(c, title='Analyse de documents', evaluation_date='2026-12-14',
                  scale=10, coefficient=2).json['item']


def marks(first='c1', second='c5'):
    return [dict(id=first, score='8,5',status='graded',comment='De bons arguments.'),
            dict(id=second, score=None,status='absent',comment='')]


def submit(c, path=SCOPE, changes=None, **extra):
    data = dict(debut='2026-09-01',fin='2027-01-31',
                appreciations=[change()] if changes is None else changes)
    return c.post(path, headers=HEADERS, json=dict(data, **extra))


def test_trainer_page_filters_the_roster_and_subjects(env):
    c = logged(env)
    book = c.get(BOOK).text
    assert BASE in book and 'Ajouter des notes' in book and 'data-appraisal' not in book
    assert 'Notes et appréciations' not in book and LEGACY not in book
    assert f'href="{BOOK}" class="trainer-portal-tab is-active"' in book
    page = c.get(BASE)
    assert page.status_code == 200 and page.headers['Cache-Control']=='private, no-store'
    assert 'Semestre 1' in page.text and 'Semestre 2' in page.text
    assert 'MATIERE LOCALE' in page.text and 'Enregistrer les appréciations' in page.text
    assert f'href="{BASE}" class="trainer-portal-tab is-active"' in page.text
    assert page.text.count('data-appraisal') == 2
    for control in ('Ajouter des notes', 'Notes et appréciations', 'data-score', 'data-status',
                    'data-feedback', 'name="publish"', 'type="number"', 'Nouvelle évaluation'):
        assert control not in page.text
    assert page.text.count('data-candidate=') == 2
    for private in ['MATIERE COLLEGUE','MATIERE AUTRE','PROMOTION AUTRE','ETUDIANT C2','ETUDIANT C3','secret-social','secret-bearer']:
        assert private not in page.text
    assert c.get(OLD_SCOPE).location == SCOPE
    assert c.get(OLD_SCOPE + '&evaluation=nouvelle').location == BOOK
    assert c.get(OLD_SCOPE + '&evaluation=previous').location == BOOK
    assert 'data-score' not in c.get(SCOPE + '&evaluation=nouvelle').text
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
    res = submit(c)
    assert res.status_code == 200 and res.json['url'] == SCOPE
    assert 'Participation constructive.' in c.get(SCOPE).text
    assert not page_state(c,'trainer')['items']
    item = assessment(c)
    draft = grades(c,item,students=marks()).json['item']
    assert not draft['published']
    assert '8,5 / 10' not in c.get(SCOPE).text
    student = logged(env,'student','c1')
    assert page_state(student)['items']==[]
    assert grades(c,item,students=marks(),publish=True).status_code == 409
    assert page_state(student)['items']==[]
    published = grades(c,draft,students=marks(),publish=True).json['item']
    assert published['published'] and published['version'] == 3
    page = c.get(SCOPE).text
    assert '17,00' in page and 'Participation constructive.' in page
    assert 'De bons arguments.' not in page and 'data-score' not in page
    assert 'Participation constructive.' not in c.get(SCOPE.replace('semestre=1','semestre=2')).text
    visible = page_state(student)['items']
    assert len(visible)==1 and 'De bons arguments.' in student_mark(student,visible[0])
    assert 'Participation constructive.' not in student.get('/espace/resultats?semestre=1').text
    assert 'Participation constructive.' not in json.dumps(visible)
    updated = marks()
    updated[0]['score']=0
    assert grades(c,published,students=updated,publish=False).status_code==200
    items = page_state(c,'trainer')['items']
    assert len(items)==1 and items[0]['id']==item['id'] and items[0]['version']==4 and items[0]['published']
    assert '0,00' in c.get(BASE).text
    assert submit(c,changes=[change(text='Mieux',initial='Participation constructive.')]).status_code==200
    assert page_state(c,'trainer')['items'] == items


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


def test_only_appraisals_accepted_and_no_partial_writes(env):
    c = logged(env)
    c.get(BASE)
    evaluation = dict(title='Contrôle', evaluation_date='2026-12-14', version=0,
                      scale=10, coefficient=2, publish=True, students=marks())
    assert submit(c,OLD_SCOPE+'&evaluation=nouvelle',evaluation=evaluation).status_code==405
    assert submit(c,SCOPE+'&evaluation=nouvelle',evaluation=evaluation).status_code==400
    assert submit(c,evaluation=evaluation).status_code==400
    assert submit(c,students=marks()).status_code==400
    assert submit(c,changes=[change(),dict(change('c5'),score=14)]).status_code==400
    assert submit(c,changes=[change(),change('c5',text='x'*501)]).status_code==400
    assert submit(c,changes=[change(),change()]).status_code==409
    with env[1]() as conn:
        for table in ('report_card_comments','teaching_grades','teaching_homework','teaching_audit'):
            assert conn.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]==0


@pytest.mark.parametrize('bad', ['over','missing','scope','publish'])
def test_invalid_grade_submission_cannot_publish_or_partially_save(env,bad):
    c=logged(env)
    item = assessment(c)
    rows = marks()
    if bad == 'over': rows[0]['score'] = 11
    if bad == 'missing': rows.pop()
    if bad == 'scope': rows[1]['id'] = 'c2'
    assert grades(c,item,students=rows,publish='true' if bad=='publish' else True).status_code in (400,409)
    with env[1]() as conn:
        assert not conn.execute('SELECT * FROM teaching_grades').fetchone()
        assert tuple(conn.execute('SELECT published,version FROM teaching_homework').fetchone()) == (0,1)


def test_revocation_changed_dates_and_wrong_evaluation_block_writes(env):
    c=logged(env)
    outsider=logged(env,identity='t2')
    item=create(outsider,subject_id='s3',evaluation_date='2026-12-14').json['item']
    forged = SCOPE+'&evaluation='+item['id']
    assert 'data-score' not in c.get(forged).text
    assert submit(c,forged).status_code==400
    assert grades(c,item,students=marks(),publish=True).status_code==404
    with env[1]() as conn:
        conn.execute("INSERT INTO report_card_dates VALUES('p1','2026-09-01','2027-01-22')")
    assert submit(c).status_code==409
    assert submit(c,fin='2027-01-22').status_code==200
    with env[1]() as conn:
        conn.execute("UPDATE planning_subjects SET trainer_id='t2' WHERE id='s1'")
    assert submit(c,fin='2027-01-22').status_code==403
    assert 'Aucune matière ne vous est attribuée' in c.get(BASE).text


def test_second_year_import_publication_reaches_only_enrolled_students(env):
    c=logged(env)
    with env[1]() as conn:
        conn.execute("UPDATE promotions SET nom='BTS MCO 2ème année 2025-2027',niveau=2 WHERE id='p1'")
        conn.execute("UPDATE candidats SET rentree_annee=2025 WHERE id='c1'")
    assert 'Semestre 3' in c.get(BASE).text
    assert grades(c,assessment(c),students=marks()[:1],publish=True).status_code==200
    assert submit(c,SCOPE.replace('semestre=1','semestre=3')).status_code==200
    assert '17,00' in c.get(BASE).text
    student=logged(env,'student','c1')
    work=page_state(student)['items'][0]
    assert '?semestre=3#' in work['result_url'] and '8,5 / 10' in student_mark(student,work)
    assert page_state(logged(env,'student','c5'))['items']==[]


def test_trainer_write_to_real_bulletin_and_transcript(campus,monkeypatch):
    admin,_,sent = campus
    monkeypatch.setattr(application.app,'secret_key','offline-portal-reports-secret')
    with admin.session_transaction() as state:
        state['admin_ok']=True
    monkeypatch.setattr(teaching,'now_paris',lambda:datetime(2027,1,16,10))
    with application.db() as conn:
        teaching.schema(conn)
        conn.execute("UPDATE trainers SET password_hash='fixture-only' WHERE id='t1'")
        conn.execute("UPDATE planning_subjects SET trainer_id='' WHERE id IN (SELECT subject_id FROM planning_subject_periods WHERE period_id='p1:2')")
    c = application.app.test_client()
    with c.session_transaction() as state:
        state['_trainer_csrf']='csrf'
        state['_trainer_auth']=dict(trainer_id='t1',version=1,expires_at=time.time()+1800)
    overview = c.get('/formateur').text
    assert overview.count('href="'+BASE+'"') >= 2 and overview.count('href="'+BOOK+'"') >= 2
    assert 'Notes et appréciations' not in overview and LEGACY not in overview
    trainer_page = BeautifulSoup(overview, 'html.parser')
    admin_page = BeautifulSoup(admin.get(INDEX).data, 'html.parser')
    for logo in (trainer_page.select_one('#academy-header .academy-full-logo'),
                 admin_page.select_one('.workspace-brand .academy-full-logo')):
        assert logo['src'] == '/static/academy-official-logo.png'
    assert 'Semestre 3' not in c.get(BASE).text
    assert submit(c,SCOPE.replace('semestre=1','semestre=3')).status_code==403
    assert grades(c,assessment(c),students=marks('onsite','remote'),publish=True).status_code==200
    assert submit(c,changes=[change('onsite')]).status_code==200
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
    assert '<fieldset disabled' in page.text or 'Ouverture le ' in page.text or 'Saisie terminée le ' in page.text
    assert submit(admin,changes=[change('onsite')]).status_code==403
    assert create(admin, evaluation_date='2026-12-14').status_code==403
    with application.db() as conn:
        assert not conn.execute('SELECT * FROM report_card_comments').fetchone()
        assert not conn.execute('SELECT * FROM teaching_grades').fetchone()
    assert not sent


def test_three_week_window_including_limits(env,monkeypatch):
    c=logged(env)
    for when in [datetime(2027,1,9,23,59),datetime(2027,2,1)]:
        monkeypatch.setattr(teaching,'now_paris',lambda:when)
        assert 'data-appraisal' not in c.get(SCOPE).text
        assert submit(c).status_code==403
    for today in (10,31):
        monkeypatch.setattr(teaching,'now_paris',lambda:datetime(2027,1,today))
        assert 'data-appraisal' in c.get(SCOPE).text
        assert submit(c,changes=[change(text=str(today), initial='' if today==10 else '10')]).status_code==200
