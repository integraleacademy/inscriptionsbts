"""Private AI assessments. All students and provider replies are fictitious."""
from io import BytesIO
import json
from zipfile import ZipFile

from bs4 import BeautifulSoup
import pytest
from pypdf import PdfReader

from planning import PlanningError
import subject_references
from test_report_cards import (application, client, campus, reports, INDEX, SHEET, TERM,
                               DATES, APPRAISAL, pdf_text)


def answer(text):
    return {'status': 'completed', 'output': [{'type': 'message', 'content': [
        {'type': 'output_text', 'text': json.dumps({'appreciation': text})}]}]}


@pytest.fixture
def ai(reports, monkeypatch):
    requests = []
    monkeypatch.setenv('OPENAI_API_KEY', 'local-test')
    def fake(key, *, payload):
        assert key == 'local-test'
        requests.append(payload)
        return answer('Bilan fictif ' + str(len(requests)))
    monkeypatch.setattr(subject_references, 'provider', fake)
    return (*reports, requests)


def jobs(response):
    return {element['data-person']: dict(DATES, action='synthese', empreinte=element['data-input'])
            for element in BeautifulSoup(response.text, 'html.parser').select('[data-input]')}


def test_published_results_and_all_feedback_in_a_single_anonymous_request(ai):
    c, h, sent, requests = ai
    with application.db() as conn:
        conn.execute("""UPDATE teaching_grades SET comment='Camille ALPHA, réviser le vocabulaire. Alex PROF 06 01 02 03 04 test@example.test'
                     WHERE homework_id='Evaluation collective'""")
        conn.execute("""UPDATE planning_subject_diplomas SET data='{"coefficient":1.5}' WHERE subject_id='s1' AND diploma_code='MCO'""")
        conn.execute("""UPDATE planning_subject_diplomas SET data='{"coefficient":3}' WHERE subject_id='s2' AND diploma_code='MCO'""")
    # When auto is enabled, saving a subject must not pin the old text as a manual verdict.
    assert c.post(INDEX+SHEET, headers=h, data=dict(APPRAISAL, automatique='1')).status_code == 303
    job = jobs(c.get(INDEX+SHEET))['onsite']
    assert not requests
    reply = c.post(INDEX+SHEET, headers=h, data=job)
    assert reply.json == {'appreciation':'Bilan fictif 1'} and reply.headers['Cache-Control']=='private, no-store'
    assert len(requests) == 1 and not sent
    payload = requests[0]
    assert payload['store'] is False
    data = json.loads(payload['input'])
    assert data['moyenne_generale_sur_20'] == 16.89
    subjects = {s['matiere']: s for s in data['matieres']}
    assert subjects['Anglais']['appreciation'] == 'Très bon semestre'
    assert 'réviser le vocabulaire' in subjects['Anglais']['evaluations'][0]['commentaire']
    assert subjects['Culture générale']['appreciation'] == 'Participation active'
    assert subjects['Culture générale']['coefficient_matiere'] == 1.5
    assert [g['note'] for s in data['matieres'] for g in s['evaluations'] if 'note' in g] == [20, 8, 0]
    assert payload['input'].count('Avis individuel') == 5
    for private in ['Camille', 'ALPHA', 'BÊTA', 'Alex', 'PROF', '06 01', '@example', 'onsite',
                    'Confidentiel', 'Bilan positif', 'Semestre suivant', 'Autre année', 'Autre groupe']:
        assert private not in payload['input']
    assert 'Bilan fictif 1' in c.get(INDEX+SHEET).text
    assert 'Bilan fictif 1' in pdf_text(c.get(INDEX+'/bulletin.pdf'+SHEET))
    assert 'Bilan fictif 1' not in pdf_text(c.get(INDEX+'/releve.pdf'+SHEET))
    assert c.post(INDEX+SHEET, headers=h, data=job).json == reply.json
    assert not jobs(c.get(INDEX+SHEET))
    assert len(requests)==1
    with application.db() as conn:
        row=conn.execute('SELECT * FROM report_card_comments').fetchone()
        assert row['overall']=='' and row['version']==1


