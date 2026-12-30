"""Campaign boundary, cohort isolation and submission regressions (no external sends)."""
import io
import json
import os
import tempfile
from datetime import date, timedelta
from unittest.mock import patch

os.environ.setdefault('INTEGRITY_CHECK', '0')
os.environ.setdefault('BREVO_HEALTH_MONITOR', '0')
os.environ.setdefault('OPCO_SYNC_DISABLED', '1')
os.environ.setdefault('DATA_DIR', tempfile.mkdtemp(prefix='bts-campaign-bootstrap-'))
import pytest
import app as application
from campaign import ADMISSION_YEAR, OPENS_AT, candidate_year, campaign_is_open
from mail_templates import mail_html
from utils import dossier_number, get_mail_context


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(application, 'DATA_DIR', str(tmp_path))
    monkeypatch.setattr(application, 'DB_PATH', str(tmp_path / 'app.db'))
    monkeypatch.setattr(application, 'UPLOAD_DIR', str(tmp_path / 'uploads'))
    monkeypatch.setattr(application, 'PORTAL_FILE', str(tmp_path / 'portal.json'))
    monkeypatch.setattr(application, 'send_mail', lambda *args, **kwargs: True)
    monkeypatch.setattr(application, 'send_sms_brevo', lambda *args, **kwargs: True)
    application.init_db()
    application.ensure_schema()
    application.ensure_apprentissage_fields()
    application.ensure_baccalaureat_field()
    application.ensure_logs_cid_column()
    application.ensure_relance_field()
    application.ensure_souhaite_accompagnement_field()
    application.ensure_campaign_schema()
    return application.app.test_client()


def auth(client):
    with client.session_transaction() as session:
        session['admin_ok'] = True


def seed(year, cid, status='confirmee'):
    with application.db() as conn:
        conn.execute('INSERT INTO candidats(id,nom,prenom,email,bts,mode,numero_dossier,rentree_annee,statut,created_at,slug_public) VALUES(?,?,?,?,?,?,?,?,?,?,?)', (cid,'TEST','Camille',cid+'@example.test','MCO','presentiel',f'{year}BTS01120001',year,status,'2026-12-01T10:00:00',cid))


def payload():
    fields=dict(discovery_source='Parcoursup',nom='TEST',prenom='Camille',sexe='Femme',date_naissance='2008-01-01',ville_naissance='Paris',cp_naissance='75001',pays_naissance='France',nationalite='Française',num_secu='208017512345646',email='camille@example.test',email_confirm='camille@example.test',tel='0600000000',adresse='1 rue Test',cp='75001',ville='Paris',bts='MCO',mode='presentiel',baccalaureat='Prévu en 2027',bac_type='Général',permis_b='Oui',projet_pourquoi='Apprendre le commerce',projet_objectif='Devenir responsable',projet_passions='La musique et les voyages',consent='1',entreprise_trouvee='non',recherches_commencees='oui',cherche_idf='non')
    for group in application.PROFILE_GROUPS:
        fields[group['name']+'[]'] = [group['options'][0][0]]
    for key in ['ci','ci2','carte_vitale','cv','lm']:
        fields[key]=(io.BytesIO(b'%PDF-1.4\n' + b' ' * 11000),key+'.pdf')
    fields['photo']=(io.BytesIO(b'\x89PNG\r\n\x1a\n'),'photo.png')
    return fields


def test_exact_paris_opening_boundary():
    assert not campaign_is_open(OPENS_AT-timedelta(microseconds=1))
    assert campaign_is_open(OPENS_AT)
    assert campaign_is_open(OPENS_AT+timedelta(seconds=1))
    assert OPENS_AT.isoformat()=='2026-12-01T09:00:00+00:00'


def test_closed_server_cannot_be_bypassed(client, monkeypatch):
    monkeypatch.setattr(application,'campaign_is_open',lambda:False)
    assert client.get('/').data.count(f'data-opens="{OPENS_AT.isoformat()}"'.encode()) == 2
    assert b'application-form' not in client.get('/?admin_bypass=1').data
    assert client.get('/candidature?preview=1').status_code==302
    assert client.post('/submit',data=payload()).status_code==403
    assert client.post('/save_draft',json={'full_form':{'email':'a@example.test'}}).status_code==403
    assert client.get('/reprendre/any-token').status_code==302
    auth(client)
    assert client.get('/candidature?preview=1').status_code==200
    assert client.post('/submit',data=payload()).status_code==403
    with application.db() as conn: assert conn.execute('SELECT COUNT(*) FROM candidats').fetchone()[0]==0


def test_opening_and_manual_pause(client,monkeypatch):
    monkeypatch.setattr(application,'campaign_is_open',lambda:True)
    assert client.get('/candidature').status_code==200
    assert client.post('/set_portal_status',json={'status':'closed'}).status_code==403
    auth(client)
    assert client.post('/set_portal_status',json={'status':'closed'}).status_code==200
    assert client.get('/candidature').status_code==302
    client.post('/set_portal_status',json={'status':'open'})
    assert client.get('/candidature').status_code==200


def test_ics_uses_absolute_timezone(client):
    response=client.get('/ouverture.ics')
    assert response.mimetype=='text/calendar'
    assert b'DTSTART:20261201T090000Z' in response.data


def test_trainer_pages_are_integrated_without_student_or_legacy_scripts(client, monkeypatch):
    monkeypatch.setattr(application.app, 'secret_key', 'integration-test-secret-for-trainers')
    login = client.get('/formateur/connexion')
    assert login.status_code == 200
    assert b'ESPACE FORMATEUR' in login.data
    assert b'trainer-space.css' in login.data
    for forbidden in (b'googletagmanager.com', b'cdn.brevo.com', b'js/main_front.js', b'js/main_admin.js'):
        assert forbidden not in login.data
    unsigned = client.get('/admin/formateurs?bts=MCO&rentree=2026')
    assert unsigned.status_code == 302
    assert unsigned.headers['Location'].startswith('/login?next=')
    assert 'formateurs' in unsigned.headers['Location']
    assert client.post('/admin/formateurs',json={}).status_code == 403
    auth(client)
    management = client.get('/admin/formateurs?bts=MCO&rentree=2026')
    assert management.status_code == 200
    assert b'id="workspace-sidebar"' in management.data
    assert b'/admin/formateurs' in management.data
    assert b'js/trainer-space.js' in management.data
    assert b'js/main_admin.js' not in management.data
    seed(2026, 'trainer-entry')
    fiche = client.get('/admin/candidat/trainer-entry?rentree=2026')
    assert fiche.status_code == 200
    assert b'/admin/formateurs?bts=MCO&amp;rentree=2026' in fiche.data


