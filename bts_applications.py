"""Public BTS applications and reversible grouping of identical historical submissions."""
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

from candidate_access import _normalized_name
from candidate_creation import insert_candidate
from training_programs import BTS_LABELS
from utils import new_token


def already_received(conn, form, year):
    # Siblings can share both the date of birth and a parent's contact details.
    rows = conn.execute("""SELECT nom,prenom,email,tel FROM candidats
        WHERE rentree_annee=? AND bts=? AND date_naissance=? AND bts_duplicate_of IS NULL""",
        (year, form['bts'], form['date_naissance']))
    for person in rows:
        if all(_normalized_name(person[k]) == _normalized_name(form[k]) for k in ('nom', 'prenom')):
            if ((person['email'] or '').strip().casefold() == form['email'].strip().casefold()
                    or (person['tel'] or '').strip() == form['tel']):
                return True
    return False


def record_application(conn, form, year, answers, upload):
    """Serialize the identity check, number allocation, documents and receipt event."""
    written = []
    try:
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            if already_received(conn, form, year):
                return None
            now = datetime.now()
            fields = {k: form[k] for k in ('nom', 'prenom', 'tel', 'email', 'bts')}
            fields.update(answers, rentree_annee=year, statut='preinscription',
                          review_started_at=now.isoformat(), token_confirm=new_token(),
                          token_confirm_exp=(now + timedelta(days=30)).isoformat())
            row = insert_candidate(conn, fields, date.fromisoformat(fields['date_naissance']), received_at=now)
            docs = upload(row['id'], written=written)
            columns = ','.join(key + '=?' for key in docs)
            conn.execute(f'UPDATE candidats SET {columns} WHERE id=?', [*docs.values(), row['id']])
            conn.execute("""INSERT INTO logs(id,candidat_id,numero_dossier,type,payload,created_at)
                VALUES(?,?,?,'PREINSCRIPTION_RECU',?,?)""",
                (uuid4().hex, row['id'], row['numero_dossier'], json.dumps({'email': row['email']}), row['created_at']))
            return row
    except Exception:
        for path in written:
            Path(path).unlink(missing_ok=True)
        if written:
            try:
                Path(written[0]).parent.rmdir()
            except OSError:
                pass  # Only remove empty directories created for this attempt.
        raise


def _documents(row, upload_dir):
    """Compare contents, never file names. Unreadable or unlisted paths fail closed."""
    root = Path(upload_dir).resolve()
    directory = (root / row['id']).resolve()
    if directory.parent != root or directory != root / row['id']:
        raise ValueError('Invalid upload directory')
    result = {}
    for key in row:
        if not key.startswith('fichiers_'):
            continue
        paths = json.loads(row[key] or '[]')
        if not isinstance(paths, list):
            raise ValueError('Invalid document list')
        result[key] = []
        for name in paths:
            path = Path(name)
            if path.resolve().parent != directory or path.is_symlink() or not path.is_file():
                raise ValueError('Invalid document')
            digest = sha256()
            with path.open('rb') as source:
                for block in iter(lambda: source.read(128 * 1024), b''):
                    digest.update(block)
            result[key].append(digest.digest())
    if not all(result.get('fichiers_' + key) for key in ('ci', 'photo', 'cv', 'lm', 'carte_vitale')):
        raise ValueError('Incomplete application')
    return result


def _identical_deposits(conn, original, other, upload_dir):
    # Grouping is restricted to public deposits with no subsequent human processing.
    generated = {'id', 'numero_dossier', 'created_at', 'updated_at', 'review_started_at',
                 'slug_public', 'token_confirm', 'token_confirm_exp'}
    if any(original[key] != other[key] for key in original
           if key not in generated and not key.startswith('fichiers_')):
        return False
    for row in (original, other):
        if row['updated_at'] != row['created_at'] or row['commentaires'] or row['nouveau_doc']:
            return False
        events = {r[0] for r in conn.execute(
            'SELECT type FROM logs WHERE candidat_id=? OR cid=?', (row['id'], row['id']))}
        if 'PREINSCRIPTION_RECU' not in events or events - {
            'PREINSCRIPTION_RECU', 'MAIL_ENVOYE', 'SMS_ENVOYE', 'MESSAGE_ECHEC',
            'DOUBLON_REGROUPE', 'DOUBLON_RETABLI'}:
            return False
        if conn.execute("SELECT 1 FROM student_promotions WHERE candidate_id=?", (row['id'],)).fetchone():
            return False
    try:
        return _documents(original, upload_dir) == _documents(other, upload_dir)
    except (OSError, RuntimeError, TypeError, ValueError):
        return False


def duplicate_options(conn, row, upload_dir):
    """Suggest a pair only on the first dossier. Recheck under lock before grouping."""
    linked = [dict(r) for r in conn.execute(
        'SELECT id,numero_dossier FROM candidats WHERE bts_duplicate_of=?', (row['id'],))]
    if (row['bts'] not in BTS_LABELS or row['statut'] != 'preinscription'
            or row['bts_duplicate_of'] or not all(row.get(k) for k in ('date_naissance','nom','prenom','email','tel'))):
        return linked, []
    possible = conn.execute("""SELECT * FROM candidats WHERE rentree_annee=? AND bts=? AND date_naissance=?
        AND email=? AND statut='preinscription' AND bts_duplicate_of IS NULL
        AND created_at>? AND julianday(created_at)<=julianday(?, '+5 minutes')
        AND NOT EXISTS (SELECT 1 FROM candidats child WHERE child.bts_duplicate_of=candidats.id)""",
        (row['rentree_annee'], row['bts'], row['date_naissance'], row['email'], row['created_at'], row['created_at']))
    matches = [dict(id=r['id'], numero_dossier=r['numero_dossier']) for r in possible
               if _identical_deposits(conn, row, dict(r), upload_dir)]
    return linked, matches


def group_duplicate(conn, original, other_id, action, upload_dir):
    linked, possible = duplicate_options(conn, original, upload_dir)
    options = {'group': possible, 'restore': linked}.get(action, ())
    other = next((r for r in options if r['id'] == other_id), None)
    if not other:
        return False
    parent = original['id'] if action == 'group' else None
    conn.execute("UPDATE candidats SET bts_duplicate_of=? WHERE id=?", (parent, other_id))
    event = 'DOUBLON_REGROUPE' if parent else 'DOUBLON_RETABLI'
    details = json.dumps({'dossier_principal': original['numero_dossier'], 'second_depot': other['numero_dossier']})
    for row in (original, other):
        conn.execute("""INSERT INTO logs(id,candidat_id,numero_dossier,type,payload,created_at)
            VALUES(?,?,?,?,?,?)""", (uuid4().hex, row['id'], row['numero_dossier'], event, details, datetime.now().isoformat()))
    return True