def test_recompute_after_grade_feedback_or_coefficient_and_preserve_manual(ai):
    c,h,_,requests = ai
    for i, change in enumerate([
        "UPDATE teaching_grades SET score=9 WHERE candidate_id='onsite' AND homework_id='Devoir initial'",
        "UPDATE teaching_grades SET comment='Excellent oral' WHERE candidate_id='onsite' AND homework_id='Oral de janvier'",
        """UPDATE planning_subject_diplomas SET data='{"coefficient":4}' WHERE subject_id='s2' AND diploma_code='MCO'""",
        """INSERT INTO report_card_comments VALUES('p1','2026-09-01',1,'onsite','','{"s2":"Travail très précis"}',1)"""
    ], 1):
        job = jobs(c.get(INDEX+SHEET))['onsite']
        assert c.post(INDEX+SHEET, headers=h, data=job).json['appreciation'] == 'Bilan fictif '+str(i)
        with application.db() as conn:
            conn.execute(change)
        assert c.post(INDEX+SHEET, headers=h, data=job).status_code == 409
        assert 'Bilan fictif' not in c.get(INDEX+SHEET).text
    assert c.post(INDEX+SHEET, headers=h, data=dict(APPRAISAL,version='1')).status_code == 303
    with application.db() as conn:
        conn.execute("UPDATE teaching_grades SET score=6 WHERE status='graded'")
    assert not jobs(c.get(INDEX+SHEET))
    assert 'Bilan positif' in pdf_text(c.get(INDEX+'/bulletin.pdf'+SHEET))
    assert len(requests)==4


def test_empty_term_and_purely_qualitative_appreciations(ai):
    c,h,_,requests = ai
    with application.db() as conn:
        conn.execute("UPDATE teaching_grades SET status='absent',score=NULL,comment=''")
    assert not jobs(c.get(INDEX+SHEET))
    assert c.post(INDEX+SHEET, headers=h, data=dict(DATES,action='synthese',empreinte='fake')).status_code==409
    assert not requests
    assert c.post(INDEX+SHEET,headers=h,data=dict(APPRAISAL,generale='')).status_code==303
    job=jobs(c.get(INDEX+SHEET))['onsite']
    assert c.post(INDEX+SHEET,headers=h,data=job).status_code==200
    data=json.loads(requests[0]['input'])
    assert data['moyenne_generale_sur_20'] is None
    assert all(s['appreciation'] and not s['evaluations'] for s in data['matieres'])


def test_batch_and_direct_download_prepare_before_export(ai):
    c,h,sent,requests=ai
    assert c.get(INDEX+'/bulletin.pdf'+SHEET).status_code==303
    batch=INDEX+'/promotion.zip'+TERM
    missing=jobs(c.get(batch,follow_redirects=True))
    assert set(missing)=={'onsite','remote'} and not requests
    for cid,job in missing.items():
        assert c.post(INDEX+TERM+'&etudiant='+cid,headers=h,data=job).status_code==200
    with ZipFile(BytesIO(c.get(batch).data)) as archive:
        texts = [PdfReader(BytesIO(archive.read(name))).pages[0].extract_text() for name in archive.namelist()]
    assert len(texts)==2 and len(requests)==2 and not sent
    assert all(sum('Bilan fictif '+str(i) in t for t in texts)==1 for i in [1,2])


def test_generation_is_admin_only_with_csrf_and_current_scope(ai):
    c,h,_,requests=ai
    job = jobs(c.get(INDEX+SHEET))['onsite']
    assert application.app.test_client().post(INDEX+SHEET,headers=h,data=job).status_code==403
    assert c.post(INDEX+SHEET,data=job).status_code==400
    assert c.post(INDEX+SHEET.replace('p1','p2'),headers=h,data=job).status_code==404
    assert c.post(INDEX+SHEET.replace('onsite','remote'),headers=h,data=job).status_code==409
    assert c.post(INDEX+SHEET,headers=h,data=dict(job,fin='2027-01-19')).status_code==409
    assert not requests


def test_concurrent_trainer_writes_are_unblocked_and_stale_generation_is_discarded(ai,monkeypatch):
    c,h,_,_=ai
    job = jobs(c.get(INDEX+SHEET))['onsite']
    def provider(*args,**kwargs):
        assert c.post(INDEX+SHEET,headers=h,data=job).status_code==202
        with application.db() as conn:
            conn.execute("UPDATE teaching_grades SET score=7 WHERE homework_id='Devoir initial'")
        return answer('Obsolète')
    monkeypatch.setattr(subject_references,'provider',provider)
    assert c.post(INDEX+SHEET,headers=h,data=job).status_code==409
    assert 'Obsolète' not in c.get(INDEX+SHEET).text
    with application.db() as conn:
        assert not conn.execute('SELECT * FROM report_card_ai').fetchall()


