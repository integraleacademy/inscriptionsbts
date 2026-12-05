"""Issue signed Apple Wallet passes for the school's existing student cards."""
from datetime import datetime, time, timedelta, timezone
from functools import lru_cache
from hashlib import sha1, sha256
from io import BytesIO
import json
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
from student_cards import student_card_details
from training_programs import program_name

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
    return {path.name: path.read_bytes() for path in ASSETS.glob('*.png')}


def student_pass(row, photo, signer):
    birth, start, end = student_card_details(row, photo)
    identity = person_name(row['nom'], row['prenom'])
    key, cert, team = signer
    expiry = datetime.combine(end + timedelta(days=1), time.min, ZoneInfo('Europe/Paris'))
    fields = {
        'headerFields': [{'key': 'type', 'label': 'CARTE', 'value': 'Étudiante'}],
        'primaryFields': [{'key': 'name', 'label': 'TITULAIRE', 'value': identity}],
        'secondaryFields': [{'key': 'course', 'label': 'FORMATION', 'value': program_name(row.get('bts'))}],
        'auxiliaryFields': [{'key': 'start', 'label': 'VALABLE DU', 'value': start.strftime('%d/%m/%Y')},
                            {'key': 'end', 'label': 'AU', 'value': end.strftime('%d/%m/%Y')}],
        'backFields': [{'key': 'holder', 'label': 'Titulaire', 'value': identity},
                       {'key': 'birth', 'label': 'Date de naissance', 'value': birth.strftime('%d/%m/%Y')},
                       {'key': 'school', 'label': 'Établissement', 'value': 'CFA Intégrale Academy'},
                       {'key': 'contact', 'label': 'Téléphone', 'value': '04 22 47 07 68'}],
    }
    payload = {
        'formatVersion': 1, 'passTypeIdentifier': PASS_TYPE, 'teamIdentifier': team,
        'serialNumber': sha256(('student-card:' + str(row['id'])).encode()).hexdigest(),
        'organizationName': 'Intégrale Academy', 'description': 'Carte étudiante · Intégrale Academy',
        'backgroundColor': 'rgb(35, 35, 35)', 'foregroundColor': 'rgb(255, 255, 255)',
        'labelColor': 'rgb(247, 200, 101)', 'sharingProhibited': True,
        'expirationDate': expiry.isoformat(), 'generic': fields,
    }
    files = {**_artwork(), 'pass.json': json.dumps(payload, ensure_ascii=False).encode()}
    for scale, suffix in ((1, ''), (2, '@2x'), (3, '@3x')):
        size = 90 * scale
        image = ImageOps.contain(photo.convert('RGB'), (size, size), Image.Resampling.LANCZOS)
        thumbnail = Image.new('RGBA', (size, size))
        thumbnail.paste(image, ((size - image.width) // 2, (size - image.height) // 2))
        output = BytesIO()
        thumbnail.save(output, format='PNG')
        files[f'thumbnail{suffix}.png'] = output.getvalue()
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
