"""Deliver and archive the confirmation email for a recorded BTS commission decision."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import logging
import re
from uuid import NAMESPACE_URL, uuid5

from campaign import ADMISSION_YEAR
from candidate_workflows import prepare_workflow, REMIND_SUBJECTS, VALIDATION_SUBJECT
from email_archive import archived_body, preview_html
from training_programs import is_bts_program
from utils import MailOutcomeUnknown


# The recorded decision is the durable queue, including decisions made before email delivery existed.
PENDING = """
    FROM candidats c
    JOIN logs decision ON decision.rowid=(
        SELECT l.rowid FROM logs l WHERE (l.candidat_id=c.id OR l.cid=c.id)
        AND l.type='STATUT_CHANGE' ORDER BY l.rowid DESC LIMIT 1)
    LEFT JOIN logs delivery ON delivery.id='commission-mail-' || decision.id
    WHERE c.statut='validee' AND c.rentree_annee>=:year
      AND CASE WHEN json_valid(decision.payload) THEN
          json_extract(decision.payload,'$.origine')='commission' AND
          json_extract(decision.payload,'$.statut')='validee' END
      AND (delivery.id IS NULL OR (delivery.type='MESSAGE_ECHEC' AND delivery.created_at<=:retry_before))
"""


def already_notified(conn, row):
    subjects = (VALIDATION_SUBJECT, 'Intégrale Academy – Candidature validee',
                REMIND_SUBJECTS['candidature_validee'])
    events = conn.execute("""SELECT type,payload FROM logs WHERE (candidat_id=? OR cid=?)
        AND rowid>? AND type IN ('MAIL_ENVOYE','RELANCE_ENVOYEE')""",
        (row['id'], row['id'], row['decision_rowid']))
    for kind, raw in events:
        if kind == 'RELANCE_ENVOYEE':
            receipt = re.search(r'^candidature_validee / mail_id: (\S+)', raw or '')
            if receipt and receipt[1].lower() not in ('false', 'none', 'null', '/'):
                return True
            continue
        try:
            data = json.loads(raw or '{}')
        except ValueError:
            continue
        if isinstance(data, dict) and (data.get('type') == 'candidature_validee' or data.get('objet') in subjects):
            return True
    return False


def claim_mail(conn, cid, params, stamp):
    with conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT c.*, decision.id AS decision_id, decision.rowid AS decision_rowid ' +
                           PENDING + ' AND c.id=:cid', {**params, 'cid': cid}).fetchone()
        if row is None or not is_bts_program(row['bts']) or already_notified(conn, row):
            return None
        mail_id = 'commission-mail-' + row['decision_id']
        payload = dict(type='candidature_validee', origine='commission', canal='email',
                       destinataire=row['email'], objet=VALIDATION_SUBJECT)
        try:
            plan = prepare_workflow(row, 'commission', {})
            message = plan['messages'][0]
            body = archived_body(message['html'])
            archive = preview_html(message['html'])
            changes = plan['changes']
            if 'token_confirm' in changes:
                conn.execute('UPDATE candidats SET token_confirm=?,token_confirm_exp=?,updated_at=? WHERE id=?',
                             (changes['token_confirm'], changes['token_confirm_exp'], stamp, cid))
            state = 'ENVOI_A_VERIFIER'
            payload['suivi'] = 'En attente de confirmation du prestataire.'
        except ValueError as exc:
            state = 'MESSAGE_ECHEC'
            payload['suivi'] = str(exc)
        # Claim before network I/O. A restart during an ambiguous send must not duplicate it.
        conn.execute("""INSERT INTO logs(id,candidat_id,numero_dossier,type,payload,created_at)
            VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET type=excluded.type,
            payload=excluded.payload,created_at=excluded.created_at""",
            (mail_id, cid, row['numero_dossier'], state, json.dumps(payload, ensure_ascii=False), stamp))
    if state == 'ENVOI_A_VERIFIER':
        return mail_id, message, payload, body, archive
    return None


def deliver_commission_mail(connect, send_mail, now=None):
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    stamp = now.isoformat()
    params = dict(year=ADMISSION_YEAR, retry_before=(now - timedelta(hours=1)).isoformat())
    sent = 0
    with closing(connect()) as conn:
        candidates = [row['id'] for row in conn.execute('SELECT c.id ' + PENDING, params)]
        for cid in candidates:
            claim = claim_mail(conn, cid, params, stamp)
            if not claim:
                continue
            mail_id, message, payload, body, archive = claim
            try:
                receipt = send_mail(message['recipient'], message['subject'], message['html'],
                                    idempotency_key=str(uuid5(NAMESPACE_URL, mail_id)))
            except MailOutcomeUnknown:
                state = 'ENVOI_A_VERIFIER'
                payload['suivi'] = 'Réponse de Brevo incertaine. Vérifier la remise avant tout nouvel envoi.'
            else:
                if receipt:
                    state = 'MAIL_ENVOYE'
                    payload.pop('suivi')
                    payload.update(message_id=str(receipt), message=body)
                    sent += 1
                else:
                    state = 'MESSAGE_ECHEC'
                    payload['suivi'] = 'Envoi refusé. Une nouvelle tentative est prévue.'
            with conn:
                conn.execute('UPDATE logs SET type=?,payload=?,email_html=?,created_at=? WHERE id=?',
                             (state, json.dumps(payload, ensure_ascii=False),
                              archive if state == 'MAIL_ENVOYE' else None, stamp, mail_id))
            if state != 'MAIL_ENVOYE':
                logging.getLogger(__name__).warning('Commission BTS : %s pour le dossier %s', state, cid)
    return sent
