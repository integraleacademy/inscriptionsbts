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
from pypdf import PdfReader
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


def test_demo_uses_watermarked_faces_and_production_issuer_without_a_dossier(client, authority):
    demo = SETTINGS + '/specimen.pkpasses'
    assert client.get(demo).location.endswith('next='+demo)
    token, csr = setup_csr(client)
    assert client.get(demo).status_code == 503
    assert upload(client, token, issue(csr, authority)).status_code == 303
    assert BeautifulSoup(client.get(SETTINGS).data, 'html.parser').select_one(f'a[href="{demo}"]')
    download = client.get(demo)
    assert download.mimetype == 'application/vnd.apple.pkpasses'
    assert download.cache_control.private and download.cache_control.no_store
    with ZipFile(BytesIO(download.data)) as bundle:
        assert len(bundle.namelist()) == 2
        for i, entry in enumerate(bundle.namelist()):
            with ZipFile(BytesIO(bundle.read(entry))) as archive:
                data = json.loads(archive.read('pass.json'))
                assert 'SPÉCIMEN' in data['description'] and ('Recto','Verso')[i] in data['description']
                assert data['storeCard']['backFields'][0]['value'].endswith(SETTINGS+'/specimen.pdf')
    pdf = PdfReader(BytesIO(client.get(SETTINGS+'/specimen.pdf').data))
    assert len(pdf.pages) == 2 and all('SPÉCIMEN' in page.extract_text() for page in pdf.pages)
    with application.db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM candidats').fetchone()[0] == 0