def test_explicit_promotion_on_student_sheet_and_course_change_guards(client):
    seed(2026, 'promotion-student')
    with application.db() as conn:
        conn.execute("UPDATE candidats SET tel='0600000000' WHERE id='promotion-student'")
    auth(client)
    assert client.get('/admin/promotions?bts=MCO&rentree=2026').status_code == 200
    with client.session_transaction() as state:
        token = state['_promotion_csrf']
    created = client.post('/admin/promotions', json=dict(csrf_token=token, nom='BTS MCO · 1re année', bts='MCO', niveau=1, rentree_annee=2026, date_debut='2026-09-07', date_fin='2027-06-30'))
    assert created.status_code == 201
    promotion_id = created.json['promotion_id']
    route = '/admin/candidat/promotion-student/promotion'
    assert client.post(route, json=dict(promotion_id=promotion_id)).status_code == 400
    assert client.post(route, json=dict(csrf_token=token, promotion_id=promotion_id)).json['ok']
    sheet = client.get('/admin/candidat/promotion-student')
    assert sheet.status_code == 200
    assert f'value="{promotion_id}" selected' in sheet.text
    assert f'/admin/formateurs?promotion={promotion_id}' in sheet.text
    assert '07/09/2026' in sheet.text and '30/06/2027' in sheet.text
    assert client.post('/admin/candidat/promotion-student/informations', json={'bts':'MOS'}).status_code == 409
    assert client.post('/admin/update-field', json={'id':'promotion-student','field':'bts','value':'MOS'}).status_code == 409
    with application.db() as conn:
        assert conn.execute("SELECT bts FROM candidats WHERE id='promotion-student'").fetchone()[0] == 'MCO'
    assert client.post(route, json=dict(csrf_token=token, promotion_id='')).json['ok']
    assert client.post('/admin/candidat/promotion-student/informations', json={'bts':'MOS'}).json['ok']
    assert client.post(route, json=dict(csrf_token=token, promotion_id=promotion_id)).status_code == 400


@pytest.mark.parametrize('clear_all', [False, True])
def test_candidate_deletion_removes_placement_but_keeps_the_promotion(client, clear_all):
    from promotions import assign_candidate_promotion
    seed(2026, 'removed-student')
    auth(client)
    client.get('/admin/promotions')
    with client.session_transaction() as state:
        token = state['_promotion_csrf']
    created = client.post('/admin/promotions', json=dict(csrf_token=token, nom='Promotion conservée', bts='MCO', niveau=1, rentree_annee=2026, date_debut='2026-09-07', date_fin='2027-06-30'))
    promotion_id = created.json['promotion_id']
    with application.db() as conn:
        assign_candidate_promotion(conn, 'removed-student', promotion_id)
    assert client.post('/admin/clear-db' if clear_all else '/admin/delete/removed-student').status_code in (200, 302)
    with application.db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM student_promotions').fetchone()[0] == 0
        assert conn.execute('SELECT COUNT(*) FROM student_promotion_history').fetchone()[0] == 0
        assert conn.execute('SELECT COUNT(*) FROM promotions WHERE id=?', (promotion_id,)).fetchone()[0] == 1


def test_cohort_migration_idempotent_and_isolated_admin(client):
    seed(2026,'old');seed(2027,'new')
    seed(2026,'old-applicant','preinscription');seed(2027,'new-applicant','preinscription')
    application.ensure_campaign_schema();application.ensure_campaign_schema()
    auth(client)
    assert [r['id'] for r in client.get('/admin/json').json['rows']]==['new-applicant']
    assert [r['id'] for r in client.get('/admin/json?rentree=2026').json['rows']]==['old-applicant']
    assert len(client.get('/admin/json?rentree=all').json['rows'])==2
    assert client.get('/api/kpi?rentree=2027').json['confirmee']==0
    assert client.get('/api/kpi?rentree=2027').json['preinscription']==1
    assert client.get('/admin/count_confirmed?rentree=2026').json['count']==1
    assert [r['id'] for r in client.get('/admin/export.json?rentree=2027').json]==['new-applicant']
    assert 'old' not in client.get('/admin/export.csv?rentree=2027').text
    enrolled=client.get('/admin/inscriptions?rentree=2027').text
    assert 'data-enrollment-id="new"' in enrolled and 'data-enrollment-id="old"' not in enrolled


@pytest.mark.parametrize('bts', ['MCO', 'GPME'])
def test_complete_submission_saves_cohort_permit_and_both_identity_sides(client,monkeypatch,bts):
    monkeypatch.setattr(application,'campaign_is_open',lambda:True)
    fields = payload()
    fields.update(bts=bts, review_started_at='2001-01-01', date_validee='2001-01-02')
    response=client.post('/submit',data=fields,headers={'Accept':'application/json'})
    assert response.status_code==200, response.text
    assert response.json['ok']
    with application.db() as conn:
        row=dict(conn.execute('SELECT * FROM candidats').fetchone())
    assert row['rentree_annee']==2027
    assert row['bts'] == bts
    assert row['review_started_at'] == row['created_at'] and not row['date_validee']
    assert row['numero_dossier'].startswith('2027BTS')
    assert row['permis_b']==1
    assert len(json.loads(row['fichiers_ci']))==2
    for f in json.loads(row['fichiers_ci']): assert os.path.isfile(f)
    page=client.get(response.json['redirect'])
    assert 'septembre 2027' in page.text
    assert 'septembre 2026' not in page.text


def test_incomplete_submission_does_not_write_files_or_candidates(client,monkeypatch):
    monkeypatch.setattr(application,'campaign_is_open',lambda:True)
    p=payload();p['email_confirm']='different@example.test'
    assert client.post('/submit',data=p).status_code==400
    with application.db() as conn: assert conn.execute('SELECT COUNT(*) FROM candidats').fetchone()[0]==0


def test_draft_resumption_retains_campaign_and_tags(client,monkeypatch):
    monkeypatch.setattr(application,'campaign_is_open',lambda:True)
    response=client.post('/save_draft',json={'full_form':{'email':'test@example.test','qualites[]':['rigoureux','curieux'],'bts':'CG'}})
    assert response.json['success']
    resumed=client.get(response.json['link'])
    assert resumed.status_code==200
    assert 'rigoureux' in resumed.text and 'curieux' in resumed.text
    assert 'rentree_annee' in resumed.text


def test_old_drafts_cannot_be_silently_reclassified(client,monkeypatch,tmp_path):
    monkeypatch.setattr(application,'campaign_is_open',lambda:True)
    monkeypatch.setenv('DATA_DIR',str(tmp_path))
    (tmp_path/'drafts.json').write_text(json.dumps([{'id':'old-draft','full_form':{'email':'old@example.test'}}]))
    response=client.get('/reprendre/old-draft')
    assert response.status_code==302 and '/candidature' in response.location