def test_unavailable_or_invalid_provider_preserves_the_original_records(ai,monkeypatch):
    c,h,_,_=ai
    job = jobs(c.get(INDEX+SHEET))['onsite']
    def offline(*args,**kwargs):
        raise PlanningError('Indisponible',status=502)
    for result in (offline,lambda *a,**kw:answer(''),lambda *a,**kw:answer('<b>invalide</b>'),
                   lambda *a,**kw:{'status':'incomplete'}):
        monkeypatch.setattr(subject_references, 'provider', result)
        assert c.post(INDEX+SHEET,headers=h,data=job).status_code==502
    assert 'Bulletin scolaire' in pdf_text(c.get(INDEX+'/bulletin.pdf'+SHEET+'&sans_ia=1'))
    assert jobs(c.get(INDEX+SHEET))['onsite']==job
    with application.db() as conn:
        assert not conn.execute('SELECT * FROM report_card_ai').fetchall()
        assert not conn.execute('SELECT * FROM report_card_comments').fetchall()


def test_settings_example_is_fixed_and_never_uses_the_roster(ai):
    c,h,sent,requests=ai
    url=INDEX+'/exemple'
    assert application.app.test_client().post(url,headers=h).status_code==403
    assert c.post(url).status_code==400
    assert 'Tester l’IA sur un bulletin fictif' in c.get('/admin/parametres').text
    response=c.post(url,headers=h,json={'instructions':'Saisie arbitraire'})
    assert response.json=={'appreciation':'Bilan fictif 1'}
    assert c.post(url,headers=h).status_code==429
    assert not sent and len(requests)==1
    assert 'Saisie arbitraire' not in requests[0]['input'] and 'Avis individuel' not in requests[0]['input']
    assert jobs(c.get(INDEX+SHEET))['onsite']


PROPOSE = dict(DATES, action='proposer', version='0', matiere_s1='', matiere_s2='', automatique='1')


def test_manual_generation_with_one_note_and_no_subject_feedback(ai):
    c, h, sent, requests = ai
    with application.db() as conn:
        conn.execute("UPDATE teaching_grades SET comment=''")
        conn.execute("UPDATE teaching_homework SET published=(id='Oral de janvier')")
    assert 'Générer maintenant' in c.get(INDEX+SHEET).text
    job = jobs(c.get(INDEX+SHEET))['onsite']
    # Even with a cached result the button must produce another proposal.
    assert c.post(INDEX+SHEET, headers=h, data=job).json['appreciation']=='Bilan fictif 1'
    assert not jobs(c.get(INDEX+SHEET))
    preview = c.post(INDEX+SHEET, headers=h, data=PROPOSE)
    assert preview.status_code == 200 and preview.json['appreciation']=='Bilan fictif 2'
    assert preview.headers['Cache-Control']=='private, no-store'
    entries = json.loads(requests[-1]['input'])['matieres']
    assert len(entries)==1 and entries[0]['evaluations'][0]['note']==0
    assert not entries[0]['appreciation'] and not sent
    assert 'Bilan fictif 1' in pdf_text(c.get(INDEX+'/bulletin.pdf'+SHEET))
    accept = dict(PROPOSE, action='retenir', proposition=preview.json['proposition'])
    assert c.post(INDEX+SHEET, headers=h, data=accept).json=={'saved':True}
    assert 'Bilan fictif 2' in pdf_text(c.get(INDEX+'/bulletin.pdf'+SHEET))
    assert not jobs(c.get(INDEX+SHEET)) and len(requests)==2
    assert c.post(INDEX+SHEET, headers=h, data=accept).status_code==409
    with application.db() as conn:
        conn.execute("UPDATE teaching_homework SET published=1 WHERE id='Devoir initial'")
    assert jobs(c.get(INDEX+SHEET))['onsite']