def test_wallet_bundle_has_two_individually_signed_faces_with_distinct_stable_ids(documents, authority, tmp_path, monkeypatch):
    monkeypatch.setenv('BASE_URL', 'https://school.example.test/')
    token, csr = setup_csr(documents)
    assert upload(documents, token, issue(csr, authority)).status_code == 303
    with documents.session_transaction() as state:
        state.pop('admin_ok')
    bundle_path = PASS + 'es'
    page = BeautifulSoup(documents.get(PAGE).data, 'html.parser')
    assert page.select_one(f'a[href="{bundle_path}"] img')
    paths = {side: page.select_one(f'#student-card-{side} a[href$=".pkpass"]')['href'] for side in ('recto', 'verso')}
    response = documents.get(bundle_path)
    assert response.status_code == 200 and response.mimetype == 'application/vnd.apple.pkpasses'
    assert '.pkpasses' in response.headers['Content-Disposition']
    private(response)
    reference = sha256(b'student-card:alice').hexdigest()
    (tmp_path / 'issuer.pem').write_bytes(authority[0].public_bytes(serialization.Encoding.PEM))
    hashes_before = {}
    with ZipFile(BytesIO(response.data)) as bundle:
        assert bundle.namelist() == ['01-Recto.pkpass', '02-Verso.pkpass']
        for entry, side, path in zip(bundle.namelist(), ('recto','verso'), (RECTO,VERSO)):
            separate = documents.get(paths[side])
            assert separate.mimetype == 'application/vnd.apple.pkpass'
            private(separate)
            with ZipFile(BytesIO(bundle.read(entry))) as archive, ZipFile(BytesIO(separate.data)) as single:
                manifest = json.loads(archive.read('manifest.json'))
                assert set(manifest) == set(archive.namelist()) - {'manifest.json','signature'}
                assert all(sha1(archive.read(n)).hexdigest() == digest for n, digest in manifest.items())
                assert json.loads(single.read('manifest.json')) == manifest
                payload = json.loads(archive.read('pass.json'))
                assert payload['serialNumber'] == (reference if side == 'recto' else reference+'-verso')
                assert payload['teamIdentifier'] == 'TEST123456' and payload['passTypeIdentifier'] == wallet.PASS_TYPE
                assert payload['sharingProhibited'] and side.capitalize() in payload['description']
                fields = payload['storeCard']
                assert fields['headerFields'][0]['value'] == side.capitalize()
                assert len(fields['secondaryFields']) == 1  # Full row available for the long name or the school.
                assert fields['secondaryFields'][0]['value'] == ('Alice DUPONT' if side == 'recto' else 'CFA Intégrale Academy')
                assert fields['backFields'] == payload['posterGeneric']['backFields']
                facts = {field['key']:field['value'] for field in fields['backFields']}
                assert [facts[k] for k in ('surname','given','birth','course','phone')] == ['DUPONT','Alice','29/02/2008','BTS MCO','04 22 47 07 68']
                assert facts['city'] and facts['street'] and facts['director'] and facts['start']
                expiry = datetime.fromisoformat(payload['expirationDate'])
                assert (expiry.date() - timedelta(days=1)).strftime('%d/%m/%Y') == facts['end']
                link = fields['backFields'][0]
                assert link['value'] == f'https://school.example.test{PAGE}/carte-etudiante/{reference}.pdf'
                assert BeautifulSoup(link['attributedValue'], 'html.parser').a['href'] == link['value']
                assert documents.get(urlsplit(link['value']).path).data == documents.get(CARD_PDF).data
                assert not any(word in archive.read('pass.json') for word in (b'MARTIN', b'consultation-etudiant', b'@example'))
                source = Image.open(BytesIO(documents.get(path).data)).convert('RGB')
                for suffix, scale in [('',1),('@2x',2),('@3x',3)]:
                    for role in ('icon','logo','primaryLogo'):
                        assert role+suffix+'.png' in manifest
                    for role, size, box in [('strip',(375,144),(4,2,224,140)),('artwork',(358,448),(22,62,314,198))]:
                        canvas = Image.open(BytesIO(archive.read(role+suffix+'.png')))
                        assert canvas.size == (size[0]*scale,size[1]*scale)
                        x,y,w,h = (n*scale for n in box)
                        original = ImageOps.contain(source,(w,h),Image.Resampling.LANCZOS)
                        x += (w-original.width)//2
                        y += (h-original.height)//2
                        assert ImageChops.difference(original,canvas.crop((x,y,x+original.width,y+original.height))).getbbox() is None
                    strip = Image.open(BytesIO(archive.read('strip'+suffix+'.png')))
                    assert strip.crop((237*scale,9*scale,363*scale,136*scale)).convert('L').getextrema()[0] < 70
                hashes_before[side] = manifest['strip@3x.png']
                for filename in ('manifest.json','signature'):
                    (tmp_path / filename).write_bytes(archive.read(filename))
                subprocess.run(['openssl','cms','-verify','-binary','-inform','DER','-in','signature','-content','manifest.json',
                                '-CAfile','issuer.pem','-purpose','any','-out','verified'],cwd=tmp_path,check=True,capture_output=True)
                assert (tmp_path / 'verified').read_bytes() == (tmp_path / 'manifest.json').read_bytes()
    update(nom='DURAND')
    with ZipFile(BytesIO(documents.get(PASS).data)) as archive:
        changed = json.loads(archive.read('pass.json'))
        assert changed['serialNumber'] == reference
        assert changed['storeCard']['secondaryFields'][0]['value'] == 'Alice DURAND'
        assert hashes_before['recto'] != json.loads(archive.read('manifest.json'))['strip@3x.png']
    assert documents.get(bundle_path+'?cid=bob').status_code == 400
    assert documents.get(PAGE+'/carte-etudiante/inconnue.pkpass').status_code == 404
    update(fichiers_photo='[]')
    assert documents.get(bundle_path).status_code == 409
    update(statut='annulee')
    for path in [PASS,bundle_path,*paths.values()]:
        assert documents.get(path).status_code == 403
        assert documents.get('/consultation-etudiant/bob'+path).status_code == 403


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
        assert payload['storeCard']['headerFields'][0]['value'] == 'Recto'
        assert payload['expirationDate'].startswith('2028-07-13T00:00')
        link = payload['posterGeneric']['backFields'][0]['value']
        assert link.endswith(payload['serialNumber']+'.pdf') and 'consultation-etudiant' not in link and 'alice' not in link
        assert documents.get(urlsplit(link).path).data == first
        poster = Image.open(BytesIO(archive.read('artwork.png')))
        assert max(abs(value-target) for value, target in zip(poster.getpixel((179,150)), (255,165,0))) <= 3
    verso = '/consultation-etudiant/alice'+PAGE+'/carte-etudiante/verso.pkpass'
    with ZipFile(BytesIO(documents.get(verso).data)) as archive:
        poster = Image.open(BytesIO(archive.read('artwork.png')))
        assert max(abs(value-target) for value, target in zip(poster.getpixel((179,150)), (128,0,128))) <= 3
    assert publish(revision=revision, verso=photo('green')).status_code == 303
    assert documents.post(setting, data=dict(action='remove',csrf_token=csrf,revision=revision)).status_code == 409
    with application.db() as conn:
        updated = conn.execute('SELECT revision FROM student_card_copies WHERE candidate_id=?', ('alice',)).fetchone()[0]
    assert updated != revision and documents.get(CARD_PDF).data != first
    assert documents.post(setting, data=dict(action='remove',csrf_token=csrf,revision=updated)).status_code == 303
    assert documents.get(CARD_PDF).status_code == 409  # The original was removed and the dossier has no portrait.
