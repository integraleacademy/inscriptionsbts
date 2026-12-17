"""Only synthetic students, employers and contracts. Never contact an external service."""
import os
import threading
import pytest
from werkzeug.serving import make_server

from test_london_automatic import application, auth, client, london, automatic, signing
from test_admissions_2027 import seed
from opco_fixtures import account, contract
from london_roster import overview

URL = '/admin/voyage-londres'
LIST = URL + '/api/inscriptions'
ADD = URL + '/api/completer'


def csrf(client):
    with client.session_transaction() as state:
        return {'X-CSRF-Token': state['voyage_csrf']}


def attach(conn, cid, start='2026-09-01', end='2028-08-31'):
    conn.execute("INSERT INTO company_students VALUES(?,'company',?,?, '', '2026-01-01')", (cid, start, end))


def place(conn, cid, level, intake, first, last):
    conn.execute("""INSERT INTO promotions(id,nom,bts,niveau,rentree_annee,date_debut,date_fin,created_at,updated_at)
                    VALUES(?, 'Groupe de test','MCO',?,?,?,?, '2026-12-01', '2026-12-01')""",
                 (cid, level, intake, first, last))
    conn.execute("INSERT INTO student_promotions VALUES(?,?, '2026-09-01')", (cid, cid))


def candidates(web):
    result = web.get(LIST)
    assert result.status_code == 200 and result.headers['Cache-Control'] == 'private, no-store'
    return {r['candidat_id']: r for r in result.json['suggestions'] + result.json['inscriptions']}


def test_level_at_trip_and_all_bts_only(automatic):
    for cid, intake in [('next',2027), ('past',2025), ('old2',2026), ('delayed',2026), ('direct',2027),
                        ('future',2026), ('remote',2026), ('duplicate',2026), ('inactive',2026),
                        ('other-course',2026), ('unnamed',2026)]:
        seed(intake,cid)
    with application.db() as conn:
        for cid, in conn.execute("SELECT id FROM candidats WHERE id NOT IN ('london','other')"):
            attach(conn,cid)
        place(conn, 'future', 1, 2026, '2026-09-01', '2027-07-07')
        place(conn, 'old2', 2, 2026, '2026-09-01', '2027-08-31')
        place(conn, 'direct', 2, 2027, '2027-09-01', '2028-07-07')
        place(conn, 'delayed', 1, 2026, '2027-09-01', '2028-06-30')
        conn.execute("UPDATE candidats SET statut='annulee' WHERE id='inactive'")
        conn.execute("UPDATE candidats SET bts_duplicate_of='london' WHERE id='duplicate'")
        conn.execute("UPDATE candidats SET bts='BACHELOR-DMS' WHERE id='other-course'")
        conn.execute("UPDATE candidats SET mode='distanciel' WHERE id='remote'")
        conn.execute("UPDATE candidats SET mode='' WHERE id='unnamed'")
        conn.execute("UPDATE companies SET active=0")
    result=candidates(automatic)
    assert {cid for cid, r in result.items() if r['scope']=='expected'}=={'future','london','direct'}
    assert result['unnamed']['scope']=='review' and result['other']['scope']=='unlinked'
    assert len(result)==5
    with application.db() as conn:
        counts = overview(conn)
        assert counts['expected']==counts['missing']=={'MCO':2,'MOS':1}
        assert counts['registered']=={} and counts['unlinked']==1
    assert all(not {'date_naissance','siret','tel','email','contract_start'} & row.keys() for row in result.values())
    assert automatic.get(LIST).json['inscriptions']==[]


def test_employment_evidence_and_uncertain_periods(automatic):
    for cid in ('expired','future','pending','broken','failed','inclusive','breach','mixed','ambiguous','different','declared'):
        seed(2026,cid)
    with application.db() as conn:
        account(conn)
        contract(conn,'other',contract_start='2027-11-08',contract_end='2027-11-12')
        attach(conn,'expired',end='2027-11-11')
        attach(conn,'future',start='2027-11-09')
        attach(conn,'inclusive',start='2027-11-08',end=None)
        contract(conn,'pending',state='pendingAcceptation')
        contract(conn,'failed',state='refused')
        contract(conn,'broken',state='broken')
        contract(conn,'breach',contract_break_date='2027-11-12')
        attach(conn,'mixed')
        contract(conn,'mixed',employer_siret='44444444444444')
        contract(conn,'ambiguous')
        contract(conn,'ambiguous')
        contract(conn,'different',apprentice_first_name='Emma')
        conn.execute("UPDATE candidats SET entreprise_trouvee='oui' WHERE id='declared'")
    result=candidates(automatic)
    assert {cid for cid, r in result.items() if r['scope']=='expected'}=={'london','inclusive','other'}
    assert {cid for cid, r in result.items() if r['scope']=='unlinked'}=={'failed','different','declared'}
    assert len([r for r in result.values() if r['scope']=='review'])==7
    assert result['other']['employer']=='Entreprise Exemple'


