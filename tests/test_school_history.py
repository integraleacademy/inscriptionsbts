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
