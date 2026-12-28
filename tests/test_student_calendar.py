"""Private, read-only annual export and the two student entry points."""
from datetime import date
from io import BytesIO
import json

from bs4 import BeautifulSoup
from pypdf import PdfReader
import pytest

from opco_sync import schema as opco_schema
from student_calendar import student_calendar
from student_calendar_pdf import _ranges
from student_workspace import ensure_workspace_schema
from test_admissions_2027 import application, auth, client
from test_student_documents import documents, private, update

URL = '/espace/documents/calendrier-alternance.pdf'
DOWNLOAD = URL + '?download=1'


def assign(conn):
    ensure_workspace_schema(conn)
    for cid, code in [('alice', 'MOS'), ('bob', 'MCO')]:
        conn.execute('UPDATE candidats SET bts=? WHERE id=?', (code, cid))
        conn.execute("""INSERT INTO promotions VALUES(?,?,?,1,2026,'2026-09-01','2028-07-01',1,0,'now','now')""",
                     (cid, 'BTS ' + code + ' 2026-2028', code))
        conn.execute("INSERT INTO student_promotions VALUES(?,?,'now')", (cid, cid))
    conn.executemany("""INSERT INTO planning_calendar_rules VALUES(?,'alice',?,?,'[0,1,2,3,4]',?,'private note')""", [
        ('r1', '2026-12-14', '2026-12-24', 'school'),
        ('r2', '2027-09-06', '2027-09-17', 'company'),
        ('r3', '2027-09-20', '2027-10-01', 'school')])
    conn.executemany("INSERT INTO planning_day_exceptions VALUES('alice',?,?,'private note')",
                     [('2026-12-21','closed'), ('2027-11-11','school'), ('2028-02-29','school')])
    conn.execute("INSERT INTO planning_day_exceptions VALUES('bob','2027-09-10','school','secret')")
    conn.execute("""INSERT INTO companies(id,name,contact,email,created_at,updated_at)
                    VALUES('soc','Entreprise test','Personne privée','test@example.test','now','now')""")
    conn.execute("INSERT INTO company_students VALUES('alice','soc','2026-11-01',NULL,'Tutor','now')")


@pytest.fixture
def assigned(documents):
    # The existing documents fixture has already authenticated Alice.
    with application.db() as conn:
        assign(conn)
    return documents


def read(response):
    assert response.status_code == 200 and response.mimetype == 'application/pdf'
    private(response)
    pdf = PdfReader(BytesIO(response.data))
    assert all(p.mediabox.width > p.mediabox.height for p in pdf.pages)
    return [p.extract_text() for p in pdf.pages]


def test_document_and_week_links_open_current_online_dates_only(assigned):
    for source in ('/espace/documents', '/espace/planning'):
        page = assigned.get(source)
        assert page.status_code == 200
        assert BeautifulSoup(page.data,'html.parser').select_one(f'a[href="{URL}"][target="_blank"]')
    response = assigned.get(URL)
    assert assigned.get(DOWNLOAD).headers['Content-Disposition'].startswith('inline;')
    assert response.headers['Content-Disposition'].startswith('inline;')
    assert 'Calendrier_MOS_DUPONT_Alice_2026-2027.pdf' in response.headers['Content-Disposition']
    first, = read(response)
    assert 'Alice DUPONT' in first and 'BTS MOS' in first and 'Entreprise test' in first
    assert 'En entreprise' in first and 'Calendrier prévisionnel' in first and 'Fermeture' in first
    for word in ('MARTIN','private note','Personne privée','example.test','Tutor','01/11/2026','secret','2027 – 2028'):
        assert word not in first
    assert '2026 – 2027' in first and '14–18 / 22–24' in first
    assert '2027–2028' not in assigned.get('/espace/documents').text
    with application.db() as conn:
        conn.execute("UPDATE planning_calendar_rules SET start_date='2026-12-15' WHERE id='r1'")
    assert '15–18' in read(assigned.get(URL))[0]


