"""Automatic decisions for BTS applications after their fortnightly commission."""
from contextlib import closing
from datetime import datetime, time, timedelta, timezone
import json
import os
import threading
from time import sleep
from uuid import uuid4

from admission_commission_mail import deliver_commission_mail
from admission_journey import PARIS, recorded_dates, scheduled_commission
from campaign import ADMISSION_YEAR

DECISION_TIME = time(9)


def due_commission(conn, row, now):
    meeting = scheduled_commission(row, recorded_dates(conn, row))
    if meeting and now >= datetime.combine(meeting + timedelta(days=1), DECISION_TIME, PARIS):
        return meeting
    return None


def process_commissions(connect, now=None):
    now = (now or datetime.now(PARIS)).astimezone(PARIS)
    stamp = now.astimezone(timezone.utc).isoformat()
    processed = 0
    with closing(connect()) as conn:
        rows = conn.execute("""SELECT * FROM candidats WHERE statut='preinscription'
                               AND rentree_annee>=?""", (ADMISSION_YEAR,)).fetchall()
        for candidate in rows:
            if not due_commission(conn, dict(candidate), now):
                continue
            with conn:
                # A manual decision or a new analysis can occur after discovery.
                conn.execute('BEGIN IMMEDIATE')
                current = conn.execute("SELECT * FROM candidats WHERE id=? AND statut='preinscription'",
                                       (candidate['id'],)).fetchone()
                if current is None:
                    continue
                row = dict(current)
                meeting = due_commission(conn, row, now)
                if not meeting:
                    continue
                conn.execute("""UPDATE candidats SET statut='validee',date_validee=?,updated_at=?,last_relance=NULL
                                WHERE id=?""", (stamp, stamp, row['id']))
                payload = dict(statut='validee', origine='commission', commission=meeting.isoformat())
                conn.execute("""INSERT INTO logs(id,candidat_id,numero_dossier,type,payload,created_at)
                                VALUES(?,?,?,'STATUT_CHANGE',?,?)""",
                             (uuid4().hex, row['id'], row.get('numero_dossier'), json.dumps(payload), stamp))
            processed += 1
    return processed


def register_commissions(app, connect, send_mail):
    guard = threading.Lock()
    thread = None

    def run():
        while True:
            try:
                with app.app_context():
                    processed = process_commissions(connect)
                    mailed = deliver_commission_mail(connect, send_mail)
                if processed:
                    app.logger.info('Commission BTS : %d candidature(s) validée(s).', processed)
                if mailed:
                    app.logger.info('Commission BTS : %d e-mail(s) de validation envoyé(s).', mailed)
                now = datetime.now(PARIS)
                next_run = datetime.combine(now.date(), DECISION_TIME, PARIS)
                if next_run <= now:
                    next_run += timedelta(days=1)
                delay = min(3600, next_run.timestamp() - now.timestamp())
            except Exception:
                app.logger.exception('Le traitement des commissions BTS sera repris.')
                delay = 60
            sleep(max(1, delay))

    def start():
        nonlocal thread
        if app.testing or os.getenv('ADMISSION_COMMISSION_DISABLED') == '1':
            return
        with guard:
            if thread is None or not thread.is_alive():
                thread = threading.Thread(target=run, name='commissions-bts', daemon=True)
                thread.start()
                print('Commissions BTS : suivi automatique démarré, décisions à 09:00 Europe/Paris.', flush=True)

    app.extensions['admission_commission_start'] = start
