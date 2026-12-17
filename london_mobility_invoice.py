"""Admin-only London billing through the existing Gestion Stagiaires Qonto account."""
from contextlib import closing
import hmac
from io import BytesIO
import os
import re
from urllib.parse import quote

from flask import abort, jsonify, request, send_file
import requests
from werkzeug.utils import secure_filename

from training_programs import BTS_LABELS
from wedof_contract_data import FINANCERS

ORIGIN = 'https://gestionstagiaires-r5no.onrender.com'
SCOPE = b'bts:london-mobility-invoices:v1'
FIELDS = ('amount', 'first_name', 'last_name', 'deca', 'dossier', 'payer', 'tax', 'street', 'postcode', 'city')


def gateway(cid, *, data=None, pdf=False):
    key = os.getenv('BTS_IMPORT_API_KEY', '').strip()
    if len(key) < 32:
        return jsonify(error='La connexion à la facturation de Gestion Stagiaires doit être configurée.'), 503
    url = f'{ORIGIN}/api/integrations/bts/candidats/{quote(cid, safe="")}/london-invoice'
    headers = {'Authorization': 'Bearer ' + hmac.digest(key.encode(), SCOPE, 'sha256').hex(),
               'Accept': 'application/pdf' if pdf else 'application/json'}
    try:
        with requests.request('POST' if data is not None else 'GET', url + ('/pdf' if pdf else ''),
                              json=data, headers=headers, allow_redirects=False, timeout=(5, 65)) as upstream:
            if upstream.status_code == 200 and pdf and upstream.content.startswith(b'%PDF'):
                name = requests.utils.unquote(upstream.headers.get('Content-Disposition', '').partition('filename=')[2].strip('"'))
                return send_file(BytesIO(upstream.content), mimetype='application/pdf', as_attachment=False,
                                 download_name=secure_filename(name) or 'Facture-mobilite-Londres.pdf', max_age=0)
            if upstream.status_code in (200, 409, 422, 502, 503, 504) and 'application/json' in upstream.headers.get('Content-Type', ''):
                result = upstream.json()
                if isinstance(result, dict) and (('invoice' in result and not pdf) or 'error' in result):
                    return jsonify(result), upstream.status_code
            if pdf and upstream.status_code == 404:
                return jsonify(error='Aucune facture disponible pour cet apprenti.'), 404
    except (requests.RequestException, ValueError):
        pass
    return jsonify(error='La facturation Qonto est momentanément indisponible. Réessayez depuis cette fiche.'), 503


def register_invoice(app, connect, guard):
    from london_mobility import contracts
    base = '/admin/candidat/<cid>/londres/facture'

    def candidate(conn, cid):
        found = conn.execute('SELECT * FROM candidats WHERE id=?', (cid,)).fetchone()
        if not found or found['bts'] not in BTS_LABELS:
            abort(404)
        return dict(found)

    @app.route(base, methods=['GET', 'POST'])
    def london_invoice(cid):
        writing = request.method == 'POST'
        guard(writing)
        payload = None
        with closing(connect()) as conn:
            row = candidate(conn, cid)
            if writing:
                trip = conn.execute('SELECT statut FROM voyage_londres_inscriptions WHERE candidat_id=?', (cid,)).fetchone()
                if row['mode'] != 'presentiel' or (trip and trip['statut'] == 'annulee'):
                    return jsonify(error='La facturation nécessite un séjour en présentiel en cours de préparation ou confirmé.'), 409
                payload = {key: request.form.get(key, '').strip() for key in FIELDS}
                source = {'first_name': row.get('prenom'), 'last_name': row.get('nom')}
                selected = request.form.get('contract_id')
                if selected:
                    contract = next((c for c in contracts(conn, row) if c['id'] == selected), None)
                    if not contract:
                        return jsonify(error='Le contrat sélectionné a changé. Rechargez la fiche.'), 409
                    source.update(deca=contract.get('deca_number'), dossier=contract.get('opco_file_number'),
                                  payer=FINANCERS.get(contract.get('financer')))
                for key, value in source.items():
                    if value and str(value).strip() != payload[key]:
                        return jsonify(error='Les informations de la fiche ont changé. Rechargez-la pour les vérifier.'), 409
                missing = [key for key in ('first_name', 'last_name', 'deca', 'dossier', 'payer') if not payload[key]]
                if missing:
                    return jsonify(error='Complétez les informations obligatoires avant de générer la facture.', fields=missing), 422
                if not re.fullmatch(r'[0-9]{1,9}(?:[.,][0-9]{1,2})?', payload['amount']) or not any(c in '123456789' for c in payload['amount']):
                    return jsonify(error='Saisissez un montant positif avec deux décimales au maximum.', fields=['amount']), 422
        return gateway(cid, data=payload)

    @app.get(base + '/pdf')
    def london_invoice_pdf(cid):
        guard()
        with closing(connect()) as conn:
            candidate(conn, cid)
        return gateway(cid, pdf=True)

    @app.after_request
    def london_invoice_headers(response):
        if request.endpoint in ('london_invoice', 'london_invoice_pdf'):
            response.headers.update({'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})
        return response