def test_calendar_embeds_the_full_portal_logo_without_circular_clipping(assigned):
    from pathlib import Path
    from PIL import Image
    page, = PdfReader(BytesIO(assigned.get(URL).data)).pages
    logo, = (obj.get_object() for obj in page['/Resources']['/XObject'].values()
             if obj.get_object()['/Subtype'] == '/Image')
    with Image.open(Path(__file__).resolve().parents[1] / 'static/academy-official-logo.png') as official:
        assert (logo['/Width'], logo['/Height']) == official.size
    assert '/SMask' in logo
    assert not any(op in (b'W', b'W*') for _, op in page.get_contents().operations)


def test_withheld_sheet_has_no_entry_point_even_for_august_start(assigned):
    with application.db() as conn:
        conn.execute("UPDATE promotions SET date_debut='2027-08-30' WHERE id='alice'")
        assert student_calendar(conn, 'alice') is None
    assert assigned.get(DOWNLOAD).status_code == 409
    for source in ('/espace/documents', '/espace/planning'):
        assert URL not in assigned.get(source).text


def test_public_holidays_leap_days_and_shared_lessons_without_private_content(assigned, monkeypatch):
    with application.db() as conn:
        for key, day, kind in [('own','2027-03-01','course'),('other','2027-03-02','course'),('event','2027-03-03','event')]:
            conn.execute("""INSERT INTO planning_courses
                (id,promotion_id,subject_id,trainer_id,date,start_min,end_min,title,kind,created_at,updated_at)
                VALUES(?,'bob','s','t',?,540,660,'secret',?,'now','now')""", (key,day,kind))
            if key != 'other':
                conn.execute("INSERT INTO planning_course_groups VALUES(?,'alice','s')", (key,))
        first, = student_calendar(conn, 'alice').pages
        assert first.days[date(2027,3,1)] == 'school'
        assert first.days[date(2027,3,2)] == first.days[date(2027,3,3)] == 'company'
        # Holding publication must not alter any of the underlying dates.
        monkeypatch.setattr('student_calendar.WITHHELD_SCHOOL_YEARS', set())
        _, second = student_calendar(conn, 'alice').pages
        assert second.days[date(2027,9,10)] == 'company'
        assert second.days[date(2027,9,25)] == 'weekend'
        assert second.days[date(2027,11,11)] == 'public_holiday'
        assert second.days[date(2028,2,29)] == 'school'
        assert second.days[date(2028,8,2)] == 'outside'
    assert _ranges(['school','weekend','public_holiday','school','unconfigured','school']) == ['01–04','06']


def test_only_verified_contract_fields_reach_the_pdf(assigned):
    item = dict(source='convergence', environment='production', financer='opcoCfaAkto',
                apprentice_first_name='Alice', apprentice_last_name='DUPONT', apprentice_birth_date='2008-02-29',
                employer_name='Maison Démo', state='accepted', contract_start='2026-09-16', contract_end='2028-08-31',
                rncp='RNCP12345', training_hours=1275, gross_salary=98765, employer_email='private@example.test')
    with application.db() as conn:
        opco_schema(conn)
        conn.execute("INSERT INTO opco_contracts VALUES('akto','entry','alice',?)", (json.dumps(item),))
    page = read(assigned.get(DOWNLOAD))[0]
    assert 'Maison Démo' in page and '16/09/2026' in page and '31/08/2028' in page
    assert 'RNCP 12345' in page and '1 275 h' in page and 'Avant le contrat' not in page
    assert all(term not in page for term in ('98765', 'example.test', '2008', 'Entreprise test'))
    for changes in (dict(state='broken'), dict(apprentice_last_name='MARTIN'), dict(environment='test')):
        with application.db() as conn:
            conn.execute("UPDATE opco_contracts SET payload=?", (json.dumps({**item, **changes}),))
        assert 'Maison Démo' not in read(assigned.get(URL))[0]