def test_mail_and_numbers_follow_candidate_year(client):
    assert dossier_number().startswith('2027BTS')
    assert candidate_year({'numero_dossier':'2026BTS01120001'})==2026
    with application.app.test_request_context():
        for year in [2026,2027]:
            context=get_mail_context({'rentree_annee':year,'bts':'MCO','prenom':'Camille','slug_public':'example'})
            html=mail_html('candidature_validee',**context)
            assert f'septembre {year}' in html
            assert f'septembre {2027 if year==2026 else 2026}' not in html


def test_ypareo_mos_never_reuses_previous_campaign(monkeypatch):
    from services.ypareo_neo import construire_payload_participation_bts_mos, YpareoError
    for key in ['ACTION_FORMATION_ID','DATE_DEBUT','DATE_FIN']:
        monkeypatch.delenv('YPAREO_BTS_MOS_2027_'+key, raising=False)
    with pytest.raises(YpareoError): construire_payload_participation_bts_mos(2027)
    assert construire_payload_participation_bts_mos(2026)[0]['dateDebut'].startswith('2026')
    monkeypatch.setenv('YPAREO_BTS_MOS_2027_ACTION_FORMATION_ID','123')
    monkeypatch.setenv('YPAREO_BTS_MOS_2027_DATE_DEBUT','2027-09-01')
    monkeypatch.setenv('YPAREO_BTS_MOS_2027_DATE_FIN','2028-06-30')
    item=construire_payload_participation_bts_mos(2027)[0]
    assert item['idActionFormation']==123 and item['dateDebut']=='2027-09-01'


def test_certificates_follow_each_candidates_cohort(client):
    from pypdf import PdfReader
    seed(2026,'previous');seed(2027,'current');auth(client)
    for cid,year in [('previous',2026),('current',2027)]:
        for path in ['generate_certificat','generate_certificat_presentiel']:
            response=client.get(f'/admin/{path}/{cid}?preview=1')
            assert response.status_code==200
            doc=PdfReader(io.BytesIO(response.data))
            assert len(doc.pages)==3
            text='\n'.join(page.extract_text() for page in doc.pages)
            assert str(year) in text and str(year+2) in text, text
            assert 'Certificat de scolarité' in text and f"{year}-{year+2}" in text
            assert '{{' not in text
            if year == 2027:
                assert '6000€' not in text
                assert 'septembre 2026' not in text
                assert 'Contrat d’apprentissage' in text  # Keep the annexes from the original Word bundle.
            response.close()


def test_aps_2027_without_selected_session_does_not_attribute_one(client):
    with application.app.test_request_context():
        html=mail_html('demande_aps',rentree_annee=2027,prenom='Camille')
        assert 'rentrée 2027' in html and 'confirmer le calendrier' in html
        assert '950' not in html and 'QONTO' not in html


@pytest.mark.parametrize('key,period,exam', [
    ('2027-07-05', 'Du 5 juillet au 10 août 2027', '11 août 2027'),
    ('2027-09-20', 'Du 20 septembre au 25 octobre 2027', '26 octobre 2027'),
])
def test_aps_choice_saved_and_visible_to_candidate(client, monkeypatch, key, period, exam):
    monkeypatch.setattr(application, 'campaign_is_open', lambda: True)
    monkeypatch.setattr(application, 'paris_today', lambda: date(2026, 12, 30))
    receipts = []
    monkeypatch.setattr(application, 'send_dossier_mail', lambda row, subject, html, kind: receipts.append(html) or True)
    fields = payload()
    fields.update(bts='MOS', mos_parcours='autre', aps_souhaitee='oui', aps_session=key, raison_aps='ancienne réponse')
    response = client.post('/submit', data=fields, headers={'Accept': 'application/json'})
    assert response.status_code == 200, response.text
    with application.db() as conn:
        row = dict(conn.execute('SELECT * FROM candidats').fetchone())
    assert row['aps_souhaitee'] == row['label_aps'] == 1
    assert row['aps_session'] == period + ' à Puget-sur-Argens' and not row['raison_aps']
    with application.app.test_request_context():
        followup = mail_html('demande_aps', program_code='MOS', rentree_annee=2027, prenom='Camille', aps_session=row['aps_session'])
    for html in (receipts[0], followup):
        assert row['aps_session'] in html and exam in html and '950 €' in html
        assert 'ne réserve pas de place' in html and '/api/calendriers/' in html
    portal = client.get('/espace/' + row['slug_public'])
    assert row['aps_session'] in portal.text and exam in portal.text


@pytest.mark.parametrize('choice', [None, '2026-07-08', '2027-07-05', 'inconnu', ['2027-09-20', '2027-09-20']])
def test_aps_requires_one_available_session(client, monkeypatch, choice):
    monkeypatch.setattr(application, 'campaign_is_open', lambda: True)
    monkeypatch.setattr(application, 'paris_today', lambda: date(2027, 7, 6))
    fields = payload()
    fields.update(bts='MOS', mos_parcours='autre', aps_souhaitee='oui')
    if choice is not None:
        fields['aps_session'] = choice
    response = client.post('/submit', data=fields, headers={'Accept': 'application/json'})
    assert response.status_code == 400 and 'session APS' in str(response.json)
    with application.db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM candidats').fetchone()[0] == 0


@pytest.mark.parametrize('bts,profile,answer,reason', [
    ('MOS', 'autre', 'non', 'Autre organisme'), ('MOS', 'carte_cnaps', 'oui', ''),
    ('MOS', 'bac_pro_ms', 'oui', ''), ('MCO', 'autre', 'oui', ''),
])
def test_aps_discards_hidden_choices(bts, profile, answer, reason):
    from werkzeug.datastructures import MultiDict
    fields = payload()
    fields.update(bts=bts, mos_parcours=profile, aps_souhaitee=answer, aps_session='2027-07-05', raison_aps='Autre organisme')
    saved = application.guided_application_fields(MultiDict(fields))
    assert not saved['aps_session'] and not saved['aps_souhaitee'] and not saved['label_aps']
    assert saved['raison_aps'] == reason


def test_aps_draft_resumes_with_selected_session(client, monkeypatch):
    from lxml.html import fromstring
    monkeypatch.setattr(application, 'campaign_is_open', lambda: True)
    monkeypatch.setattr(application, 'paris_today', lambda: date(2026, 12, 30))
    form = dict(bts='MOS', email='camille@example.test', mos_parcours='autre', aps_souhaitee='oui', aps_session='2027-09-20')
    draft = client.post('/save_draft', json={'full_form': form})
    resumed = fromstring(client.get(draft.json['link']).text)
    assert json.loads(resumed.get_element_by_id('saved-application').text)['aps_session'] == '2027-09-20'
    assert resumed.xpath('//input[@name="aps_session"]/@value') == ['2027-07-05', '2027-09-20']


