"""Exercise the complete issuer setup and the authenticated iPhone download."""
from datetime import datetime, timedelta, timezone
from hashlib import sha1, sha256
from io import BytesIO
import json
import subprocess
from urllib.parse import urlsplit
from zipfile import ZipFile

from bs4 import BeautifulSoup
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from PIL import Image, ImageChops, ImageOps
import pytest

import student_wallet as wallet
from test_admissions_2027 import application, auth, client
from test_student_documents import CARD_PDF, PAGE, RECTO, VERSO, documents, private, update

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


def test_wallet_contains_complete_card_faces_valid_cms_and_original_serial(documents, authority, tmp_path, monkeypatch):
    monkeypatch.setenv('BASE_URL', 'https://school.example.test/')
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
        assert payload['storeCard']['secondaryFields'][0]['value'] == 'Alice DUPONT'
        assert payload['serialNumber'] == sha256(b'student-card:alice').hexdigest()
        expiry = datetime.fromisoformat(payload['expirationDate'])
        assert (expiry.date() - timedelta(days=1)).strftime('%d/%m/%Y') == payload['storeCard']['secondaryFields'][1]['value']
        for style in ('storeCard', 'posterGeneric'):
            fields = payload[style]
            assert fields['headerFields'][0]['value'] == 'À signer'
            assert not fields.get('primaryFields')
            link = fields['backFields'][0]
            assert link['value'] == f"https://school.example.test{PAGE}/carte-etudiante/{payload['serialNumber']}.pdf"
            assert documents.get(urlsplit(link['value']).path).data == documents.get(CARD_PDF).data
            assert BeautifulSoup(link['attributedValue'], 'html.parser').a['href'] == link['value']
        assert not any(word in archive.read('pass.json') for word in (b'MARTIN', b'consultation-etudiant', b'@example'))
        front, back = (Image.open(BytesIO(documents.get(path).data)).convert('RGB') for path in (RECTO, VERSO))
        for suffix, scale in [('', 1), ('@2x', 2), ('@3x', 3)]:
            for role in ('icon', 'logo', 'primaryLogo'):
                assert role+suffix+'.png' in manifest
            strip = Image.open(BytesIO(archive.read('strip'+suffix+'.png')))
            poster = Image.open(BytesIO(archive.read('artwork'+suffix+'.png')))
            assert strip.size == (375*scale,144*scale) and poster.size == (358*scale,448*scale)
            for canvas, face, box, top in [(strip, front, (375,144), 0), (poster, front, (280,176), 64),
                                           (poster, back, (280,176), 250)]:
                # Pixel equality with the portal's whole face, including every edge of the artwork.
                copy = ImageOps.contain(face, (box[0]*scale,box[1]*scale), Image.Resampling.LANCZOS)
                x = (canvas.width-copy.width)//2
                y = top*scale+(box[1]*scale-copy.height)//2
                actual = canvas.crop((x,y,x+copy.width,y+copy.height))
                assert ImageChops.difference(copy, actual).getbbox() is None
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
        assert changed['storeCard']['secondaryFields'][0]['value'] == 'Alice DURAND'
        assert manifest['strip@3x.png'] != json.loads(archive.read('manifest.json'))['strip@3x.png']
    assert documents.get(PASS+'?cid=bob').status_code == 400
    update(fichiers_photo='[]')
    assert documents.get(PASS).status_code == 409
    update(statut='annulee')
    assert documents.get(PASS).status_code == 403
    assert documents.get('/consultation-etudiant/bob'+PASS).status_code == 403


def test_published_signed_faces_are_the_same_in_pdf_wallet_and_student_preview(documents, authority):
    setting = '/admin/candidat/alice/carte-etudiante-signee'
    assert documents.get(setting).status_code == 403
    assert documents.post(setting, data={'action': 'remove'}).status_code == 403
    csrf, csr = setup_csr(documents)
    assert upload(documents, csrf, issue(csr, authority)).status_code == 303
    assert documents.get(setting).status_code == 404

    def photo(color):
        image = BytesIO()
        Image.new('RGB', (860, 540), color).save(image, 'PNG')
        image.seek(0)
        return image, 'face.png'

    def publish(**changes):
        data = dict(csrf_token=csrf, confirmed='1', action='publish', debut='2026-09-10', fin='2028-07-12',
                    recto=photo('orange'), verso=photo('purple'))
        return documents.post(setting, data={**data, **changes})

    assert publish(csrf_token='wrong').status_code == 403
    assert publish(confirmed='').status_code == 400
    assert publish(fin='2020-07-12').status_code == 400
    assert publish(verso=photo('orange')).status_code == 400
    assert publish(verso=(BytesIO(b'unreadable'), 'back.png')).status_code == 400
    assert publish().status_code == 303
    private(documents.get(setting))
    assert publish().status_code == 409
    html = BeautifulSoup(documents.get('/admin/candidat/alice').data, 'html.parser')
    revision = html.select_one('.signed-card-copy [name=revision]')['value']
    first = documents.get(setting).data
    assert first == documents.get(CARD_PDF).data
    assert documents.get('/consultation-etudiant/bob'+CARD_PDF).data != first
    assert 'Copie signée' in documents.get(PAGE).text
    update(fichiers_photo='[]')  # The scanned original already contains the photo.
    with ZipFile(BytesIO(documents.get('/consultation-etudiant/alice'+PASS).data)) as archive:
        payload = json.loads(archive.read('pass.json'))
        assert payload['storeCard']['headerFields'][0]['value'] == 'Copie signée'
        assert payload['expirationDate'].startswith('2028-07-13T00:00')
        link = payload['posterGeneric']['backFields'][0]['value']
        assert link.endswith(payload['serialNumber']+'.pdf') and 'consultation-etudiant' not in link and 'alice' not in link
        assert documents.get(urlsplit(link).path).data == first
        poster = Image.open(BytesIO(archive.read('artwork.png')))
        for y, expected in [(130,(255,165,0)), (320,(128,0,128))]:
            assert max(abs(value-target) for value, target in zip(poster.getpixel((179,y)), expected)) <= 3
    assert publish(revision=revision, verso=photo('green')).status_code == 303
    assert documents.post(setting, data=dict(action='remove',csrf_token=csrf,revision=revision)).status_code == 409
    with application.db() as conn:
        updated = conn.execute('SELECT revision FROM student_card_copies WHERE candidate_id=?', ('alice',)).fetchone()[0]
    assert updated != revision and documents.get(CARD_PDF).data != first
    assert documents.post(setting, data=dict(action='remove',csrf_token=csrf,revision=updated)).status_code == 303
    assert documents.get(CARD_PDF).status_code == 409  # The original was removed and the dossier has no portrait.