def test_synchronization_is_explicit_atomic_idempotent_and_preserves_history(automatic, signing):
    headers=csrf(automatic)
    with application.db() as conn:
        attach(conn,'other')
    for ids in ([], ['london','london'], [1], [''], 'not-a-list'):
        assert automatic.post(ADD,json={'ids':ids},headers=headers).status_code==400
    assert automatic.post(ADD,json={'ids':['london']}).status_code==400
    both={'ids':['london','other']}
    assert automatic.get(ADD).status_code==405
    assert len(candidates(automatic))==2
    with application.db() as conn:
        conn.execute("UPDATE candidats SET mode='distanciel' WHERE id='other'")
    assert automatic.post(ADD,json=both,headers=headers).status_code==409
    assert automatic.get(LIST).json['inscriptions']==[]
    with application.db() as conn:
        conn.execute("UPDATE candidats SET mode='presentiel' WHERE id='other'")
    assert automatic.post(ADD,json=both,headers=headers).json['added']==2
    rows=candidates(automatic)
    iid=rows['london']['id']
    assert automatic.patch(LIST+'/'+iid,json={'convention':'Signée','billet':1},headers=headers).status_code==200
    assert automatic.post(ADD,json=both,headers=headers).json['added']==0
    assert candidates(automatic)['london']['convention']=='Signée'
    assert automatic.patch(LIST+'/'+iid,json={'statut':'annulee'},headers=headers).status_code==200
    assert automatic.post(ADD,json=both,headers=headers).status_code==409
    with application.db() as conn:
        conn.execute("UPDATE candidats SET mode='distanciel' WHERE id='other'")
        assert conn.execute("SELECT count(*) FROM logs WHERE type='Inscription au voyage à Londres'").fetchone()[0]==2
        assert conn.execute("SELECT count(*) FROM london_mobility_versions").fetchone()[0]==0
    result=candidates(automatic)
    assert result['other']['scope']=='outside'
    assert result['london']['scope']=='cancelled' and result['london']['billet']==1 and result['london']['id']==iid
    assert not signing.calls
    with automatic.session_transaction() as state:
        state.clear()
    assert automatic.post(ADD,json=both,headers=headers).status_code==403


@pytest.mark.skipif(os.getenv('RUN_LONDON_BROWSER_TESTS')!='1',reason='Chromium required')
def test_browser_roster_filter_and_safe_add(automatic, signing, tmp_path):
    from playwright.sync_api import sync_playwright,expect
    with application.db() as conn:
        attach(conn,'other')
        conn.execute("UPDATE candidats SET nom='MARTIN',prenom='Lou' WHERE id='other'")
        conn.execute("UPDATE companies SET name='Entreprise Démo & Associés'")
    seed(2026,'unlinked')
    server=make_server('127.0.0.1',0,application.app,threaded=True)
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    origin=f'http://127.0.0.1:{server.server_port}'
    try:
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            context=browser.new_context(viewport={'width':1420,'height':1000})
            context.route('**/*',lambda route:route.continue_() if route.request.url.startswith(origin+'/') else route.abort())
            cookie=automatic.get_cookie(application.app.config.get('SESSION_COOKIE_NAME','session'))
            context.add_cookies([{'name':cookie.key,'value':cookie.value,'url':origin}])
            page=context.new_page()
            page.set_default_timeout(10000)
            errors=[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(origin+URL,wait_until='domcontentloaded')
            expect(page.locator('#rosterTotal')).to_contain_text('2 étudiants avec entreprise')
            expect(page.locator('.vl-proposal')).to_have_count(2)
            page.locator('#participantQuery').fill('demo')
            expect(page.locator('.vl-proposal')).to_have_count(2)
            page.locator('#courseFilter').select_option('MOS')
            expect(page.locator('.vl-proposal')).to_have_count(1)
            page.locator('#addSelected').click()
            expect(page.locator('#addList li')).to_have_count(1)
            page.locator('#closeAdd').click()
            assert automatic.get(LIST).json['inscriptions']==[]
            page.locator('[data-group=unlinked]').click()
            expect(page.locator('#addPanel')).to_be_hidden()
            page.locator('[data-group=missing]').click()
            expect(page.locator('.vl-proposal')).to_have_count(2)
            for width in (1420,390):
                page.set_viewport_size({'width':width,'height':1050})
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                page.screenshot(path=str(tmp_path/f'roster{width}.png'),full_page=True)
            page.locator('#addSelected').click()
            expect(page.locator('#addList li')).to_have_count(2)
            page.locator('#confirmAdd').click()
            expect(page.locator('#rosterDetail')).to_contain_text('Liste à jour')
            expect(page.locator('#participantSummary article')).to_have_count(2)
            expect(page.locator('[data-filter=active] strong')).to_have_text('2')
            expect(page.locator('#addPanel')).to_be_hidden()
            page.screenshot(path=str(tmp_path/'added390.png'),full_page=True)
            assert not signing.calls and not errors
    finally:
        server.shutdown()
        thread.join(timeout=5)