def test_application_retains_training_guidance_and_next_steps(client, monkeypatch):
    monkeypatch.setattr(application, 'campaign_is_open', lambda: True)
    monkeypatch.setattr(application, 'paris_today', lambda: date(2026, 12, 30))
    response = client.get('/candidature')
    assert response.status_code == 200
    html = response.text
    expected = {
        'MOS': ('41000', 'responsables d’équipes de sécurité privée'),
        'MCO': ('38362', 'management d’équipe dans tous les secteurs'),
        'NDRC': ('38368', 'la relation client, la vente et le marketing digital'),
        'PI': ('38380', 'conseillers immobiliers pour agences et syndics'),
        'CI': ('41759', 'import-export, prospection, négociation'),
        'CG': ('39159', 'la gestion comptable, du contrôle et de la finance'),
        'GPME': ('38363', 'la gestion du personnel et des risques'),
    }
    from lxml.html import fromstring
    choices = fromstring(html).xpath('//*[contains(@class, "training-choices")]//input[@name="bts"]/@value')
    assert choices == list(expected)
    for code, (rncp, description) in expected.items():
        panel = html.split(f'data-training-info="{code}"', 1)[1].split('</article>', 1)[0]
        assert description in panel
        assert f'/recherche/rncp/{rncp}/' in panel
        assert '2 ans' in panel and 'Bac +2 · Niveau 5' in panel
        assert 'Examen officiel' in panel
    for phrase in ('ZOOM', 'emploi du temps fixe', 'évaluations et devoirs',
                   'académie de Nice', 'académie de Paris', 'CNAPS',
                   'autorisation préalable',
                   '0 € pour l’apprenti', 'Tu n’as rien à payer pour candidater',
                   'rémunéré selon ton âge', 'accusé de réception',
                   'numéro de dossier', 'Confirmer mon inscription'):
        assert phrase in html
    assert '8 juillet' not in html and '12 août 2026' not in html
    assert '15 décembre 2026' not in html and '950 €' in html
    picker = fromstring(html).xpath('//fieldset[.//input[@name="aps_session"]]')[0]
    assert picker.findtext('legend') == 'Quelle session préfères-tu ?'
    assert len(picker.xpath('.//label[.//input[@name="aps_session"] and contains(., "Examen le")]')) == 2
    for session in application.mos_aps.SESSIONS:
        option = picker.xpath('.//input[@value=$key]/ancestor::label[1]', key=session.key)[0]
        assert session.period in option.text_content() and session.exam in option.text_content()
        details = option.getparent().find('details')
        assert details is not None and 'open' not in details.attrib
        assert details.find('summary') is not None and details.find('.//a').get('href') == session.pdf_url
        assert all(text in details.text_content() for text in (session.kickoff, session.remote, session.onsite))
    assert 'Du 5 juillet au 10 août 2027' in html and 'Du 20 septembre au 25 octobre 2027' in html
    auth(client)
    assert 'data-training-info="GPME"' in client.get('/candidature?preview=1').text


def test_certificate_placeholders_split_across_runs():
    from docx import Document
    from certificates import personalize_certificate
    doc=Document();p=doc.add_paragraph()
    p.add_run('2026-2028 — {{NOM_').bold=True
    p.add_run('PRENOM}} : {{DATE_AUJOURDHUI}}')
    personalize_certificate(doc,{'{{NOM_PRENOM}}':'Camille TEST','{{DATE_AUJOURDHUI}}':'24/10/2026'},2027)
    assert p.text=='2027-2029 — Camille TEST : 24/10/2026'
    assert p.runs[0].bold


def nir_with_key(core):
    numeric = core.replace('2A', '19').replace('2B', '18')
    return core + str(97 - int(numeric) % 97).zfill(2)


@pytest.mark.parametrize('core,birth,sex', [
    ('2080175123456','2008-01-01','Femme'),
    ('108012A123456','2008-01-01','Homme'),
    ('208012B123456','2008-01-01','Femme'),
    ('1080199123456','2008-01-01','Homme'),
])
def test_nir_key_corsica_and_birth_coherence(core,birth,sex):
    nir=nir_with_key(core)
    assert application.validate_nir(nir,birth,sex)[0]
    assert application.validate_nir(nir[:5]+' '+nir[5:],birth,sex)[0]
    assert not application.validate_nir(nir[:-2]+'00',birth,sex)[0]
    assert not application.validate_nir(nir,'2007-01-01',sex)[0]
    assert not application.validate_nir(nir,'2008-02-01',sex)[0]
    assert not application.validate_nir(nir,birth,'Homme' if sex=='Femme' else 'Femme')[0]
    assert not application.validate_nir(nir+'1',birth,sex)[0]


@pytest.mark.parametrize('name', ['qualites[]','motivation[]','valeurs[]','travail[]','projet_passions'])
def test_each_original_project_section_is_mandatory(client,monkeypatch,name):
    monkeypatch.setattr(application,'campaign_is_open',lambda:True)
    data=payload();data.pop(name)
    response=client.post('/submit',data=data)
    assert response.status_code==400, response.text
    with application.db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM candidats').fetchone()[0]==0


def test_all_original_profile_choices_and_form_fields_remain(client):
    auth(client)
    html=client.get('/candidature?preview=1').text
    from html.parser import HTMLParser
    class Elements(HTMLParser):
        def __init__(self): super().__init__(); self.elements=[]
        def handle_starttag(self, tag, attrs): self.elements.append((tag,dict(attrs)))
    parser=Elements();parser.feed(html)
    expected={'qualites':['rigoureux','organise','autonome','communication','esprit_equipe','curieux','leadership','creatif','empathique','serieux'], 'motivation':['reussite','stabilite','utilite','defis','contact','innovation','evolution','apprentissage'], 'valeurs':['salaire','sens','contact','mobilite','stabilite','responsabilite','autonomie','equipe'], 'travail':['methodique','pratique','collaboratif','independant','creatif','objectif']}
    for group,values in expected.items():
        assert [attrs['value'] for tag,attrs in parser.elements if tag=='input' and attrs.get('name')==group+'[]']==values
    for name in ['bts','mode','nom','prenom','date_naissance','sexe','pays_naissance','ville_naissance','cp_naissance','nationalite','adresse','cp','ville','num_secu','email','email_confirm','tel','resp_nom','resp_prenom','resp_email','resp_tel','baccalaureat','bac_type','bac_autre','permis_b','entreprise_trouvee','recherches_commencees','cherche_idf','projet_pourquoi','projet_objectif','projet_passions','raison_aps','aps_souhaitee','ci','ci2','photo','carte_vitale','cv','lm']:
        assert any(attrs.get('name')==name for tag,attrs in parser.elements), name
    assert sum('data-group-nav' in attrs for tag,attrs in parser.elements)==7
    assert sum('data-suggest' in attrs for tag,attrs in parser.elements)==6


