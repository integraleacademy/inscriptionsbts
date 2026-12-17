"""Private, server-backed notes in all three portals, including the test profiles."""
from datetime import datetime
import time
from types import SimpleNamespace

import pytest
import personal_memos
from test_school_results import application, campus, client, reports, users

STUDENT = '/espace/pense-betes'
TRAINER = '/formateur/pense-betes'
COMPANY = '/entreprise/pense-betes'
NEW = dict(action='create', kind='note', body='Ma note personnelle', color='sun')
TOKEN = {'X-CSRF-Token':'memo-token'}


@pytest.fixture
def accounts(users):
    for person, key in zip(users[1:4], ('_candidate_access_csrf','_company_csrf','_trainer_csrf')):
        with person.session_transaction() as state:
            state[key] = TOKEN['X-CSRF-Token']
    return users


def submit(person, path, data, expected=200):
    response = person.post(path,json=data,headers=TOKEN)
    assert response.status_code == expected
    return response.get_json(silent=True)


def change(item, action, **kwargs):
    return dict(action=action,id=item['id'],version=item['version'],**kwargs)


def test_accounts_cannot_read_or_change_each_others_notes(accounts):
    admin,student,company,trainer,sent = accounts
    for person,path in [(student,STUDENT),(trainer,TRAINER),(company,COMPANY)]:
        assert admin.get(path).status_code==403
        assert person.get(path).json['items']==[]
        assert person.post(path,json=NEW).status_code==403
        data=submit(person,path,dict(NEW,body=path))
        assert len(data['items'])==1 and data['items'][0]['body']==path
        response=person.get(path)
        assert response.json['items']==data['items'] and 'no-store' in response.headers['Cache-Control']
        assert person.get(path,headers={'X-CSRF-Token':'stale-page'}).status_code==403
        assert response.vary and 'Cookie' in response.vary
        assert person.get(path+'?owner_id=remote').status_code==400
        assert all(person.get(other).status_code==403 for other in (TRAINER,COMPANY,STUDENT) if other!=path)
    foreign = student.get(STUDENT).json['items'][0]
    submit(trainer,TRAINER,change(foreign,'delete'),404)
    submit(company,COMPANY,change(foreign,'delete'),404)
    with student.session_transaction() as state:
        state['_student_auth']=dict(account_id='remote',candidate_id='remote',version=1,expires_at=time.time()+1800)
    assert student.get(STUDENT).json['items']==[]
    submit(student,STUDENT,change(foreign,'delete'),404)
    assert not sent


def test_private_notes_are_excluded_from_all_admin_previews(accounts):
    admin,student,company,trainer,sent=accounts
    for person,path in [(student,STUDENT),(trainer,TRAINER),(company,COMPANY)]:
        submit(person,path,NEW)
    with admin.session_transaction() as state:
        state['_trainer_preview']=dict(trainer_id='t1',version=1,name='Alex',expires_at=time.time()+600)
    for path in ['/consultation-etudiant/onsite/espace/mon-dossier','/formateur','/entreprise/consultation/co']:
        page=admin.get(path,follow_redirects=True)
        assert page.status_code==200
        assert 'data-memo-api' not in page.text and 'data-memo-csrf' not in page.text
        assert NEW['body'] not in page.text
    assert admin.get(TRAINER).status_code==403
    assert admin.get('/consultation-etudiant/onsite'+STUDENT).status_code==404
    assert not sent


def test_task_edit_check_reopen_conflict_and_delete(accounts):
    _,student,_,_,_=accounts
    note=submit(student,STUDENT,dict(NEW,kind='task'))['items'][0]
    updated=submit(student,STUDENT,change(note,'edit',kind='task',color='mint',body='Lire le cours'))['items'][0]
    assert updated['body']=='Lire le cours' and updated['color']=='mint'
    submit(student,STUDENT,change(note,'delete'),409)
    done=submit(student,STUDENT,change(updated,'check',done=True))['items'][0]
    assert student.get(STUDENT).json['items'][0]['done']
    reopened=submit(student,STUDENT,change(done,'check',done=False))['items'][0]
    assert not reopened['done']
    assert submit(student,STUDENT,change(reopened,'delete'))['items']==[]
    submit(student,STUDENT,change(reopened,'delete'),404)


@pytest.mark.parametrize('kind',['reminder','task'])
def test_paris_reminders_become_due_can_be_snoozed_and_completed(accounts,monkeypatch,kind):
    _,_,_,trainer,sent=accounts
    at=int(datetime(2030,7,5,9,30,tzinfo=personal_memos.PARIS).timestamp())
    now=at-30
    monkeypatch.setattr(personal_memos,'time',SimpleNamespace(time=lambda:now))
    new=submit(trainer,TRAINER,dict(NEW,kind=kind,when='2030-07-05T09:30'))
    assert new['due']==0 and new['upcoming']==at
    now=at
    alerts=trainer.get(TRAINER+'?alerts=1')
    assert alerts.json['due']==1 and 'items' not in alerts.json and NEW['body'] not in alerts.text
    now+=17
    later=submit(trainer,TRAINER,change(new['items'][0],'snooze'))
    assert later['due']==0 and later['upcoming']==now+600 and later['items'][0]['when'].endswith('09:40')
    item=later['items'][0]
    later=submit(trainer,TRAINER,change(item,'edit',kind=kind,body='Oral',color='mint',when=item['when']))
    assert later['upcoming']==now+600
    now+=900
    assert trainer.get(TRAINER).json['due']==1
    done=submit(trainer,TRAINER,change(later['items'][0],'check',done=True))
    assert done['due']==0 and done['upcoming'] is None
    assert not sent


def test_memo_validation_and_expiry(accounts):
    _,student,company,trainer,_=accounts
    for bad in [dict(body='   '),dict(body='a'*2001),dict(color='orange'),
                dict(kind='reminder'),dict(kind='reminder',when='2000-01-01T10:00'),
                dict(kind='reminder',when='2030-03-31T02:30'),dict(kind='task',when='2030-01-01'),
                dict(kind='note',when='2030-01-01T09:00'),dict(kind='other')]:
        submit(student,STUDENT,dict(NEW,**bad),400)
    assert student.get(STUDENT).json['items']==[]
    with application.db() as conn:
        conn.execute("UPDATE student_accounts SET version=version+1 WHERE id='onsite'")
        conn.execute("UPDATE trainers SET active=0 WHERE id='t1'")
        conn.execute("UPDATE companies SET active=0 WHERE id='co'")
    for person,path in [(student,STUDENT),(trainer,TRAINER),(company,COMPANY)]:
        assert person.get(path).status_code==403
        submit(person,path,NEW,403)
