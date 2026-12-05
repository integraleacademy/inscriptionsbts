"""Use the same two-sided card for the student PDF, previews and Wallet."""
from base64 import b64encode
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from io import BytesIO
from secrets import token_hex
from threading import Lock

from flask import abort, redirect, render_template, request, send_file, session, url_for
import pdfplumber
from PIL import Image, ImageOps, UnidentifiedImageError
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from werkzeug.utils import secure_filename

from candidate_messages import _equal


CARD_PDF_PATH = '/espace/documents/carte-etudiante.pdf'
WALLET_PDF_PATH = '/espace/documents/carte-etudiante/<reference>.pdf'
WALLET_PRESENTATION_PATH = '/espace/documents/carte-etudiante/<reference>/presenter/<face>'
_RENDER_LOCK = Lock()  # All PDFium card rendering must be serialized across Flask threads.
_MAX_FACE_BYTES = 12 * 1024 * 1024


@dataclass(frozen=True)
class StudentCard:
    pdf: bytes
    start: date
    end: date
    signed: bool


def card_reference(candidate_id):
    # Keep the identifier of already-installed passes. It never grants access.
    return sha256(('student-card:' + str(candidate_id)).encode()).hexdigest()


def signed_card_schema(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS student_card_copies (
        candidate_id TEXT PRIMARY KEY REFERENCES candidats(id) ON DELETE CASCADE,
        start TEXT NOT NULL, end TEXT NOT NULL, revision TEXT NOT NULL, pdf BLOB NOT NULL
    )''')
    # This application also opens SQLite connections without foreign_keys enabled.
    conn.execute('''CREATE TRIGGER IF NOT EXISTS delete_student_card_copy AFTER DELETE ON candidats
                    BEGIN DELETE FROM student_card_copies WHERE candidate_id=OLD.id; END''')


def signed_card(conn, cid):
    row = conn.execute('SELECT pdf,start,end FROM student_card_copies WHERE candidate_id=?', (cid,)).fetchone()
    if row:
        return StudentCard(row['pdf'], date.fromisoformat(row['start']), date.fromisoformat(row['end']), True)


def card_faces(content, pages):
    # Both the portal and Wallet rasterize this exact PDF at the same resolution.
    with _RENDER_LOCK, pdfplumber.open(BytesIO(content)) as pdf:
        return [pdf.pages[index].to_image(resolution=300, antialias=True).original.convert('RGB') for index in pages]


def present_card(card, face, pdf_url):
    # Load both sides from the same PDF revision, including previously filed scans.
    images = []
    for image in card_faces(card.pdf, (0, 1)):
        output = BytesIO()
        image.save(output, 'PNG')
        images.append('data:image/png;base64,' + b64encode(output.getvalue()).decode('ascii'))
    return render_template('student_card_presentation.html', recto=images[0], verso=images[1],
                           initial_face=face, pdf_url=pdf_url)


def _read_face(upload, side):
    if not upload:
        raise ValueError(f'Ajoutez le {side} de la carte signée.')
    content = upload.stream.read(_MAX_FACE_BYTES + 1)
    if len(content) > _MAX_FACE_BYTES:
        raise ValueError(f'Le fichier du {side} dépasse 12 Mo.')
    try:
        with Image.open(BytesIO(content), formats=('JPEG', 'PNG')) as source:
            if source.width * source.height > 32_000_000 or getattr(source, 'n_frames', 1) != 1:
                raise ValueError(f'Choisissez une image fixe du {side} de 32 mégapixels maximum.')
            image = ImageOps.exif_transpose(source)
            if image.width < image.height or image.width < 500:
                raise ValueError(f'Cadrez le {side} en paysage, avec une largeur d’au moins 500 pixels.')
            image.thumbnail((1800, 1300), Image.Resampling.LANCZOS)
            rgba = image.convert('RGBA')
            face = Image.new('RGB', rgba.size, 'white')
            face.paste(rgba, mask=rgba.getchannel('A'))
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError(f'Le {side} doit être une image JPG ou PNG lisible.') from None
    result = BytesIO()
    face.save(result, 'JPEG', quality=94, subsampling=0)
    return result.getvalue()


def _uploaded_card():
    if request.form.get('confirmed') != '1':
        raise ValueError('Vérifiez l’identité, les dates et les deux signatures avant de publier la copie.')
    try:
        start = date.fromisoformat(request.form.get('debut', ''))
        end = date.fromisoformat(request.form.get('fin', ''))
        if start >= end or end == date.max:
            raise ValueError
    except ValueError:
        raise ValueError('Recopiez les dates de début et de fin inscrites sur la carte.') from None
    front, back = (_read_face(request.files.get(side), side) for side in ('recto', 'verso'))
    if front == back:
        raise ValueError('Le recto et le verso sont identiques. Sélectionnez les deux faces de la carte.')
    width, height = 86 * mm, 54 * mm
    output = BytesIO()
    drawing = canvas.Canvas(output, pagesize=(width, height), invariant=1)
    drawing.setTitle('Carte d’étudiant des métiers')
    for face in (front, back):
        drawing.drawImage(ImageReader(BytesIO(face)), 0, 0, width, height, preserveAspectRatio=True, anchor='c')
        drawing.showPage()
    drawing.save()
    return StudentCard(output.getvalue(), start, end, True)


def register_signed_cards(app, db_connect, require_admin):
    @app.after_request
    def private_signed_copy(response):
        if request.endpoint == 'admin_signed_student_card':
            response.headers.update({'Cache-Control': 'private, no-store', 'Referrer-Policy': 'no-referrer',
                                     'X-Content-Type-Options': 'nosniff'})
            response.vary.add('Cookie')
        return response

    @app.route('/admin/candidat/<cid>/carte-etudiante-signee', methods=['GET', 'POST'])
    def admin_signed_student_card(cid):
        if not require_admin():
            abort(403)
        if request.method == 'POST' and not _equal(request.form.get('csrf_token'), session.get('_candidate_message_csrf')):
            abort(403)
        with closing(db_connect()) as conn:
            row = conn.execute('SELECT id,nom,prenom,rentree_annee FROM candidats WHERE id=?', (cid,)).fetchone()
            if row is None:
                abort(404)
            if request.method == 'GET':
                card = signed_card(conn, cid)
                if not card:
                    abort(404)
                name = secure_filename(f"{row['nom']}_{row['prenom']}") or 'etudiant'
                return send_file(BytesIO(card.pdf), mimetype='application/pdf', download_name=f'Carte_signee_{name}.pdf')
            action = request.form.get('action')
            revision = request.form.get('revision', '')
            if action == 'remove' and revision:
                change = conn.execute('DELETE FROM student_card_copies WHERE candidate_id=? AND revision=?', (cid, revision))
            elif action == 'publish':
                try:
                    card = _uploaded_card()
                except ValueError as exc:
                    return render_template('student_card_error.html', row=row, error=str(exc), title='Carte signée'), 400
                values = (card.start.isoformat(), card.end.isoformat(), token_hex(16), card.pdf)
                if revision:
                    change = conn.execute('UPDATE student_card_copies SET start=?,end=?,revision=?,pdf=? '
                                          'WHERE candidate_id=? AND revision=?', (*values, cid, revision))
                else:
                    change = conn.execute('INSERT INTO student_card_copies(start,end,revision,pdf,candidate_id) '
                                          'SELECT ?,?,?,?,id FROM candidats WHERE id=? ON CONFLICT(candidate_id) DO NOTHING',
                                          (*values, cid))
            else:
                abort(400)
            if change.rowcount != 1:
                return render_template('student_card_error.html', row=row, title='Carte signée',
                                       error='La carte a changé depuis l’ouverture de cette fiche. Rechargez la fiche.'), 409
            conn.commit()
        return redirect(url_for('admin_candidate_sheet', cid=cid, _anchor='documents'), code=303)
