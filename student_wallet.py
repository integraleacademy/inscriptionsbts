"""Issue signed Apple Wallet passes for the school's existing student cards."""
from datetime import datetime, time, timedelta, timezone
from functools import lru_cache
from hashlib import sha1, sha256
from html import escape
from io import BytesIO
import json
import os
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
from zoneinfo import ZoneInfo

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import NameOID
from PIL import Image, ImageOps

from person_names import person_name
from student_card_copies import WALLET_PDF_PATH, card_faces, card_reference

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
    for path in ASSETS.glob('icon*.png'):
        icon = path.read_bytes()
        for role in ('icon', 'logo', 'primaryLogo'):
            files[path.name.replace('icon', role, 1)] = icon
    return files


def _card_artwork(card):
    front, back = card_faces(card.pdf, (0, 1))
    images = {}
    for scale, suffix in ((1, ''), (2, '@2x'), (3, '@3x')):
        # Older iPhones use the strip. The newer poster has room for both faces.
        # Contain each full face within the visible area, clear of native headers.
        for name, width, height, slots in (
            ('strip', 375, 144, [(front, 0, 375, 144)]),
            ('artwork', 358, 448, [(front, 64, 280, 176), (back, 250, 280, 176)]),
        ):
            sheet = Image.new('RGB', (width * scale, height * scale), '#f3f4f8')
            for face, top, max_width, max_height in slots:
                scaled = ImageOps.contain(face, (max_width * scale, max_height * scale), Image.Resampling.LANCZOS)
                sheet.paste(scaled, ((sheet.width - scaled.width) // 2, top * scale + (max_height * scale - scaled.height) // 2))
            output = BytesIO()
            sheet.save(output, 'PNG')
            images[f'{name}{suffix}.png'] = output.getvalue()
    return images


def student_pass(row, card, signer):
    identity = person_name(row['nom'], row['prenom'])
    key, cert, team = signer
    expiry = datetime.combine(card.end + timedelta(days=1), time.min, ZoneInfo('Europe/Paris'))
    status = 'Copie signée' if card.signed else 'À signer'
    # Use the configured public origin even when the pass was generated in the admin preview.
    # The reference selects a card within the authenticated student's own dossiers.
    base = os.environ.get('BASE_URL') or 'https://inscriptionsbts.onrender.com'
    reference = card_reference(row['id'])
    document_url = base.rstrip('/') + WALLET_PDF_PATH.replace('<reference>', reference)
    title = 'Carte d’étudiant des métiers'
    holder = {'key': 'holder', 'label': 'Titulaire', 'value': identity}
    period = f'Du {card.start:%d/%m/%Y} au {card.end:%d/%m/%Y}'
    fields = dict(headerFields=[{'key': 'status', 'label': 'CARTE', 'value': status}], backFields=[
        {'key': 'document', 'label': 'Carte en pleine taille · Recto et verso', 'value': document_url,
         'attributedValue': f'<a href="{escape(document_url, quote=True)}">Ouvrir les deux faces de ma carte</a>'},
        {'key': 'document-status', 'label': title,
         'value': 'Copie de la carte signée déposée par le CFA.' if card.signed else
                  'Exemplaire à signer par l’apprenti au recto et par la direction du CFA au verso.'},
        holder, {'key': 'dates', 'label': 'Période inscrite', 'value': period},
        {'key': 'school', 'label': 'Établissement', 'value': 'CFA Intégrale Academy'},
        {'key': 'contact', 'label': 'Téléphone', 'value': '04 22 47 07 68'},
    ])
    payload = {
        'formatVersion': 1, 'passTypeIdentifier': PASS_TYPE, 'teamIdentifier': team,
        'serialNumber': reference,
        'organizationName': 'Intégrale Academy', 'description': f'{title} · {identity} · {status}',
        'logoText': 'Intégrale Academy', 'backgroundColor': 'rgb(243, 244, 248)',
        'foregroundColor': 'rgb(34, 39, 67)', 'labelColor': 'rgb(61, 68, 96)', 'sharingProhibited': True,
        'expirationDate': expiry.isoformat(), 'posterGeneric': fields,
        'storeCard': {**fields, 'secondaryFields': [
            {**holder, 'key': 'name'}, {'key': 'end', 'label': 'Échéance', 'value': f'{card.end:%d/%m/%Y}'},
        ]},
    }
    files = {**_artwork(), **_card_artwork(card), 'pass.json': json.dumps(payload, ensure_ascii=False).encode()}
    # PassKit requires SHA-1 for the file manifest. The detached CMS signature uses SHA-256.
    manifest = json.dumps({name: sha1(content).hexdigest() for name, content in files.items()}).encode()
    files['manifest.json'] = manifest
    files['signature'] = (pkcs7.PKCS7SignatureBuilder().set_data(manifest)
                          .add_signer(cert, key, hashes.SHA256()).add_certificate(_apple_issuer())
                          .sign(ENCODING.DER, [pkcs7.PKCS7Options.Binary, pkcs7.PKCS7Options.DetachedSignature]))
    output = BytesIO()
    with ZipFile(output, 'w', compression=ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return output.getvalue()
