"""Journey through the London sheet. Local test data and fake services only."""
from io import BytesIO
import os
import threading

from bs4 import BeautifulSoup
import pytest
from werkzeug.serving import make_server

from test_london_automatic import (
    application, auth, client, london, automatic, signing, run, resolve, send_auto, action,
)
from test_london_invoice import remote
from test_london_mobility import data, post, versions

SHEET = '/admin/candidat/london'
TRIPS = '/admin/voyage-londres/api/inscriptions'


def panel(client):
    page = client.get(SHEET)
    assert page.status_code == 200
    return BeautifulSoup(page.data, 'html.parser').select_one('[data-london-workspace]')


def test_preview_is_read_only_and_changed_contact_blocks_send(automatic, signing):
    root = panel(automatic)
    url = root.select_one('a[href*="apercu.pdf"]')['href']
    response = automatic.get(url)
    assert response.mimetype == 'application/pdf' and response.data.startswith(b'%PDF')
    assert response.headers['Cache-Control'] == 'private, no-store'
    assert not versions() and not automatic.get(TRIPS).json['inscriptions'] and not signing.calls
    fingerprint = root.select_one('[name=reviewed_fingerprint]')['value']
    with application.db() as conn:
        conn.execute("UPDATE companies SET phone='0711111111' WHERE id='company'")
    assert automatic.get(url).status_code == 409
    assert send_auto(automatic, reviewed_fingerprint=fingerprint).status_code == 409
    assert not versions() and not signing.calls
    with automatic.session_transaction() as session:
        session.clear()
    assert automatic.get(url).status_code == 403


def test_stay_changes_are_scoped_and_locked_when_signing(automatic, signing):
    old = data(automatic, action='stay', mobility_start='2027-11-12', mobility_end='2027-11-08')
    assert post(automatic, old).status_code == 400
    old.update(mobility_start='2027-11-09', mobility_end='2027-11-13', mobility_cost='1 325,65')
    assert post(automatic, old).status_code == 200
    assert post(automatic, old).status_code == 409
    assert not versions() and not automatic.get(TRIPS).json['inscriptions'] and not signing.calls
    resolved = resolve()
    assert resolved['values']['mobility_start'] == '2027-11-09'
    assert resolved['values']['mobility_cost'] == '1325.65'
    assert send_auto(automatic, reviewed_fingerprint=resolved['fingerprint']).status_code == 202
    assert post(automatic, data(automatic, action='stay')).status_code == 409


def test_steps_signature_funding_passport_and_duplicate_protection(automatic, signing):
    assert send_auto(automatic).status_code == 202
    run()
    signing.latest['signers'][0]['status'] = 'signed'
    assert action(automatic,'refresh').status_code == 200
    root = panel(automatic)
    assert root['data-current'] == 'convention'
    assert '1 sur 2 signatures' in root.text
    assert 'Relancer l’étudiant' in root.text and 'Relancer l’entreprise' not in root.text
    signing.complete()
    assert action(automatic,'refresh').status_code == 200
    root = panel(automatic)
    row = automatic.get(TRIPS).json['inscriptions'][0]
    assert row['london_action'] == 'À transmettre à l’OPCO' and row['has_london_sheet']
    assert root['data-current'] == 'opco' and 'PDF signé' in root.text
    assert '3 fichiers' in root.text
    url = root['data-trip-url']
    headers = {'X-CSRF-Token':root['data-trip-csrf'], 'X-London-Version':root['data-version']}
    assert automatic.patch(url, json={'convention':'Transmise OPCO'}, headers=headers).status_code == 200
    assert automatic.patch(url, json={'opco':1}, headers=headers).status_code == 409
    assert automatic.patch(url+'/passeport', json={'passeport':0}, headers=headers).status_code == 409
    headers.pop('X-London-Version')
    assert panel(automatic)['data-current'] == 'opco'
    assert automatic.patch(url, json={'opco':1,'immigration':1,'billet':1,'hebergement':1},headers=headers).status_code == 200
    passport = {'passeport':1, 'numero_passeport':'FICTIF12345', 'passeport_delivrance':'2025-01-02',
                'passeport_expiration':'2027-11-10'}
    assert automatic.patch(url+'/passeport',json=passport,headers=headers).status_code == 200
    root = panel(automatic)
    assert root['data-current'] == 'sejour' and 'expire avant le retour' in root.text
    assert 'FICTIF12345' not in str(root)
    passport['passeport_expiration'] = '2030-01-01'
    assert automatic.patch(url+'/passeport',json=passport,headers=headers).status_code == 200
    assert panel(automatic)['data-current'] == 'facture'
    assert len(signing.requests) == 1


def test_manual_signature_and_trip_files_are_not_reissued_or_miscounted(automatic, signing):
    csrf = {'X-CSRF-Token':panel(automatic)['data-trip-csrf']}
    assert automatic.post(TRIPS,json={'candidat_id':'london'},headers=csrf).status_code == 200
    url = panel(automatic)['data-trip-url']
    assert automatic.patch(url,json={'convention':'Signée'},headers=csrf).status_code == 200
    upload = {'categorie':'Convention signée','documents':(BytesIO(b'%PDF-1.6'), 'papier.pdf')}
    assert automatic.post(url+'/documents',data=upload,headers=csrf).status_code == 200
    root = panel(automatic)
    assert root['data-current'] == 'opco' and '1 fichier' in root.text and 'papier.pdf' in root.text
    assert not root.select('[data-london-send]') and send_auto(automatic).status_code == 409
    assert not versions() and not signing.calls
    assert automatic.patch(url,json={'statut':'annulee'},headers=csrf).status_code == 200
    root = panel(automatic)
    assert 'Réactiver l’inscription' in root.text and 'papier.pdf' in root.text
    assert not root.select('[data-ln-upload],[data-ln-passport],[data-ln-field],[data-london-send]')


