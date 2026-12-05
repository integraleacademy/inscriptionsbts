"""Exercise the complete issuer setup and the authenticated iPhone download."""
from datetime import datetime, timedelta, timezone
from hashlib import sha1
from io import BytesIO
import json
import subprocess
from zipfile import ZipFile

from bs4 import BeautifulSoup
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from PIL import Image
import pytest

import student_wallet as wallet
from test_admissions_2027 import application, auth, client
from test_student_documents import PAGE, documents, private, update

SETTINGS = '/admin/parametres/apple-wallet'
PASS = PAGE + '/carte-etudiante.pkpass'


@pytest.fixture(autouse=True)
def school_key(monkeypatch):
    monkeypatch.setattr(application.app, 'secret_key', 'integration-tests-only-student-wallet')


@pytest.fixture
def authority(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Test issuing authority')])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - timedelta(days=2)).not_valid_after(now + timedelta(days=5))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True).sign(key, hashes.SHA256()))
    monkeypatch.setattr(wallet, '_apple_issuer', lambda: cert)
    return cert, key


def issue(csr, authority, *, uid=wallet.PASS_TYPE, expired=False):
    issuer, key = authority
    subject = x509.Name([x509.NameAttribute(NameOID.USER_ID, uid),
                         x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, 'TEST123456')])
    now = datetime.now(timezone.utc)
    return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer.subject).public_key(csr.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=2))
            .not_valid_after(now + timedelta(days=-1 if expired else 3)).sign(key, hashes.SHA256())
            .public_bytes(serialization.Encoding.DER))


def setup_csr(client):
    auth(client)
    page = client.get(SETTINGS)
    assert 'js/main_admin.js' not in page.text
    token = BeautifulSoup(page.data, 'html.parser').select_one('[name=csrf_token]')['value']
    result = client.post(SETTINGS, data={'action': 'csr', 'csrf_token': token})
    assert result.status_code == 200 and result.mimetype == 'application/pkcs10'
    assert 'no-store' in result.headers['Cache-Control'] and 'PRIVATE' not in result.text
    csr = x509.load_pem_x509_csr(result.data)
    assert csr.is_signature_valid
    return token, csr


def upload(client, token, cert):
    return client.post(SETTINGS, data={'csrf_token': token, 'action': 'install',
                                       'certificate': (BytesIO(cert), 'student.cer')})


def test_configuration_needs_an_admin_and_the_generated_request(client, authority):
    assert client.get(SETTINGS).location.endswith('next=/admin/parametres/apple-wallet')
    assert client.post(SETTINGS, data={'action': 'csr'}).status_code == 403
    token, csr = setup_csr(client)
    assert client.post(SETTINGS, data={'action': 'csr'}).status_code == 403
    assert setup_csr(client)[1].public_key() == csr.public_key()
    cert = issue(csr, authority)
    assert upload(client, token, cert).status_code == 303
    assert 'Cartes Apple est activé' in client.get(SETTINGS).text
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    wrong_csr = x509.CertificateSigningRequestBuilder().subject_name(csr.subject).sign(other_key, hashes.SHA256())
    for invalid in [b'bad', cert * 64, issue(csr, authority, uid='pass.example.other'),
                    issue(csr, authority, expired=True), issue(wrong_csr, authority)]:
        assert upload(client, token, invalid).status_code == 400
    # A bad renewal must not displace the active certificate.
    with application.db() as conn:
        encrypted, active = conn.execute('SELECT encrypted_key,certificate FROM student_wallet_signing').fetchone()
        assert active == cert
        with pytest.raises(TypeError):
            serialization.load_der_private_key(encrypted, None)


def test_inactive_wallet_keeps_image_available(documents):
    page = documents.get(PAGE)
    assert PASS not in page.text and 'data-student-card-image' in page.text
    reply = documents.get(PASS)
    assert reply.status_code == 503 and 'momentanément indisponible' in reply.text
    private(reply)


def test_wallet_download_has_verified_manifest_cms_photo_and_persistent_serial(documents, authority, tmp_path):
    token, csr = setup_csr(documents)
    assert upload(documents, token, issue(csr, authority)).status_code == 303
    with documents.session_transaction() as state:
        state.pop('admin_ok')
    assert BeautifulSoup(documents.get(PAGE).data, 'html.parser').select_one(f'a[href="{PASS}"] img')
    response = documents.get(PASS)
    assert response.status_code == 200 and response.mimetype == 'application/vnd.apple.pkpass'
    private(response)
    assert '.pkpass' in response.headers['Content-Disposition']
    with ZipFile(BytesIO(response.data)) as archive:
        manifest = json.loads(archive.read('manifest.json'))
        assert set(manifest) == set(archive.namelist()) - {'manifest.json', 'signature'}
        assert all(sha1(archive.read(name)).hexdigest() == digest for name, digest in manifest.items())
        payload = json.loads(archive.read('pass.json'))
        assert payload['teamIdentifier'] == 'TEST123456' and payload['passTypeIdentifier'] == wallet.PASS_TYPE
        assert payload['generic']['primaryFields'][0]['value'] == 'Alice DUPONT' and len(payload['serialNumber']) == 64
        expiry = datetime.fromisoformat(payload['expirationDate'])
        front = payload['generic']['auxiliaryFields']
        assert (expiry.date() - timedelta(days=1)).strftime('%d/%m/%Y') == front[1]['value']
        assert not any(word in archive.read('pass.json') for word in (b'MARTIN', b'/espace/', b'@example'))
        for suffix, size in [('', 90), ('@2x', 180), ('@3x', 270)]:
            assert 'icon'+suffix+'.png' in manifest and 'logo'+suffix+'.png' in manifest
            thumb = Image.open(BytesIO(archive.read('thumbnail'+suffix+'.png')))
            assert thumb.size == (size, size) and thumb.getpixel((size//2, size//2))[:3] == (0, 0, 255)
        for name in ('manifest.json', 'signature'):
            (tmp_path / name).write_bytes(archive.read(name))
    (tmp_path / 'issuer.pem').write_bytes(authority[0].public_bytes(serialization.Encoding.PEM))
    subprocess.run(['openssl', 'cms', '-verify', '-binary', '-inform', 'DER', '-in', 'signature',
                    '-content', 'manifest.json', '-CAfile', 'issuer.pem', '-purpose', 'any', '-out', 'verified'],
                   cwd=tmp_path, check=True, capture_output=True)
    assert (tmp_path / 'verified').read_bytes() == (tmp_path / 'manifest.json').read_bytes()
    update(nom='DURAND')
    with ZipFile(BytesIO(documents.get(PASS).data)) as archive:
        changed = json.loads(archive.read('pass.json'))
        assert changed['serialNumber'] == payload['serialNumber']
        assert changed['generic']['primaryFields'][0]['value'] == 'Alice DURAND'
    assert documents.get(PASS+'?cid=bob').status_code == 400
    update(fichiers_photo='[]')
    assert documents.get(PASS).status_code == 409
    update(statut='annulee')
    assert documents.get(PASS).status_code == 403
    assert documents.get('/consultation-etudiant/bob'+PASS).status_code == 403
