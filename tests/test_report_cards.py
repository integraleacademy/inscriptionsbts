"""Private semester reports. Only synthetic student records are used."""
from datetime import datetime
from io import BytesIO
from zipfile import ZipFile

import pytest
from pypdf import PdfReader

import report_cards
from test_campus_workspace import application, campus, client
from teaching import schema as teaching_schema

INDEX = '/admin/bulletins'
TERM = '?promotion=p1&semestre=1'
SHEET = TERM + '&etudiant=onsite'
DATES = dict(debut='2026-09-01', fin='2027-01-31')
APPRAISAL = dict(DATES, action='appreciations', version='0', generale='Bilan positif',
                 matiere_s1='Participation active', matiere_s2='Très bon semestre')


def add_assessment(conn, id_, day, *, subject='s1', promo='p1', scale=20, coefficient=1,
                   score=12, status='graded', published=True, comment='Avis individuel'):
    conn.execute('''INSERT INTO teaching_homework(id,course_id,title,instructions,due_date,scale,coefficient,
        published,created_at,updated_at,trainer_id,evaluation_date,scope_migrated)
        VALUES(?,'',?,'','2028-07-01',?,?,?,'now','now','t1',?,1)''',
        (id_, id_, scale, coefficient, published, day))
    conn.execute('INSERT INTO teaching_homework_groups VALUES(?,?,?)', (id_, promo, subject))
    conn.execute("INSERT INTO teaching_grades VALUES(?,'onsite',?,?,?,'now')",
                 (id_, score, status, comment))


@pytest.fixture
def reports(campus, monkeypatch):
    monkeypatch.setattr(report_cards.teaching, 'now_paris', lambda: datetime(2026,12,16,10))
    with application.db() as conn:
        conn.execute("UPDATE candidats SET nom='ALPHA' WHERE id='onsite'")
        conn.execute("UPDATE candidats SET nom='BÊTA' WHERE id='remote'")
        conn.execute("INSERT INTO planning_subjects VALUES('s2','p1','Anglais','t1','#123456',20)")
        teaching_schema(conn)
        add_assessment(conn, 'Devoir initial', '2026-09-01', scale=10, score=8, coefficient=2)
        add_assessment(conn, 'Oral de janvier', '2027-01-31', score=0)
        add_assessment(conn, 'Evaluation collective', '2026-12-01', subject='s2', score=20)
        add_assessment(conn, 'Justificatif', '2026-12-02', score=None, status='absent')
        add_assessment(conn, 'Sport', '2026-12-03', score=None, status='exempt')
        add_assessment(conn, 'Travail en attente', '2026-12-04', score=None, status='pending')
        add_assessment(conn, 'Semestre suivant', '2027-02-01', score=14)
        add_assessment(conn, 'Autre année', '2027-09-01', score=10)
        add_assessment(conn, 'Non communiqué', '2026-11-01', published=False, comment='Confidentiel')
        add_assessment(conn, 'Autre groupe', '2026-11-01', promo='p2')
        conn.execute("INSERT INTO teaching_homework_groups VALUES('Devoir initial','p2','s2')")
        conn.execute("INSERT INTO teaching_grades VALUES('Devoir initial','remote',5,'graded','Avis BÊTA','now')")
    return campus


def pdf_text(reply):
    assert reply.status_code == 200 and reply.mimetype == 'application/pdf'
    assert reply.headers['Cache-Control'] == 'private, no-store'
    assert 'attachment' in reply.headers['Content-Disposition']
    return '\n'.join(p.extract_text() for p in PdfReader(BytesIO(reply.data)).pages)


def test_periods_and_class_statistics(reports):
    c, _, _ = reports
    index = c.get(INDEX)
    assert index.status_code == 200 and index.headers['Cache-Control'] == 'private, no-store'
    assert 'Notes et bulletins' in c.get('/admin').text
    assert 'Notes et bulletins' in c.get('/admin/promotions').text
    assert 'Relevé de notes et bulletins' in c.get('/admin/candidat/onsite').text
    assert c.get('/admin/recherche?q=bulletin').json['results'][0]['url'] == INDEX
    assert all(f'Semestre {i}' in index.text for i in range(1,5))
    assert '15,33' in index.text and '12,67' in index.text and '10,00' in index.text
    page = c.get(INDEX+'?etudiant=onsite').text
    for word in ('Devoir initial','Oral de janvier','8 / 10','0 / 20','10,67','Absent',
                 'Dispensé','Non noté','15,33','1 évaluation en brouillon'):
        assert word in page
    for word in ('Non communiqué','Autre groupe','Avis BÊTA','Autre année','Semestre suivant','Confidentiel'):
        assert word not in page
    s2 = c.get(INDEX+SHEET.replace('semestre=1','semestre=2')).text
    assert 'Semestre suivant' in s2 and 'Oral de janvier' not in s2
    assert 'Autre année' in c.get(INDEX+SHEET.replace('semestre=1','semestre=3')).text
    assert 'Aperçu du bulletin PDF' in c.get(INDEX+SHEET.replace('semestre=1','semestre=4')).text