def test_preparation_precedes_small_question_groups_without_changing_other_pages(client):
    from bs4 import BeautifulSoup
    auth(client)
    page = BeautifulSoup(client.get('/candidature?preview=1').text, 'html.parser')
    guide = page.select_one('#application-guide')
    assert guide is not None and not guide.has_attr('hidden')
    assert 'Candidater' in guide.get_text()
    assert len(guide.select('[data-prepared]')) == 5
    illustrations = guide.select('.preparation-document img')
    assert len(illustrations) == 5
    assert len({image['src'] for image in illustrations}) == 5
    from pathlib import Path
    for image in illustrations:
        assert image.get('alt')
        assert (Path(application.app.root_path) / image['src'].lstrip('/')).is_file()
    assert guide.select_one('.preparation-more') is None
    adviser = guide.select_one('.preparation-adviser')
    assert adviser.select_one('#preparation-adviser-title').get_text(strip=True) == 'Aurélie BAYARD-CHAUSSEZ'
    assert page.select_one('.aside-help span').get_text(strip=True) == 'Aurélie BAYARD-CHAUSSEZ · Responsable des BTS'
    assert adviser.select_one('a[href="tel:+33487830615"]')
    assert adviser.select_one('a[href="mailto:aurelie@integraleacademy.com"]')
    assert (Path(application.app.root_path) / adviser.select_one('img')['src'].lstrip('/')).is_file()
    for text in ['Ta pièce d’identité', 'Ta photo d’identité', 'Ta carte Vitale', 'Ton CV', 'Ta lettre de motivation', '8 Mo', 'PDF', 'JPG', 'PNG']:
        assert text in guide.get_text()
    assert 'Confirmer mon inscription' in page.select_one('[data-step-id=recap]').get_text()
    assert 'ne le convertit pas' in page.select_one('[data-step-id=carte-vitale]').get_text()
    assert not guide.select('input[type=file]')  # Preparation does not transmit documents.
    assert page.select_one('#application-journey').has_attr('hidden')
    for screen in page.select('.application-step'):
        names = {field['name'] for field in screen.select('input[name],select[name],textarea[name]')}
        assert len(names) <= 3, (screen['data-step-id'], names)
    assert page.select_one('[name=mode]').find_parent('section') != page.select_one('[name=bts]').find_parent('section')
    assert len({field.find_parent('section')['data-step-id'] for field in page.select('input[type=file]')}) == 5
    styles = [link['href'] for link in page.select('link[rel=stylesheet]')]
    assert 'application-journey.css' in styles[-2]
    assert 'academy-header.css' in styles[-1]
    assert 'application-journey.css' not in client.get('/login').text


@pytest.mark.parametrize('path', ['/', '/candidature?preview=1', '/login', '/espace/connexion', '/formateur/connexion', '/admin', '/admin/formateurs'])
def test_shared_header_offers_all_four_spaces(client, path, monkeypatch):
    from bs4 import BeautifulSoup
    monkeypatch.setattr(application.app, 'secret_key', 'integration-test-secret-for-shared-header')
    if path.startswith('/admin') or 'preview=1' in path:
        auth(client)
    response = client.get(path)
    assert response.status_code == 200
    page = BeautifulSoup(response.text, 'html.parser')
    headers = page.select('#academy-header')
    assert len(headers) == 1
    header = headers[0]
    menu = header.select_one('[data-account-menu]')
    assert menu is not None and not menu.has_attr('open')
    assert menu.select_one('summary').get_text(strip=True) == 'Connexion'
    assert [link['href'] for link in menu.select('nav a')] == ['/espace/connexion', '/formateur/connexion', '/entreprise/connexion', '/login']
    assert not header.select('a[href^="tel:"]')
    assert 'Mon espace étudiant' not in header.get_text()
    assert page.select_one('link[href*="academy-header.css"]')
    assert page.select_one('script[src*="academy-header.js"]')
    if path.startswith('/admin'):
        assert header.select_one('.menu-toggle')['aria-controls'] == 'workspace-sidebar'
        assert page.select_one('#workspace-sidebar')
        assert header.select_one('a[href="/candidature?preview=1"]')


@pytest.mark.parametrize('modifications', [
    {'num_secu':'208017512345600'},
    {'bac_type':'Autre','bac_autre':''},
    {'bts':'MOS','mos_parcours':'autre','aps_souhaitee':'non','raison_aps':''},
    {'entreprise_trouvee':''},
    {'qualites[]':['unknown_value']},
    {'sexe':'unknown_value'},
])
def test_conditional_and_nir_validation_cannot_be_bypassed(client,monkeypatch,modifications):
    monkeypatch.setattr(application,'campaign_is_open',lambda:True)
    data=payload();data.update(modifications)
    assert client.post('/submit',data=data).status_code==400


@pytest.mark.parametrize('name,content,filename', [
    ('cv',b'%PDF-1.4\n','tiny.pdf'),
    ('cv',b'not a pdf'+b' '*11000,'fake.pdf'),
    ('cv',b'%PDF-1.4\n'+b' '*(8*1024*1024),'large.pdf'),
    ('photo',b'%PDF-1.4\n'+b' '*11000,'wrong.png'),
    ('photo',b'photo','wrong.exe'),
])
def test_file_controls_preserved(client,monkeypatch,name,content,filename):
    monkeypatch.setattr(application,'campaign_is_open',lambda:True)
    data=payload();data[name]=(io.BytesIO(content),filename)
    assert client.post('/submit',data=data).status_code==400
    assert not os.path.exists(application.UPLOAD_DIR) or not os.listdir(application.UPLOAD_DIR)


def test_minor_requires_valid_guardian_contacts(client,monkeypatch):
    monkeypatch.setattr(application,'campaign_is_open',lambda:True)
    from datetime import date
    year=date.today().year-17
    for invalid in [{}, {'resp_nom':'Parent','resp_prenom':'Camille','resp_email':'invalid','resp_tel':'0600000000'}]:
        data=payload();data.update(date_naissance=f'{year}-01-01',num_secu=nir_with_key(f'2{year%100:02d}0175123456'));data.update(invalid)
        assert client.post('/submit',data=data).status_code==400


