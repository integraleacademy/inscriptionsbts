"""London invoices are issued only from a reviewed admin form; use a fake gateway."""
from io import BytesIO
import os
import threading

from flask import jsonify, send_file
import pytest
from werkzeug.serving import make_server

import london_mobility_invoice as billing
from test_london_mobility import application, auth, client, seed, london, account, contract


URL = '/admin/candidat/london/londres/facture'


def csrf(web):
    with web.session_transaction() as state:
        return state['_campus_csrf']


@pytest.fixture
def remote(monkeypatch):
    state = {'invoice': {'status':'none'}, 'posts':[], 'downloads':0}
    def gateway(cid, *, data=None, pdf=False):
        if pdf:
            state['downloads'] += 1
            if state['downloads'] == 1:
                return jsonify(error='PDF en préparation'), 409
            return send_file(BytesIO(b'%PDF-1.6\noriginal Qonto test'), mimetype='application/pdf',
                             as_attachment=True, download_name='FL-TEST.pdf')
        if data is not None:
            state['posts'].append(data)
            state['invoice'] = dict(data,status='issued',number='FL-TEST')
        return jsonify(invoice=state['invoice'])
    monkeypatch.setattr(billing,'gateway',gateway)
    return state


def add_contract(**fields):
    with application.db() as conn:
        account(conn)
        contract(conn,'london','321',external_number='0000456',deca_number='00-DECA',**fields)


def test_required_data_eligibility_identity_and_contract(london, remote):
    add_contract()
    data = dict(csrf_token=csrf(london), first_name='Camille', last_name='TEST', amount='87,53',
                deca='00-DECA', dossier='0000456', payer='OPCO EP', contract_id='ep-321')
    assert london.post(URL, data=dict(data,csrf_token='bad')).status_code==400
    assert london.post(URL, data=dict(data,contract_id='other')).status_code==409
    assert london.post(URL, data=dict(data,dossier='autre')).status_code==409
    for value in ('0','0,00','-4','NaN','34,555'):
        assert london.post(URL, data=dict(data,amount=value)).status_code==422
    with application.db() as conn:
        conn.execute("UPDATE candidats SET nom='' WHERE id='london'")
    assert london.post(URL,data=dict(data,last_name='',contract_id='')).status_code==422
    assert not remote['posts']
    assert london.post(URL,data=dict(data,last_name='Nom saisi',contract_id='')).json['invoice']['status']=='issued'
    with application.db() as conn:
        conn.execute("UPDATE candidats SET mode='distanciel' WHERE id='london'")
    assert london.post(URL,data=data).status_code==409
    assert len(remote['posts'])==1
    with london.session_transaction() as state: state.clear()
    assert london.get(URL+'/pdf').status_code==403
    assert london.get(URL).status_code==403


def test_internal_number_cannot_fill_missing_opco_dossier(london):
    from london_mobility import contracts
    add_contract(internal_number='0000456')
    with application.db() as conn:
        row=dict(conn.execute("SELECT * FROM candidats WHERE id='london'").fetchone())
        assert not contracts(conn,row)[0]['opco_file_number']


@pytest.mark.skipif(os.getenv('RUN_LONDON_BROWSER_TESTS')!='1', reason='Chromium runs in the London workflow')
@pytest.mark.parametrize('width,known',[(1440,True),(390,False)])
def test_invoice_in_chromium(london, remote, tmp_path, width, known):
    from playwright.sync_api import sync_playwright,expect
    if known:
        add_contract()
    else:
        with application.db() as conn:
            conn.execute("UPDATE candidats SET prenom='' WHERE id='london'")
    server=make_server('127.0.0.1',0,application.app,threaded=True)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    origin=f'http://127.0.0.1:{server.server_port}'
    try:
        with sync_playwright() as p:
            with p.chromium.launch() as browser:
                context=browser.new_context(viewport={'width':width,'height':900})
                context.route('**/*',lambda route:route.continue_() if route.request.url.startswith(origin+'/') else route.abort())
                cookie=london.get_cookie(application.app.config.get('SESSION_COOKIE_NAME','session'))
                context.add_cookies([{'name':cookie.key,'value':cookie.value,'url':origin}])
                page=context.new_page()
                page.goto(origin+'/admin/candidat/london#londres',wait_until='domcontentloaded')
                page.get_by_role('tab',name='Facture Qonto').click()
                panel=page.locator('#london-panel-facture')
                amount=panel.get_by_label('Montant à facturer')
                expect(amount).to_have_value('')
                expect(panel.get_by_role('button',name='Générer la facture Qonto')).to_be_hidden()
                amount.fill('784,23')
                panel.get_by_role('button',name='Continuer').click()
                expect(panel.get_by_label('Nom de l’apprenti',exact=True)).to_have_value('TEST')
                if known:
                    expect(panel.get_by_label('Numéro DECA')).to_have_value('00-DECA')
                    expect(panel.get_by_label('Numéro de dossier OPCO')).to_have_value('0000456')
                else:
                    panel.get_by_role('button',name='Générer la facture Qonto').click()
                    assert not remote['posts']
                    for label,value in [('Prénom de l’apprenti','Camille'),('Numéro DECA','00-DECA'),
                                        ('Numéro de dossier OPCO','0000456'),('OPCO destinataire','AKTO')]:
                        panel.get_by_label(label,exact=True).fill(value)
                panel.get_by_role('button',name='Générer la facture Qonto').click()
                for repeat in range(2):
                    if repeat:
                        page.reload(wait_until='domcontentloaded')
                    with page.expect_popup() as event, page.expect_response(
                            lambda res: res.url.endswith('/facture/pdf') and res.status == 200, timeout=16000) as pdf:
                        panel.get_by_role('link',name='Ouvrir le PDF').click()
                    assert pdf.value.body()==b'%PDF-1.6\noriginal Qonto test'
                    assert event.value != page
                    assert remote['downloads']==2+repeat
                    event.value.close()
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                assert len(remote['posts'])==1
    finally:
        server.shutdown();thread.join(timeout=5)
