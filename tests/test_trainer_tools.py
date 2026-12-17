"""Autosave never publishes. An AI suggestion is not a recorded appraisal."""
import json
import re
import subject_references
from test_teaching import logged, portal_db
from test_trainer_reports import env, base_env
from test_gradebook import grades, create, page_state, student_mark
from test_report_appreciations import answer
from test_trainer_reports import (BOOK, HEADERS, BASE, SCOPE, change, assessment,
                                  submit, marks)


def test_draft_is_private_even_for_an_already_published_assignment(env):
    teacher=logged(env)
    item=grades(teacher,assessment(teacher),students=marks(),publish=True).json['item']
    endpoint=BOOK+'/'+item['id']
    data=dict(version=item['version'],rows=[dict(id='c1',status='graded',score='9',comment='Privé')])
    assert teacher.post(endpoint+'/brouillon',json=data).status_code==403
    response=teacher.post(endpoint+'/brouillon',json=data,headers=HEADERS)
    assert response.status_code==200
    assert teacher.post(endpoint+'/brouillon',json=data,headers=HEADERS).status_code==409
    draft=teacher.get(endpoint+'/state').json['item']['draft']
    assert draft['rows']==data['rows'] and draft['revision']==response.json['revision']
    assert logged(env,identity='t2').get(endpoint+'/state').status_code==404
    assert create(teacher,id=item['id'],version=item['version']).status_code==409
    student=logged(env,role='student',identity='c1')
    assert 'Privé' not in str(page_state(student))
    mark=student_mark(student,page_state(student)['items'][0])
    assert '8,5 / 10' in mark and 'Privé' not in mark
    assert grades(teacher,item,students=marks()).status_code==409
    rows=data['rows']+[marks()[1]]
    assert grades(teacher,item,students=rows,revision=draft['revision']).status_code==200
    assert teacher.get(endpoint+'/state').json['item']['draft'] is None
    assert '9 / 10' in student_mark(student,page_state(student)['items'][0])
    assert teacher.post(endpoint+'/brouillon',json=data,headers=HEADERS).status_code==409


def test_recover_appraisal_clear_and_handle_conflicting_tabs(env):
    trainer=logged(env)
    path=SCOPE.replace(BASE,BASE+'/brouillon')
    response=submit(trainer,path)
    assert response.status_code==200
    draft=json.loads(re.search('id="trp-draft">(.*?)</script>',trainer.get(SCOPE).text).group(1))
    assert draft['rows']==[change()] and draft['revision']==response.json['revision']
    with env[1]() as conn:
        assert not conn.execute('SELECT * FROM report_card_comments').fetchall()
    assert submit(trainer).status_code==409
    assert submit(trainer,path,revision=draft['revision'],changes=[]).json['revision']==''
    assert submit(trainer,path,changes=[change('outside')]).status_code==409
    assert submit(trainer).status_code==200
    assert submit(trainer,path).status_code==409
    assert 'id="trp-draft">null' in trainer.get(SCOPE).text


def test_suggestion_is_scoped_redacted_and_optional(env,monkeypatch):
    trainer=logged(env)
    calls=[]
    def provider(key,*,payload):
        calls.append(payload['input'])
        return answer('Proposition à relire.')
    monkeypatch.setattr(subject_references,'provider',provider)
    monkeypatch.setattr(subject_references,'api_key',lambda *args:'test')
    assert grades(trainer,assessment(trainer),students=marks(),publish=True).status_code==200
    path=SCOPE.replace(BASE,BASE+'/proposer')
    data=dict(debut='2026-09-01',fin='2027-01-31',id='c1',text='Travail soigné.',consent=True)
    assert trainer.post(path,headers=HEADERS,json=dict(data,consent=False)).status_code==403
    assert trainer.post(path,headers=HEADERS,json=dict(data,id='outside')).status_code==403
    response=trainer.post(path,headers=HEADERS,json=data)
    assert response.status_code==200 and response.json['text']=='Proposition à relire.'
    assert len(calls)==1 and 'Travail soigné' in calls[0] and 'De bons arguments' in calls[0]
    assert 'c1' not in calls[0] and 'c5' not in calls[0]
    assert 'Proposition à relire' not in trainer.get(SCOPE).text
    with env[1]() as conn:
        assert not conn.execute('SELECT * FROM report_card_comments').fetchall()
