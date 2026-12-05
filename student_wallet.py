"""Issue signed Apple Wallet passes for the school's existing student cards."""
from datetime import datetime, time, timedelta, timezone
from functools import lru_cache
from hashlib import sha1, sha256
from html import escape
from io import BytesIO
import json
import os
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile
from zoneinfo import ZoneInfo

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import NameOID

from student_card_copies import WALLET_PDF_PATH, WALLET_PRESENTATION_PATH, card_faces, card_reference
from student_cards import CARD_FACTS, card_information
from student_wallet_artwork import wallet_images

PASS_TYPE = 'pass.com.integraleacademy.etudiant'
ASSETS = Path(__file__).parent / 'assets/student_cards/wallet'
ENCODING = serialization.Encoding


def wallet_schema(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS student_wallet_signing (
        id INTEGER PRIMARY KEY CHECK(id=1), encrypted_key BLOB NOT NULL, certificate BLOB
    )''')


def _key_password(secret):
    if not secret or secret in ('change-me', b'change-me'):
        raise ValueError('La clé de sécurité du serveur doit être configurée pour activer Cartes Apple.')
    if isinstance(secret, str):
        secret = secret.encode()
    return sha256(b'integrale-student-wallet-v1\0' + secret).digest()


@lru_cache(maxsize=1)
def _private_key(encrypted, password):
    try:
        return serialization.load_der_private_key(encrypted, password)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise ValueError('La clé de signature est illisible. Vérifiez la clé de sécurité du serveur.') from None


def certificate_request(conn, secret):
    password = _key_password(secret)
    row = conn.execute('SELECT encrypted_key FROM student_wallet_signing WHERE id=1').fetchone()
    if row is None:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        encrypted = key.private_bytes(ENCODING.DER, serialization.PrivateFormat.PKCS8,
                                      serialization.BestAvailableEncryption(password))
        # Concurrent setup requests must all use the same persistent key.
        conn.execute('INSERT INTO student_wallet_signing(id,encrypted_key) VALUES(1,?) ON CONFLICT(id) DO NOTHING', (encrypted,))
        row = conn.execute('SELECT encrypted_key FROM student_wallet_signing WHERE id=1').fetchone()
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Integrale Academy - Carte etudiante')])
    csr = x509.CertificateSigningRequestBuilder().subject_name(subject).sign(_private_key(row[0], password), hashes.SHA256())
    return csr.public_bytes(ENCODING.PEM)


@lru_cache(maxsize=1)
def _apple_issuer():
    return x509.load_pem_x509_certificate((ASSETS / 'apple-wwdr-g4.pem').read_bytes())


def _signer(data, encrypted, secret):
    try:
        cert = x509.load_der_x509_certificate(data)
        issuer = _apple_issuer()
        cert.verify_directly_issued_by(issuer)
    except (ValueError, TypeError, InvalidSignature, UnsupportedAlgorithm):
        raise ValueError('Choisissez le certificat Pass Type ID (.cer) délivré par Apple pour la carte étudiante.') from None
    uid = cert.subject.get_attributes_for_oid(NameOID.USER_ID)
    teams = cert.subject.get_attributes_for_oid(NameOID.ORGANIZATIONAL_UNIT_NAME)
    if len(uid) != 1 or uid[0].value != PASS_TYPE or len(teams) != 1 or not teams[0].value:
        raise ValueError(f'Le certificat doit correspondre à l’identifiant {PASS_TYPE}.')
    now = datetime.now(timezone.utc)
    if any(not c.not_valid_before_utc <= now < c.not_valid_after_utc for c in (cert, issuer)):
        raise ValueError('Le certificat Apple est expiré ou sa période de validité n’a pas commencé.')
    key = _private_key(encrypted, _key_password(secret))
    if cert.public_key() != key.public_key():
        raise ValueError('Ce certificat a été créé avec une autre demande. Utilisez la demande téléchargée sur cette page.')
    return key, cert, teams[0].value


def activate_certificate(conn, secret, data):
    row = conn.execute('SELECT encrypted_key FROM student_wallet_signing WHERE id=1').fetchone()
    if row is None:
        raise ValueError('Téléchargez d’abord la demande de certificat pour cette plateforme.')
    _signer(data, row[0], secret)
    conn.execute('UPDATE student_wallet_signing SET certificate=? WHERE id=1', (data,))


def current_signer(conn, secret):
    row = conn.execute('SELECT encrypted_key,certificate FROM student_wallet_signing WHERE id=1').fetchone()
    if row is None or row[1] is None:
        return None
    return _signer(row[1], row[0], secret)


@lru_cache(maxsize=1)
def _artwork():
    files = {}
    for suffix in ('', '@2x', '@3x'):
        files['icon' + suffix + '.png'] = (ASSETS / ('icon' + suffix + '.png')).read_bytes()
        # The heading is taken from the school's blank Ministry card template.
        heading = (ASSETS / ('logo' + suffix + '.png')).read_bytes()
        files['logo' + suffix + '.png'] = files['primaryLogo' + suffix + '.png'] = heading
    return files


def _archive(files, compression):
    output = BytesIO()
    with ZipFile(output, 'w', compression=compression) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return output.getvalue()


def _classic_layout(side, info, fields):
    def field(key, label, value):
        # Wallet requires each key to be unique on the front and back.
        return {'key': 'visible-' + key, 'label': label, 'value': value}

    if side == 'recto':
        # The name gets a full-width row even when the portrait is present.
        primary = [field('formation', 'Formation', info['course'])] if info['course'] else []
        secondary = [field('holder', 'Titulaire', info['holder'])]
        auxiliary = []
        if info['birth']:
            auxiliary.append(field('birth', 'Né(e) le', info['birth']))
        auxiliary += [field('start', 'Valable du', info['start']), field('end', 'Au', info['end'])]
    else:
        primary = [field('school', 'Établissement', info['school'])]
        # Give both address lines the same full width, like an envelope.
        secondary = [field('address', info['street'] or 'Adresse', info['city'] or info['street'])] if info['street'] or info['city'] else []
        auxiliary = [field('director', 'Direction', info['director']), field('phone', 'Téléphone', info['phone'])]
    return {**fields, 'primaryFields': primary, 'secondaryFields': secondary, 'auxiliaryFields': auxiliary}


def _signed_face(side, image, info, card, reference, signer, document_url, presentation_url, facsimile):
    key, cert, team = signer
    expiry = datetime.combine(card.end + timedelta(days=1), time.min, ZoneInfo('Europe/Paris'))
    back = [
        {'key': 'presentation', 'label': side.capitalize(), 'value': presentation_url,
         'attributedValue': f'<a href="{escape(presentation_url, quote=True)}">Présenter ma carte en grand</a>'},
        {'key': 'document', 'label': 'Document original', 'value': document_url,
         'attributedValue': f'<a href="{escape(document_url, quote=True)}">Ouvrir les deux faces en PDF</a>'},
    ]
    back.extend({'key': name, 'label': label, 'value': info[name]} for name, label in CARD_FACTS if info[name])
    fields = dict(headerFields=[{'key': 'face', 'value': side.capitalize()}], backFields=back)
    # The original serial number is the recto. A second stable serial lets Wallet retain the verso.
    serial = reference if side == 'recto' else reference + '-verso'
    payload = {
        'formatVersion': 1, 'passTypeIdentifier': PASS_TYPE, 'teamIdentifier': team, 'serialNumber': serial,
        'organizationName': 'Intégrale Academy', 'description': f'Carte d’étudiant des métiers · {side.capitalize()} · {info["holder"]}',
        'backgroundColor': 'rgb(255, 255, 255)',
        'foregroundColor': 'rgb(34, 39, 67)', 'labelColor': 'rgb(61, 68, 96)', 'sharingProhibited': True,
        'expirationDate': expiry.isoformat(), 'posterGeneric': fields,
        'featuredActions': [{'identifier': 'present-card', 'type': 'viewMembership', 'url': presentation_url}],
    }
    if facsimile:
        label, value = ('Titulaire', info['holder']) if side == 'recto' else ('Établissement', info['school'])
        payload['storeCard'] = {**fields, 'secondaryFields': [{'key': 'visible-card', 'label': label, 'value': value}]}
    else:
        payload['generic'] = _classic_layout(side, info, fields)
    files = {**_artwork(), **wallet_images(image, side, info, signed=card.signed, facsimile=facsimile), 'pass.json': json.dumps(payload, ensure_ascii=False).encode()}
    # PassKit requires SHA-1 for the file manifest. The detached CMS signature uses SHA-256.
    manifest = json.dumps({name: sha1(content).hexdigest() for name, content in files.items()}).encode()
    files['manifest.json'] = manifest
    files['signature'] = (pkcs7.PKCS7SignatureBuilder().set_data(manifest)
                          .add_signer(cert, key, hashes.SHA256()).add_certificate(_apple_issuer())
                          .sign(ENCODING.DER, [pkcs7.PKCS7Options.Binary, pkcs7.PKCS7Options.DetachedSignature]))
    return _archive(files, ZIP_DEFLATED)


def student_pass(row, card, signer, *, face='recto', facsimile=False, document_path=None,
                 presentation_path=WALLET_PRESENTATION_PATH):
    if face not in ('recto', 'verso', 'both'):
        raise ValueError('Face de la carte inconnue.')
    sides = ('recto', 'verso') if face == 'both' else (face,)
    images = card_faces(card.pdf, [0 if side == 'recto' else 1 for side in sides])
    info = card_information(row, card)
    reference = card_reference(row['id'])
    # The student's full-size PDF is always scoped to an authenticated account.
    base = (os.environ.get('BASE_URL') or 'https://inscriptionsbts.onrender.com').rstrip('/')
    document_url = base + (document_path or WALLET_PDF_PATH.replace('<reference>', reference))
    passes = {}
    for side, image in zip(sides, images):
        presentation_url = base + presentation_path.replace('<reference>', reference).replace('<face>', side)
        content = _signed_face(side, image, info, card, reference, signer, document_url, presentation_url, facsimile)
        if face != 'both':
            return content
        filename = '01-Recto.pkpass' if side == 'recto' else '02-Verso.pkpass'
        passes[filename] = content
    return _archive(passes, ZIP_STORED)