def test_individual_pdfs_and_isolated_comments(reports):
    c, headers, sent = reports
    assert c.post(INDEX+SHEET, data=APPRAISAL).status_code == 400
    assert c.post(INDEX+SHEET, headers=headers, data=APPRAISAL).status_code == 303
    assert c.post(INDEX+SHEET, headers=headers, data=APPRAISAL).status_code == 409
    assert c.post(INDEX+SHEET, headers=headers, data=dict(APPRAISAL,version='1',generale='a'*1201)).status_code==400
    sheet = pdf_text(c.get(INDEX+'/releve.pdf'+SHEET))
    bulletin = pdf_text(c.get(INDEX+'/bulletin.pdf'+SHEET))
    assert 'Relevé de notes' in sheet and 'Avis individuel' in sheet and '0 / 20' in sheet
    assert 'Bilan positif' not in sheet
    for token in ('Bulletin scolaire','Appréciation générale','Participation active','Bilan positif','10,67'):
        assert token in bulletin
    for doc in (sheet, bulletin):
        assert 'Camille ALPHA' in doc and '15,33' in doc and '12,67' in doc
        assert not any(word in doc for word in ('Avis BÊTA','Confidentiel','Non communiqué','Autre groupe','@example'))
    assert 'Bilan positif' not in c.get(INDEX+SHEET.replace('semestre=1','semestre=2')).text
    assert 'Bilan positif' not in c.get(INDEX+SHEET.replace('onsite','remote')).text
    assert not sent


def test_zip_includes_only_students_with_results_and_handles_namesakes(reports):
    c, headers, _ = reports
    c.post(INDEX+SHEET, headers=headers, data=APPRAISAL)
    with application.db() as conn:
        conn.execute("UPDATE candidats SET nom='ALPHA' WHERE id='remote'")
    reply = c.get(INDEX+'/promotion.zip'+TERM)
    assert reply.mimetype == 'application/zip'
    assert reply.headers['Cache-Control']=='private, no-store'
    with ZipFile(BytesIO(reply.data)) as batch:
        assert len(set(batch.namelist())) == 2
        docs = [PdfReader(BytesIO(batch.read(name))).pages[0].extract_text() for name in batch.namelist()]
    assert sum('Bilan positif' in p for p in docs) == 1
    assert sum('15,33' in p for p in docs) == 1
    with ZipFile(BytesIO(c.get(INDEX+'/promotion.zip?promotion=p1&semestre=2').data)) as batch:
        assert len(batch.namelist()) == 1
    assert c.get(INDEX+'/promotion.zip?promotion=p1&semestre=4').status_code == 400


def test_saved_cutoff_is_validated_scoped_and_consecutive(reports):
    c, h, _ = reports
    data = dict(DATES, action='dates', date_fin='2027-01-15')
    assert c.post(INDEX+TERM, data=data).status_code == 400
    assert c.post(INDEX+TERM, headers=h, data=dict(data,date_fin='2027-08-31')).status_code == 400
    assert c.post(INDEX+TERM, headers=h, data=data).status_code == 303
    assert c.post(INDEX+SHEET, headers=h, data=APPRAISAL).status_code == 409
    assert 'Oral de janvier' not in c.get(INDEX+SHEET).text
    s2 = c.get(INDEX+SHEET.replace('semestre=1','semestre=2')).text
    assert '16/01/2027' in s2 and 'Oral de janvier' in s2
    assert '31/01/2028' in c.get(INDEX+TERM.replace('semestre=1','semestre=3')).text
    assert '31/01/2027' in c.get(INDEX+TERM.replace('p1','p2')).text


def test_only_admin_and_current_roster_can_generate(reports):
    c, h, _ = reports
    anonymous = application.app.test_client()
    for path in [INDEX,INDEX+'/releve.pdf',INDEX+'/bulletin.pdf',INDEX+'/promotion.zip']:
        assert anonymous.get(path+SHEET).status_code == 403
    assert anonymous.post(INDEX+SHEET, data=APPRAISAL, headers=h).status_code == 403
    assert c.get(INDEX+'/bulletin.pdf'+TERM).status_code == 400
    assert c.get(INDEX+'/bulletin.pdf'+SHEET.replace('p1','p2')).status_code == 404
    assert c.get(INDEX+'/bulletin.pdf'+SHEET.replace('semestre=1','semestre=5')).status_code == 400
    with application.db() as conn:
        conn.execute("UPDATE candidats SET statut='annulee' WHERE id='onsite'")
    assert c.get(INDEX+'/bulletin.pdf'+SHEET).status_code == 404
    assert c.post(INDEX+SHEET, headers=h, data=APPRAISAL).status_code == 404
    with application.db() as conn:
        conn.execute("UPDATE promotions SET active=0 WHERE id='p1'")
    assert c.get(INDEX+TERM).status_code == 404