def test_preview_never_creates_a_dossier_or_draft_even_after_opening(client,monkeypatch):
    auth(client);monkeypatch.setattr(application,'campaign_is_open',lambda:True)
    data=payload();data['admin_preview']='1'
    assert client.post('/submit',data=data).status_code==403
    response=client.post('/save_draft',json={'full_form':{'email':'test@example.test','admin_preview':'1'}})
    assert response.status_code==403
    assert not os.path.exists(os.path.join(application.DATA_DIR,'drafts.json'))


@pytest.mark.parametrize('program,birth,expected', [
    ('MCO', '2008-11-09', '17 ans'),
    ('TP GESTIONNAIRE DE PAIE', '08/11/2008', '18 ans'),
    ('PARCOURS-SECURITE', '2008-11-07T00:00:00', '18 ans'),
    ('MOS', None, 'Âge indisponible'),
    ('MOS', '31/02/2008', 'Âge indisponible'),
    ('MOS', '2026-11-09', 'Âge indisponible'),
])
def test_candidate_age_in_sheet_header(client, monkeypatch, program, birth, expected):
    from lxml import html

    monkeypatch.setattr(application, 'paris_today', lambda: date(2026, 11, 8))
    seed(2027, 'age')
    with application.db() as conn:
        conn.execute('UPDATE candidats SET bts=?, date_naissance=? WHERE id=?', (program, birth, 'age'))
    auth(client)
    response = client.get('/admin/candidat/age?rentree=2027')
    assert response.status_code == 200
    page = html.fromstring(response.text)
    assert page.xpath('//header[.//h1]//span[@class="sheet-age"]/text()') == [expected]


def test_candidate_age_after_birth_date_edit_and_leap_day_birthday(client, monkeypatch):
    seed(2026, 'age')
    auth(client)
    monkeypatch.setattr(application, 'paris_today', lambda: date(2026, 2, 28))
    assert client.post('/admin/candidat/age/informations', json={'date_naissance': '2008-02-29'}).json['ok']
    assert '<span class="sheet-age">17 ans</span>' in client.get('/admin/candidat/age').text
    monkeypatch.setattr(application, 'paris_today', lambda: date(2026, 3, 1))
    assert '<span class="sheet-age">18 ans</span>' in client.get('/admin/candidat/age').text


def test_candidate_sheet_retains_legacy_profiles_and_atomic_edits(client):
    seed(2026,'sheet')
    assert client.get('/admin/candidat/sheet').status_code==302
    assert client.post('/admin/candidat/sheet/informations',json={'prenom':'Alex'}).status_code==403
    with application.db() as conn:
        conn.execute("UPDATE candidats SET tel='0600000000',projet_qualites='rigoureux, curieux',projet_motivation='reussite',projet_recherche='sens',projet_travail='methodique' WHERE id='sheet'")
    auth(client)
    page=client.get('/admin/candidat/sheet');assert page.status_code==200
    for label in ['Fiche PDF','Supprimer le dossier','Rigueur','Curiosité','La réussite personnelle','Un métier qui a du sens','Je suis méthodique','panel-historique','panel-documents']:
        assert label in page.text
    for term in ['YPAREO','NEO','Intégration']:assert term not in page.text
    assert client.post('/admin/candidat/sheet/informations',json={'prenom':'Alex','email':'bad'}).status_code==400
    with application.db() as conn:assert conn.execute("SELECT prenom FROM candidats WHERE id='sheet'").fetchone()[0]=='Camille'
    assert client.post('/admin/candidat/sheet/informations',json={'prenom':'Alex','id':'unauthorized'}).json['ok']
    with application.db() as conn:assert conn.execute("SELECT prenom FROM candidats WHERE id='sheet'").fetchone()[0]=='Alex'
    logs=client.get('/admin/logs/sheet').json
    assert any(log['type']=='FICHE_MODIFIEE' for log in logs)
    assert client.get('/admin/candidat/missing').status_code==404
    assert client.post('/admin/update-status',json={'id':'sheet','value':'bad'}).status_code==400
    with client.session_transaction() as state: token=state['_candidate_message_csrf']
    assert client.post('/admin/update-status',json={'id':'missing','value':'validee','preview':True},headers={'X-CSRF-Token':token}).status_code==404
    assert client.post('/admin/ypareo-neo/sheet').status_code==404
    assert client.post('/admin/update-field',json={'id':'sheet','field':'label_ypareo','value':True}).status_code==400


def test_country_city_address_and_prefix_suggestions_with_safe_fallback(client,monkeypatch):
    import place_search
    place_search.search_places.cache_clear();place_search.department_communes.cache_clear()
    assert any(v['value']=='États-Unis' for v in client.get('/api/admission/suggestions?kind=country&q=etats').json['items'])
    calls=[]
    def fake_get(url,params):
        calls.append((url,params))
        if 'geo.api.gouv.fr' in url:return [{'nom':'Puget-sur-Argens','codesPostaux':['83480'],'code':'83099'}]
        if 'photon' in url:return {'features':[{'properties':{'name':'Londres','country':'Royaume-Uni'}}]}
        return {'features':[{'properties':{'name':'54 Chemin du Carreou','label':'54 Chemin du Carreou 83480 Puget-sur-Argens','city':'Puget-sur-Argens','postcode':'83480','type':'housenumber'}}]}
    monkeypatch.setattr(place_search,'_get',fake_get)
    for query in ['kind=city&q=Puget','kind=postcode&q=83480','kind=postcode&q=834','kind=address&q=54+chemin']:
        data=client.get('/api/admission/suggestions?'+query).json['items'][0]
        assert data['city']=='Puget-sur-Argens' and data['postcode']=='83480'
    data=client.get('/api/admission/suggestions?kind=city&q=Londres&country=Royaume-Uni').json['items'][0]
    assert data['city']=='Londres'
    assert all(url.startswith('https://') for url,params in calls)
    import requests
    monkeypatch.setattr(place_search,'_get',lambda *a: (_ for _ in ()).throw(requests.Timeout()))
    assert client.get('/api/admission/suggestions?kind=city&q=Uncached').json['unavailable']
    assert client.get('/api/admission/suggestions?kind=bad&q=ab').status_code==400
    place_search.search_places.cache_clear();place_search.department_communes.cache_clear()


def test_pdf_zip_and_single_candidate_actions_remain_available(client,tmp_path):
    import zipfile
    seed(2027,'document-test');auth(client)
    document=tmp_path/'piece.pdf';document.write_bytes(b'%PDF-1.4\n'+b' '*11000)
    with application.db() as conn:
        conn.execute("UPDATE candidats SET fichiers_cv=?,tel='0600000000' WHERE id='document-test'",(json.dumps([str(document)]),))
    files=client.get('/admin/files/document-test').json
    assert files[0]['filename']=='piece.pdf'
    result=client.get('/admin/files/download/document-test')
    assert result.status_code==200
    assert zipfile.ZipFile(io.BytesIO(result.data)).namelist()==['piece.pdf'];result.close()
    result=client.get('/admin/print/document-test')
    assert result.status_code==200 and result.data.startswith(b'%PDF-'),result.text[:100];result.close()
    assert client.post('/admin/update-field',json={'id':'document-test','field':'label_aps','value':True}).json['ok']
    assert client.post('/admin/update-field',json={'id':'document-test','field':'commentaires','value':'Note de test'}).json['ok']
    assert client.post('/admin/delete/document-test').json['ok']
    assert client.get('/admin/candidat/document-test').status_code==404