def test_missing_or_unpublished_year_is_explained(assigned, monkeypatch):
    monkeypatch.setattr('student_calendar.WITHHELD_SCHOOL_YEARS', set())
    with application.db() as conn:
        conn.execute("DELETE FROM planning_calendar_rules WHERE id IN ('r2','r3')")
        conn.execute("DELETE FROM planning_day_exceptions WHERE promotion_id='alice'")
    pages = read(assigned.get(URL))
    assert len(pages) == 1 and 'Calendrier non renseigné pour 2027–2028' in pages[0]
    for source in ('/espace/documents', '/espace/planning'):
        assert 'Calendrier non renseigné pour 2027–2028' in assigned.get(source).text
    with application.db() as conn:
        conn.execute("DELETE FROM planning_calendar_rules")
    assert assigned.get(URL).status_code == 409
    assert DOWNLOAD not in assigned.get('/espace/documents').text


def test_closed_year_is_distinct_from_missing_dates(assigned, monkeypatch):
    monkeypatch.setattr('student_calendar.WITHHELD_SCHOOL_YEARS', set())
    with application.db() as conn:
        conn.execute("DELETE FROM planning_day_exceptions WHERE promotion_id='alice'")
        conn.execute("DELETE FROM planning_calendar_rules WHERE id IN ('r2','r3')")
        conn.execute("""INSERT INTO planning_calendar_rules VALUES
                     ('end','alice','2027-09-01','2028-07-01','[0,1,2,3,4]','closed','private note')""")
    first, second = read(assigned.get(URL))
    assert 'À confirmer' not in first and 'En entreprise' in first and 'Fermeture' in second and 'À confirmer' not in second
    assert 'Calendrier non renseigné' not in first


def test_preview_preserves_the_admin_scope(assigned, monkeypatch):
    monkeypatch.setattr(application.app,'secret_key','preview-calendar-test-only')
    preview = application.app.test_client()
    link = '/consultation-etudiant/bob'
    assert preview.get(link+URL).status_code == 403
    auth(preview)
    assert preview.get(link+URL).status_code == 409
    for source in ('/espace/documents','/espace/planning'):
        assert link+URL not in preview.get(link+source).text
    with application.db() as conn:
        conn.execute("INSERT INTO planning_day_exceptions VALUES('bob','2026-10-12','school','')")
    for source in ('/espace/documents','/espace/planning'):
        assert link+URL in preview.get(link+source).text
    page, = read(preview.get(link+URL))
    assert 'Bob MARTIN' in page and 'BTS MCO' in page and 'DUPONT' not in page
    assert 'Entreprise test' not in page and 'Alice' not in page
    assert preview.get(DOWNLOAD).status_code == 302


@pytest.mark.parametrize('query', ['cid=bob','promotion_id=bob','date=2026-12-25','download=1&download=1'])
def test_calendar_rejects_foreign_identifiers_and_overrides(assigned, query):
    assert assigned.get(URL + '?' + query).status_code == 400


@pytest.mark.parametrize('sql', ["UPDATE promotions SET active=0", "DELETE FROM student_promotions",
                                "UPDATE candidats SET bts='CI'", "UPDATE candidats SET rentree_annee=2025",
                                "UPDATE promotions SET date_fin=NULL"])
def test_removed_or_invalid_group_cannot_issue_pdf(assigned, sql):
    with application.db() as conn:
        conn.execute(sql)
    assert assigned.get(DOWNLOAD).status_code == 409
    assert DOWNLOAD not in assigned.get('/espace/documents').text


def test_calendar_requires_both_login_and_confirmation(assigned):
    assert application.app.test_client().get(DOWNLOAD).location == '/espace/connexion'
    update(statut='annulee')
    assert assigned.get(URL).status_code == 403
    with application.db() as conn:
        conn.execute("UPDATE student_accounts SET must_change=1 WHERE id='alice'")
    assert assigned.get(DOWNLOAD).location == '/espace/mot-de-passe'