def test_manual_preview_uses_unsaved_feedback_even_on_a_blank_report(ai):
    c, h, _, requests = ai
    with application.db() as conn:
        conn.execute('UPDATE teaching_homework SET published=0')
    assert 'Générer maintenant' in c.get(INDEX+SHEET).text
    assert c.post(INDEX+SHEET, headers=h, data=PROPOSE).status_code==422
    assert not requests
    fields = dict(PROPOSE, matiere_s1='Camille, des arguments très précis.', generale='Texte privé')
    preview = c.post(INDEX+SHEET, headers=h, data=fields)
    assert preview.json['appreciation']=='Bilan fictif 1'
    assert not any(word in requests[0]['input'] for word in ('Camille','Texte privé','Confidentiel'))
    data = json.loads(requests[0]['input'])
    assert data['moyenne_generale_sur_20'] is None and len(data['matieres'])==1
    assert 'arguments très précis' in data['matieres'][0]['appreciation']
    assert data['matieres'][0]['evaluations']==[]
    with application.db() as conn:
        assert not conn.execute('SELECT * FROM report_card_comments').fetchall()
        assert not conn.execute('SELECT * FROM report_card_ai').fetchall()
    accept = dict(fields, action='retenir', proposition=preview.json['proposition'])
    assert c.post(INDEX+SHEET, headers=h, data=accept).json=={'saved':True}
    assert 'Bilan fictif 1' in pdf_text(c.get(INDEX+'/bulletin.pdf'+SHEET))
    assert len(requests)==1
    with application.db() as conn:
        row = conn.execute('SELECT * FROM report_card_comments').fetchone()
        assert json.loads(row['subjects'])['s1']==fields['matiere_s1'] and not row['overall']


def test_explicit_acceptance_only_for_a_personalised_summary(ai):
    c, h, _, requests = ai
    assert c.post(INDEX+SHEET, headers=h, data=APPRAISAL).status_code==303
    fields = dict(APPRAISAL, action='proposer', version='1')
    preview = c.post(INDEX+SHEET, headers=h, data=fields)
    assert preview.status_code==200 and 'Bilan positif' not in requests[0]['input']
    assert 'Bilan positif' in pdf_text(c.get(INDEX+'/bulletin.pdf'+SHEET))
    accept = dict(fields, action='retenir', proposition=preview.json['proposition'])
    assert c.post(INDEX+SHEET, headers=h, data=accept).json=={'saved':True}
    with application.db() as conn:
        conn.execute('UPDATE teaching_grades SET score=9 WHERE status="graded"')
    assert not jobs(c.get(INDEX+SHEET)) and len(requests)==1
    assert 'Bilan fictif 1' in pdf_text(c.get(INDEX+'/bulletin.pdf'+SHEET))


def test_manual_proposal_checks_permissions_scope_and_grades_before_saving(ai,monkeypatch):
    c,h,_,requests=ai
    assert application.app.test_client().post(INDEX+SHEET,headers=h,data=PROPOSE).status_code==403
    assert c.post(INDEX+SHEET,data=PROPOSE).status_code==400
    assert c.post(INDEX+SHEET,headers=h,data=dict(PROPOSE, matiere_unknown='test')).status_code==409
    assert c.post(INDEX+SHEET,headers=h,data=dict(PROPOSE, matiere_s1='a'*501)).status_code==400
    assert c.post(INDEX+SHEET,headers=h,data=dict(PROPOSE, version='10')).status_code==409
    assert not requests
    def provider(*args, **kwargs):
        with application.db() as conn:
            conn.execute("UPDATE teaching_grades SET score=7 WHERE homework_id='Devoir initial'")
        return answer('Proposition périmée')
    monkeypatch.setattr(subject_references, 'provider', provider)
    preview=c.post(INDEX+SHEET,headers=h,data=PROPOSE)
    accept=dict(PROPOSE, action='retenir', proposition=preview.json['proposition'])
    assert c.post(INDEX+SHEET,headers=h,data=accept).status_code==409
    assert c.post(INDEX+SHEET,headers=h,data=dict(accept,proposition='inventé')).status_code==409
    assert c.post(INDEX+SHEET.replace('onsite','remote'),headers=h,data=accept).status_code==409
    with application.db() as conn:
        assert not conn.execute('SELECT * FROM report_card_comments').fetchall()
        assert not conn.execute('SELECT * FROM report_card_ai').fetchall()