def test_status_notification_is_preserved_without_duplicate_send(client,monkeypatch):
    seed(2027,'notification-test','preinscription');auth(client)
    mail=[];sms=[]
    monkeypatch.setattr(application,'send_mail',lambda *a,**k:mail.append(a) or 'test-mail-id')
    monkeypatch.setattr(application,'send_sms_brevo',lambda *a,**k:sms.append(a) or 'test-sms-id')
    with application.db() as conn:conn.execute("UPDATE candidats SET tel='0600000000' WHERE id='notification-test'")
    client.get('/admin/candidat/notification-test')
    with client.session_transaction() as state: headers={'X-CSRF-Token':state['_candidate_message_csrf']}
    for _ in range(2):
        payload={'id':'notification-test','value':'validee'}
        preview=client.post('/admin/update-status',json={**payload,'preview':True},headers=headers)
        result=client.post('/admin/update-status',json={**payload,'preview_token':preview.json['preview_token']},headers=headers)
        assert result.status_code==200
    assert len(mail)==1 and len(sms)==1
    assert 'septembre 2027' in mail[0][2]
    assert client.get('/admin/logs/notification-test').json


def test_identity_names_normalized_before_storage_and_draft(client, monkeypatch):
    monkeypatch.setattr(application, 'campaign_is_open', lambda: True)
    p = payload(); p['nom'] = "  d’arc  "; p['prenom'] = "  élISE  marie-clAIRE "
    response = client.post('/submit', data=p, headers={'Accept': 'application/json'})
    assert response.status_code == 200
    with application.db() as conn:
        row = conn.execute('SELECT nom,prenom FROM candidats').fetchone()
    assert tuple(row) == ('D’ARC', 'Élise Marie-Claire')
    assert application.normalize_candidate_names({'resp_nom': ' martin ', 'resp_prenom': 'jean-luc'}) == {'resp_nom': 'MARTIN', 'resp_prenom': 'Jean-Luc'}


def test_nir_wrong_body_with_original_key_does_not_blame_only_key():
    valid, _ = application.validate_nir('208017512345646', '2008-01-01', 'Femme')
    assert valid
    ok, message = application.validate_nir('208017512345746', '2008-01-01', 'Femme')
    assert not ok
    assert '15 caractères' in message and 'n’importe où' in message


def test_candidate_photo_is_scoped_and_private(client, tmp_path):
    from PIL import Image
    seed(2027, 'photo-owner'); seed(2027, 'another-person')
    folder = tmp_path / 'uploads' / 'photo-owner'; folder.mkdir(parents=True)
    path = folder / 'identity.png'; Image.new('RGB', (800, 900), 'gold').save(path)
    with application.db() as conn:
        conn.execute('UPDATE candidats SET fichiers_photo=? WHERE id=?', (json.dumps([str(path)]), 'photo-owner'))
        conn.execute('UPDATE candidats SET fichiers_photo=? WHERE id=?', (json.dumps([str(path)]), 'another-person'))
    assert client.get('/admin/candidat/photo-owner/photo').status_code == 403
    assert client.get('/espace/unknown/photo').status_code == 404
    assert client.get('/espace/another-person/photo').status_code == 404
    response = client.get('/espace/photo-owner/photo')
    assert response.status_code == 200 and response.mimetype == 'image/jpeg'
    assert response.headers['Cache-Control'] == 'private, no-store'
    with Image.open(io.BytesIO(response.data)) as image:
        assert max(image.size) <= 600
    auth(client)
    assert client.get('/admin/candidat/photo-owner/photo').status_code == 200


def test_login_code_email_does_not_copy_administration(monkeypatch):
    import utils
    sent = []
    class Response:
        ok = True
        text = '{"messageId":"test-only"}'
        def json(self): return {'messageId': 'test-only'}
    monkeypatch.setattr(utils, 'BREVO_KEY', 'test-only')
    monkeypatch.setattr(utils.requests, 'post', lambda *a, **kw: (sent.append(kw['json']) or Response()))
    utils.send_mail('candidate@example.test', 'Code test', '<p>Test</p>', copy_admin=False)
    assert sent[0]['to'] == [{'email': 'candidate@example.test'}]
    utils.send_mail('candidate@example.test', 'Dossier test', '<p>Test</p>')
    assert len(sent[1]['to']) == 2


def test_existing_signed_links_survive_session_key_configuration(client, monkeypatch):
    import hashlib, hmac
    seed(2026, 'legacy-link')
    token = 'old-candidate-confirmation-token-long-enough'
    with application.db() as conn:
        conn.execute('UPDATE candidats SET token_confirm=?,token_confirm_exp=? WHERE id=?', (token, '2099-01-01T00:00:00', 'legacy-link'))
    application.snapshot_legacy_links(application.db)
    old_signature = hmac.new(b'dev-secret', token.encode(), hashlib.sha256).hexdigest()
    monkeypatch.setenv('SECRET_KEY', 'new-unique-test-session-key')
    assert application.verify_token(token, old_signature)
    assert not application.verify_token('new-token-not-in-snapshot-long-enough', old_signature)
    assert not application.verify_token(token, 'é')


def test_old_photo_prefix_is_resolved_inside_own_dossier(client, tmp_path):
    from PIL import Image
    seed(2026, 'old-photo')
    folder = tmp_path / 'uploads' / 'old-photo'; folder.mkdir(parents=True)
    Image.new('RGB', (30, 40), 'gold').save(folder / 'PhotoIdentite_old-photo.jpg')
    with application.db() as conn:
        conn.execute('UPDATE candidats SET fichiers_photo=? WHERE id=?', (json.dumps(['/former/disk/uploads/old-photo/PhotoIdentite_old-photo.jpg']), 'old-photo'))
    assert client.get('/espace/old-photo/photo').status_code == 200


def test_legacy_flat_photo_belongs_to_exact_dossier(client, tmp_path):
    from PIL import Image
    seed(2026, 'flat-owner'); seed(2026, 'flat-other')
    folder = tmp_path / 'uploads'; folder.mkdir()
    photo = folder / 'Photo_flat-owner.jpeg'
    Image.new('RGB', (30, 40), 'gold').save(photo)
    with application.db() as conn:
        for cid in ('flat-owner', 'flat-other'):
            conn.execute('UPDATE candidats SET fichiers_photo=? WHERE id=?', (json.dumps([str(photo)]), cid))
    assert client.get('/espace/flat-owner/photo').status_code == 200
    assert client.get('/espace/flat-other/photo').status_code == 404