@pytest.mark.skipif(os.getenv('RUN_LONDON_BROWSER_TESTS')!='1', reason='Chromium required')
def test_browser_confirm_or_back_and_manage_trip(automatic, signing, remote):
    from playwright.sync_api import sync_playwright,expect
    server = make_server('127.0.0.1',0,application.app,threaded=True)
    thread = threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    origin = f'http://127.0.0.1:{server.server_port}'
    try:
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            context = browser.new_context(viewport={'width':1400,'height':1000})
            context.route('**/*',lambda route:route.continue_() if route.request.url.startswith(origin+'/') else route.abort())
            cookie = automatic.get_cookie(application.app.config.get('SESSION_COOKIE_NAME','session'))
            context.add_cookies([{'name':cookie.key,'value':cookie.value,'url':origin}])
            page = context.new_page()
            page.set_default_timeout(10000)
            errors = []
            page.on('pageerror', lambda e:errors.append(str(e)))
            page.goto(origin+SHEET+'#londres',wait_until='domcontentloaded')
            root = page.locator('#panel-londres')
            expect(root.get_by_text('Vérifier la convention avant l’envoi')).to_be_visible()
            root.locator('[data-ln-edit-stay]').click()
            root.locator('[name=mobility_cost]').fill('1495,50')
            root.get_by_text('Enregistrer le séjour', exact=True).click()
            expect(root.get_by_text('Séjour enregistré. Aucun document envoyé.')).to_be_visible()
            assert resolve()['values']['mobility_cost'] == '1495.50'
            root.locator('[data-ln-register]').first.click()
            expect(root.get_by_text('Inscrit au voyage',exact=True)).to_be_visible()
            for width in (1400, 390):
                page.set_viewport_size({'width':width,'height':980})
                root.locator('[data-ln-review]').click()
                modal = root.locator('[data-ln-confirm]')
                expect(modal).to_be_visible()
                expect(modal.get_by_text('Confirmer l’envoi à 2 signataires')).to_be_visible()
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                modal.get_by_role('button',name='Retour').click()
                assert not versions() and not signing.calls
            root.locator('#london-tab-sejour').click()
            root.get_by_label('Billet réservé').check()
            root.get_by_text('Enregistrer les préparatifs').click()
            expect(root.get_by_text('Préparatifs enregistrés.')).to_be_visible()
            expect(root.get_by_label('Billet réservé')).to_be_checked()
            root.locator('[data-ln-passport]').click()
            root.locator('[name=numero_passeport]').fill('FICTIF12345')
            root.locator('[name=passeport_delivrance]').fill('2025-01-01')
            root.locator('[name=passeport_expiration]').fill('2027-03-01')
            expect(root.locator('[data-expiry-warning]')).to_be_visible()
            root.locator('[name=passeport_expiration]').fill('2031-01-01')
            root.get_by_text('Enregistrer le passeport').click()
            expect(root.get_by_text('Passeport enregistré.')).to_be_visible()
            root.locator('#london-tab-opco').click()
            root.locator('[data-ln-category]').click()
            expect(root.locator('select[name=categorie]')).to_have_value('Accord de prise en charge OPCO')
            root.locator('[name=documents]').set_input_files({'name':'test.pdf','mimeType':'application/pdf','buffer':b'%PDF-1.4'})
            root.get_by_text('Ajouter les fichiers').click()
            expect(root.get_by_text('Justificatifs ajoutés au dossier.')).to_be_visible()
            root.locator('#london-tab-convention').click()
            root.locator('[data-ln-review]').click()
            with page.expect_response('**/preparer-et-envoyer') as send:
                root.locator('[data-ln-send-now]').click()
            assert send.value.status == 202
            run()
            expect(root.locator('#london-dialog-title')).to_have_text('Invitations envoyées',timeout=15000)
            root.locator('[data-london-dialog-close]').click()
            expect(root.get_by_text('Signatures en cours', exact=True)).to_be_visible()
            assert len(signing.requests)==1 and not remote['posts']
            root.get_by_text('Tous les participants').click()
            group = page.locator('#participantSummary')
            expect(group.get_by_text('Signatures en cours')).to_be_visible()
            page.locator('[data-filter=signatures]').click()
            expect(group.get_by_text('Camille TEST')).to_be_visible()
            page.locator('#participantQuery').fill('absent')
            expect(group.get_by_text('Aucun participant',exact=False)).to_be_visible()
            page.locator('#resetFilter').click()
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            page.set_viewport_size({'width':1400,'height':980})
            group.get_by_text('Gérer',exact=True).click()
            expect(page.locator('#participantDetails')).to_be_visible()
            page.locator('#switchView').click()
            group.get_by_text('Ouvrir le dossier').click()
            expect(root.get_by_text('Signatures en cours', exact=True)).to_be_visible()
            assert not errors, errors
    finally:
        server.shutdown()
        thread.join(timeout=5)