def test_long_text_and_html_characters(reports):
    c, h, _ = reports
    long_text = '<script> & é ' + ('W' * 1970) + ' FINAVIS'
    with application.db() as conn:
        conn.execute("UPDATE teaching_grades SET comment=? WHERE candidate_id='onsite'", (long_text,))
    assert '<script> & é' not in c.get(INDEX+SHEET).text
    reply = c.get(INDEX+'/releve.pdf'+SHEET)
    assert pdf_text(reply).count('FINAVIS') == 6
    data = dict(APPRAISAL, generale='W'*1190+' FINBILAN', matiere_s1='W'*490+' FINMAT')
    assert c.post(INDEX+SHEET, headers=h, data=data).status_code == 303
    pdf = pdf_text(c.get(INDEX+'/bulletin.pdf'+SHEET))
    assert 'FINBILAN' in pdf and 'FINMAT' in pdf


def test_current_second_year_and_empty_cohorts(reports):
    c, _, _ = reports
    with application.db() as conn:
        conn.execute("""UPDATE promotions SET niveau=2,date_debut='2025-09-01',date_fin='2027-07-01',
                        rentree_annee=2025 WHERE id='p2'""")
    page = c.get(INDEX+'?promotion=p2').text
    assert 'aria-current="page">Semestre 3' in page
    assert 'Aucun étudiant inscrit' in page
    with application.db() as conn:
        conn.execute("UPDATE promotions SET active=0")
    assert 'Aucune promotion active' in c.get(INDEX).text


def test_reports_follow_the_validated_intake_of_imported_second_years(reports):
    c, _, _ = reports
    with application.db() as conn:
        conn.execute("""UPDATE promotions SET nom='BTS MCO 2ème année 2025-2027',niveau=2,
            date_debut='2025-09-01',date_fin='2027-07-01' WHERE id='p1'""")
        conn.execute("UPDATE candidats SET rentree_annee=2025 WHERE id='onsite'")
    page = c.get(INDEX+'?promotion=p1').text
    assert 'aria-current="page">Semestre 3' in page
    assert 'Camille ALPHA' in page and 'Camille BÊTA' not in page
    assert '15,33' in page
    url = INDEX+'/bulletin.pdf'+SHEET.replace('semestre=1','semestre=3')
    assert 'Camille ALPHA' in pdf_text(c.get(url))
    assert c.get(url.replace('onsite','remote')).status_code == 404
    with application.db() as conn:
        assert conn.execute("SELECT rentree_annee FROM promotions WHERE id='p1'").fetchone()[0] == 2026


def test_exam_coefficients_apply_after_grading_and_only_to_the_right_bts(reports):
    c, _, _ = reports
    with application.db() as conn:
        conn.execute("""UPDATE planning_subject_diplomas SET data='{"coefficient":4}' WHERE subject_id='s1' AND diploma_code='MCO'""")
        conn.execute("""UPDATE planning_subject_diplomas SET data='{"coefficient":8}' WHERE subject_id='s2' AND diploma_code='MCO'""")
        conn.execute("""INSERT OR REPLACE INTO planning_subject_diplomas VALUES('s1','MOS','{"coefficient":12}')""")
    # s1 = (8/10 x 20 x 2 + 0)/3, s2 = 20. No intermediate rounding.
    # (32/3 x 4 + 20 x 8)/12 = 16.888... and the other student has 10.
    page = c.get(INDEX+SHEET).text
    assert '16,89' in page and '13,44' in page and '10,67' in page
    assert '16,89' in pdf_text(c.get(INDEX+'/bulletin.pdf'+SHEET))
    assert '16,89' in pdf_text(c.get(INDEX+'/releve.pdf'+SHEET))
    with application.db() as conn:
        # Keep the first term only for comparison with the cumulative view.
        conn.execute("UPDATE teaching_homework SET published=0 WHERE evaluation_date>'2027-01-31'")
        from campus_admin import sheet_context
        assert sheet_context(conn, 'onsite')['student_average'] == 16.89
        # The number of homework entries for s2 does not change its weight.
        add_assessment(conn, 'Devoir supplémentaire', '2027-01-16', subject='s2', score=20, coefficient=10)
    assert '16,89' in c.get(INDEX+SHEET).text
    with application.db() as conn:
        conn.execute("""UPDATE planning_subject_diplomas SET data='{"coefficient":0}' WHERE subject_id='s2'""")
    page = c.get(INDEX+SHEET).text
    assert 'Le coefficient est à zéro pour Anglais' in page
    assert '10,67' in page and '16,89' not in page