def test_jpeg_filename_containing_mpo_photo_is_supported(client, tmp_path):
    from PIL import Image
    seed(2026, 'mpo-owner')
    folder = tmp_path / 'uploads' / 'mpo-owner'; folder.mkdir(parents=True)
    photo = folder / 'Photo_mpo-owner.jpeg'
    Image.new('RGB', (30, 40), 'gold').save(photo, format='MPO', save_all=True, append_images=[Image.new('RGB', (30, 40), 'white')])
    with Image.open(photo) as image: assert image.format == 'MPO'
    with application.db() as conn:
        conn.execute('UPDATE candidats SET fichiers_photo=? WHERE id=?', (json.dumps([str(photo)]), 'mpo-owner'))
    response = client.get('/espace/mpo-owner/photo')
    assert response.status_code == 200 and response.mimetype == 'image/jpeg'


def test_confirmed_candidate_link_leads_to_student_login(client, monkeypatch):
    monkeypatch.setattr(application.app, 'secret_key', 'candidate-login-test-only')
    seed(2027, 'student-preview')
    page = client.get('/espace/student-preview')
    assert page.status_code == 200
    from bs4 import BeautifulSoup
    candidate = BeautifulSoup(page.data, 'html.parser')
    assert 'Ton espace candidat' in candidate.get_text()
    link = candidate.select_one('.admission-student-link')
    assert link.get_text(strip=True) == 'Accéder à mon espace étudiant'
    assert '/espace/mot-de-passe-oublie' in client.get(link['href']).text
    assert 'googletagmanager.com' not in page.text
    assert 'cdn.brevo.com' not in page.text


def test_admin_print_opens_inline_and_missing_person_is_404(client):
    seed(2026, 'print-inline')
    assert client.get('/admin/print/print-inline').status_code == 403
    auth(client)
    response = client.get('/admin/print/print-inline')
    assert response.status_code == 200
    assert response.mimetype == 'application/pdf'
    assert response.headers['Content-Disposition'].startswith('inline;')
    assert response.headers['Cache-Control'] == 'private, no-store'
    assert client.get('/admin/print/no-such-person').status_code == 404


def test_certificate_preview_is_inline_pdf_even_for_legacy_links(client):
    from pypdf import PdfReader
    seed(2027, 'certificate-preview')
    auth(client)
    for route in ['generate_certificat', 'generate_certificat_presentiel']:
        response = client.get(f'/admin/{route}/certificate-preview?preview=1')
        assert response.status_code == 200
        assert response.mimetype == 'application/pdf'
        text=PdfReader(io.BytesIO(response.data)).pages[0].extract_text()
        assert '2027' in text and '2029' in text
        assert 'attachment' not in response.headers.get('Content-Disposition', '')
        preview = client.get(f'/admin/{route}/certificate-preview?ouvrir=1')
        assert preview.status_code == 200 and preview.mimetype == 'text/html'
        assert 'Certificat de scolarité.docx' in preview.text
        assert client.get(f'/admin/{route}/certificate-preview?download=1').headers['Content-Disposition'].startswith('attachment;')
    assert client.get('/admin/candidat/certificate-preview/certificat.pdf?download=1').headers['Content-Disposition'].startswith('inline;')


def test_old_upload_links_require_admin_and_forward_private_viewer(client, tmp_path):
    seed(2026, 'legacy-link')
    folder = tmp_path / 'uploads' / 'legacy-link'
    folder.mkdir(parents=True)
    (folder / 'proof.pdf').write_bytes(b'%PDF-1.4\n%%EOF')
    assert client.get('/uploads/proof.pdf').status_code == 403
    auth(client)
    response = client.get('/uploads/proof.pdf')
    assert response.status_code == 302
    assert response.location == '/admin/candidat/legacy-link/document/proof.pdf'
    response = client.get(response.location)
    assert response.headers['Content-Disposition'].startswith('inline;')


def test_retired_partner_portal_is_closed(client):
    with client.session_transaction() as state:
        state['polealternance'] = True
    assert client.get('/admin/pole-alternance').status_code == 410
    assert client.post('/login-pole', data={'email': 'old@example.test', 'password': 'unused'}).status_code == 410
    with client.session_transaction() as state:
        assert 'polealternance' not in state


def test_idf_application_no_longer_requires_or_notifies_partner(client, monkeypatch):
    monkeypatch.setattr(application, 'campaign_is_open', lambda: True)
    sent = []
    monkeypatch.setattr(application, 'send_mail', lambda recipient, *args, **kwargs: sent.append(recipient))
    data = payload()
    data.update(cherche_idf='oui', souhaite_accompagnement='oui')
    response = client.post('/submit', data=data)
    assert response.status_code in (200, 302), response.text
    assert not any('polealternance' in str(recipient) for recipient in sent)
    auth(client)
    html = client.get('/candidature?preview=1').text
    assert 'Pôle Alternance' not in html and 'name="souhaite_accompagnement"' not in html


def test_discovery_source_from_public_form_to_candidate_header(client, monkeypatch):
    from bs4 import BeautifulSoup
    monkeypatch.setattr(application, 'campaign_is_open', lambda:True)
    form = BeautifulSoup(client.get('/candidature').data, 'html.parser')
    assert {'Parcoursup','Google','Instagram','Salon ou forum','Bouche-à-oreille','Autre'} <= {
        option.text for option in form.select('[name=discovery_source] option')}
    for invalid in ('','inconnue'):
        assert client.post('/submit', data={**payload(), 'discovery_source':invalid}).status_code == 400
    assert client.post('/submit', data={**payload(), 'discovery_source':'Bouche-à-oreille'}).status_code == 302
    with application.db() as conn:
        row = conn.execute('SELECT id,discovery_source FROM candidats').fetchone()
        assert row['discovery_source'] == 'Bouche-à-oreille'
    auth(client)
    path = '/admin/candidat/'+row['id']
    assert 'Bouche-à-oreille' in BeautifulSoup(client.get(path).data, 'html.parser').select_one('.sheet-header').text
    assert client.post(path+'/informations', json={'discovery_source':'Google'}).status_code == 200
    assert client.post(path+'/informations', json={'discovery_source':'inconnue'}).status_code == 400
    seed(2026, 'existing-no-source')
    old = BeautifulSoup(client.get('/admin/candidat/existing-no-source').data, 'html.parser')
    assert 'Non renseignée' in old.select_one('.sheet-header').text
