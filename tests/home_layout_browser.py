"""Run with pytest tests/home_layout_browser.py using Chromium and synthetic accounts."""
import os
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright
from test_campus_tests import ROOT, campus, client


def test_reset_home_restores_the_original_columns_and_preserves_personal_items(campus, tmp_path):
    session, headers = campus

    def respond(route):
        url = urlsplit(route.request.url)
        if url.hostname != 'localhost' or route.request.method != 'GET':
            return route.abort()
        response = session.get(url.path + ('?' + url.query if url.query else ''), follow_redirects=True)
        route.fulfill(status=response.status_code, content_type=response.content_type, body=response.data)

    # Compare both order and parents. The default has several columns and a
    # trainer directory outside the widget container, unlike a custom layout.
    structure = 'els => els.map(el => [el.dataset.widget, el.parentElement.className])'
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv('CHROMIUM_EXECUTABLE_PATH'))
        page = browser.new_page(reduced_motion='reduce', locale='fr-FR')
        page.route('**/*', respond)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.set_default_timeout(6000)
        widgets = page.locator('[data-widget]')
        quick = page.locator('.hw-quick-reset')
        editor = page.locator('.hw-editor')
        for space, path in [('espace','/espace/mon-dossier'), ('formateur','/formateur'), ('entreprise','/entreprise')]:
            note = 'Préparer le rendez-vous · ' + space
            assert session.post(f'{ROOT}/{space}/pense-betes', headers=headers, json={
                'action':'create', 'body':note, 'kind':'note', 'color':'mint'}).status_code == 200
            page.set_viewport_size({'width':1366,'height':820})
            page.goto('http://localhost' + ROOT + path)
            expect(page.locator('.memo-text')).to_have_text(note)
            expect(quick).to_be_hidden()
            initial = widgets.evaluate_all(structure)
            page.evaluate("localStorage.setItem('ia.layout.v1.demo.student.someone-else','keep')")
            page.locator('.hw-open').click()
            expect(editor.locator('.hw-reset')).to_be_disabled()
            editor.locator('.hw-down').first.click()
            editor.locator('.hw-save').click()
            custom = widgets.evaluate_all(structure)
            assert custom[0][0] == initial[1][0]
            page.reload()
            expect(quick).to_be_visible()
            assert widgets.evaluate_all(structure) == custom
            page.locator('.ia-page-head').screenshot(path=str(tmp_path / f'{space}-custom.png'))
            quick.click()
            expect(quick).to_be_hidden()
            assert widgets.evaluate_all(structure) == initial
            expect(page.locator('.memo-text')).to_have_text(note)
            page.locator('.hw-undo').click()
            page.reload()
            assert widgets.evaluate_all(structure) == custom
            page.set_viewport_size({'width':375,'height':667})
            page.locator('.hw-open').click()
            expect(editor.locator('.hw-reset')).to_be_in_viewport()
            editor.screenshot(path=str(tmp_path / f'{space}-editor.png'))
            editor.locator('.hw-reset').click()
            expect(editor).to_be_hidden()
            assert widgets.evaluate_all(structure) == initial
            page.locator('.ia-page-head').screenshot(path=str(tmp_path / f'{space}-reset.png'))
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            page.reload()
            expect(page.locator('.memo-text')).to_have_text(note)
            expect(quick).to_be_hidden()
            assert widgets.evaluate_all(structure) == initial
            assert page.evaluate("localStorage.getItem('ia.layout.v1.demo.student.someone-else')") == 'keep'
        assert not errors, errors
        browser.close()
