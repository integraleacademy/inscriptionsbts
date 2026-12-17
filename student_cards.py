"""Print student cards on the original, unmodified two-sided PDF artwork."""
from person_names import person_name, first_name, last_name
from contextlib import closing
from datetime import date, datetime
from io import BytesIO
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from flask import abort, make_response, render_template, request, send_file
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, DictionaryObject
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from werkzeug.exceptions import NotFound
from werkzeug.utils import secure_filename

from campaign import candidate_year
from candidate_photos import load_candidate_portrait
from training_programs import program_name

ROOT = Path(__file__).resolve().parent
TEMPLATE = ROOT / 'assets/student_cards/carte_etudiante_original.pdf'
ACADEMY_LOGO = ROOT / 'assets/student_cards/integrale_academy_official.png'
FONT = 'StudentCard-LiberationSans'
HANDWRITING = 'StudentCard-Kalam'
SCHOOL = 'CFA Intégrale Academy'
DIRECTOR = 'Clément VAILLANT'
PHONE = '04 22 47 07 68'
WEBSITE = 'integraleacademy.com'
# Coordinates from the supplied digital-entry model, in PDF points from top left.
FIELDS = {
    'nom': (44.15, 54.71, 160.20, 66.05),
    'prenom': (44.15, 67.92, 160.55, 79.26),
    'birth': (44.15, 80.96, 160.38, 92.30),
    'validity': (44.15, 96.60, 160.44, 107.94),
    'prefill_label': (15.0, 122.0, 52.0, 135.0),
    'holder_name': (55.0, 119.0, 157.0, 139.0),
    'director': (161.99, 50.28, 237.80, 61.62),
    'website': (161.48, 73.55, 237.29, 84.89),
    'school': (63.07, 84.88, 222.55, 96.22),
    'street': (63.07, 97.09, 222.87, 107.59),
    'city': (63.07, 107.59, 222.87, 118.95),
    'phone': (63.07, 119.41, 222.21, 130.75),
}
PHOTO_BOX = (166.0, 48.2, 231.5, 139.3)
LOGO_BOX = (178.0, 89.0, 221.0, 132.0)
ADDRESSES = {
    'presentiel': ('54 chemin du Carreou', '83480 PUGET-SUR-ARGENS'),
    'distanciel': ('141 rue de Rivoli', '75001 PARIS'),
}


CARD_FACTS = (
    ('surname', 'Nom'), ('given', 'Prénom'), ('birth', 'Date de naissance'),
    ('course', 'Formation'), ('start', 'Valable du'), ('end', 'Valable jusqu’au'),
    ('school', 'Établissement'), ('street', 'Adresse'), ('city', 'Code postal et ville'),
    ('director', 'Direction'), ('phone', 'Téléphone du CFA'), ('website', 'Site du CFA'),
)


def card_information(row, card):
    try:
        birth = date.fromisoformat((row.get('date_naissance') or '')[:10]).strftime('%d/%m/%Y')
    except ValueError:
        birth = ''  # A deposited scan can exist without a birth date in the dossier.
    street, city = ADDRESSES.get(row.get('mode'), ('', ''))
    return dict(holder=person_name(row['nom'], row['prenom']), surname=last_name(row['nom']),
                given=first_name(row['prenom']), birth=birth, course=program_name(row.get('bts')),
                start=f'{card.start:%d/%m/%Y}', end=f'{card.end:%d/%m/%Y}', school=SCHOOL,
                street=street, city=city, director=DIRECTOR, phone=PHONE, website=WEBSITE)


def student_card_dates(row, today=None):
    """Current school year within this student's two-year cohort, editable in UI."""
    today = today or datetime.now(ZoneInfo('Europe/Paris')).date()
    from training_programs import SECURITY, is_professional_title
    if row.get('bts') == SECURITY or is_professional_title(row.get('bts')):
        from flask import current_app
        from promotions import get_candidate_promotion
        with closing(current_app.extensions['formation_connect']()) as conn:
            promotion = get_candidate_promotion(conn,row['id']) or {}
        return {'start': promotion.get('date_debut') or '', 'end': promotion.get('date_fin') or ''}
    cohort = candidate_year(row)
    academic_year = today.year if today.month >= 9 else today.year - 1
    year = max(cohort, min(academic_year, cohort + 1))
    return {'start': f'{year}-09-01', 'end': f'{year+1}-08-31'}


def _date(value, label):
    try:
        if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            raise ValueError
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError(f'Renseignez une {label} valide.') from None


def _text(drawing, key, value, height, size=7):
    """Fit names without clipping or silently truncating any part of the identity."""
    left, top, right, bottom = FIELDS[key]
    width = right - left - 2
    value = ' '.join(str(value).split())
    font = FONT
    if key == 'holder_name':
        glyphs = pdfmetrics.getFont(HANDWRITING).face.charToGlyph
        if all(ord(char) in glyphs for char in value):
            font = HANDWRITING
    fitted = min(size, size * width / max(1, pdfmetrics.stringWidth(value, font, size)))
    if fitted < 5.5 and key in ('nom', 'prenom'):
        # The original identity slots can hold two small lines, separated from
        # the next field by the model's existing gap. Keep compound names whole.
        splits = [i for i, character in enumerate(value) if character == ' ']
        if not splits:
            splits = [len(value)//2]
        split = min(splits, key=lambda i: max(pdfmetrics.stringWidth(value[:i].strip(), font, 5.5),
                                             pdfmetrics.stringWidth(value[i:].strip(), font, 5.5)))
        lines = [value[:split].strip(), value[split:].strip()]
        if any(pdfmetrics.stringWidth(line, font, 5.5) > width for line in lines):
            raise ValueError('Un nom est trop long pour la carte. Vérifiez l’identité dans l’onglet Informations.')
        drawing.setFont(font, 5.5)
        for index, line in enumerate(lines):
            drawing.drawString(left+1, height-top-1.6-index*5.7, line)
        return
    drawing.setFont(font, fitted)
    drawing.drawString(left + 1, height - (top + bottom) / 2 - fitted * .34, value)


def student_card_details(row, photo, *, start=None, end=None, specimen=False):
    if not row.get('nom') or not row.get('prenom'):
        raise ValueError('Renseignez le nom et le prénom dans l’onglet Informations.')
    birth = _date(row.get('date_naissance'), 'date de naissance')
    defaults = student_card_dates(row) if start is None or end is None else {}
    first = _date(start if start is not None else defaults['start'], 'date de début')
    last = _date(end if end is not None else defaults['end'], 'date de fin')
    if first >= last:
        raise ValueError('La date de fin de validité doit être postérieure à la date de début.')
    if birth >= first:
        raise ValueError('Vérifiez la date de naissance et les dates de validité.')
    if row.get('mode') not in ADDRESSES:
        raise ValueError('Renseignez le parcours présentiel ou distanciel dans la fiche.')
    if photo is None and not specimen:
        raise ValueError('Ajoutez une photo d’identité au dossier avant de générer la carte.')
    return birth, first, last


def student_card_pdf(row, photo, *, start=None, end=None, layout='carte', specimen=False):
    row = dict(row)
    if layout not in ('a4', 'carte'):
        raise ValueError('Choisissez le format carte pour l’impression sur badge.')
    birth, first, last = student_card_details(row, photo, start=start, end=end, specimen=specimen)
    if FONT not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(FONT, str(ROOT / 'assets/certificates/fonts/LiberationSans-Regular.ttf')))
    if HANDWRITING not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(HANDWRITING, str(ROOT / 'assets/student_cards/kalam/Kalam-Regular.ttf')))
    street, city = ADDRESSES[row['mode']]
    values = dict(nom=last_name(row['nom']), prenom=first_name(row['prenom']), birth=birth.strftime('%d/%m/%Y'),
                  validity=f'{first:%d/%m/%Y} au {last:%d/%m/%Y}', director=DIRECTOR,
                  website=WEBSITE, school=SCHOOL, street=street, city=city, phone=PHONE)
    source = PdfReader(TEMPLATE)
    cards = PdfWriter()
    # Recto (identity) first, verso (school) second. Keep the supplied artwork intact.
    cards.append(source, pages=[1, 0])
    for index, page in enumerate(cards.pages):
        width, height = float(page.mediabox.width), float(page.mediabox.height)
        overlay = BytesIO()
        drawing = canvas.Canvas(overlay, pagesize=(width, height), invariant=1)
        drawing.setFillColorRGB(.14, .17, .25)
        for key in (('nom', 'prenom', 'birth', 'validity') if index == 0 else
                    ('director', 'website', 'school', 'street', 'city', 'phone')):
            _text(drawing, key, values[key], height, size={'nom': 9, 'prenom': 8, 'birth': 8}.get(key, 7))
        if index == 0:
            _text(drawing, 'prefill_label', 'Nom prérempli', height, size=5.5)
            _text(drawing, 'holder_name', first_name(row['nom']), height, size=12)
            left, top, right, bottom = PHOTO_BOX
            if specimen and photo is None:
                drawing.setFillColorRGB(.9, .93, .97)
                drawing.rect(left, height-bottom, right-left, bottom-top, stroke=0, fill=1)
                drawing.setFillColorRGB(.12, .23, .36)
                drawing.setFont('Helvetica-Bold', 15)
                drawing.drawCentredString((left+right)/2, height-(top+bottom)/2-5,
                                          (row['prenom'][0]+row['nom'][0]).upper())
            else:
                # Contain the saved portrait: never crop the face a second time to fill
                # the slightly taller original photo frame. The white margins are intentional.
                portrait = photo.convert('RGB')
                portrait.thumbnail((800, 1000))
                drawing.drawImage(ImageReader(portrait), left, height-bottom, width=right-left, height=bottom-top,
                                  preserveAspectRatio=True, anchor='c')
        else:
            left, top, right, bottom = LOGO_BOX
            drawing.drawImage(str(ACADEMY_LOGO), left, height-bottom, width=right-left, height=bottom-top,
                              preserveAspectRatio=True, anchor='c', mask='auto')
        if specimen:
            drawing.saveState()
            drawing.translate(width / 2, height / 2)
            drawing.rotate(18)
            drawing.setFillColorRGB(.32, .12, .17)
            drawing.setFillAlpha(.35)
            drawing.setFont('Helvetica-Bold', 30)
            drawing.drawCentredString(0, -6, 'SPÉCIMEN')
            drawing.restoreState()
        drawing.save()
        page.merge_page(PdfReader(BytesIO(overlay.getvalue())).pages[0])
    # Older open sheets may still send format=a4. Always return full-page badge
    # faces so a stale link cannot reintroduce a paper sheet or cutting guides.
    writer = cards
    writer.root_object[NameObject('/ViewerPreferences')] = DictionaryObject({
        NameObject('/PrintScaling'): NameObject('/None'),
    })
    writer.add_metadata({'/Title': 'Carte étudiante - '+person_name(row['nom'],row['prenom']), '/Author': 'Intégrale Academy'})
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def register_student_cards(app, db_connect, upload_dir, require_admin):
    @app.get('/admin/candidat/<cid>/carte-etudiante.pdf')
    def admin_candidate_student_card(cid):
        if not require_admin():
            abort(403)
        with closing(db_connect()) as conn:
            row = conn.execute('SELECT * FROM candidats WHERE id=?', (cid,)).fetchone()
        if not row:
            abort(404)
        row = dict(row)
        try:
            try:
                photo, _, _ = load_candidate_portrait(row, upload_dir(), db_connect)
            except NotFound:
                raise ValueError('La photo d’identité est absente ou illisible. Ajoutez une photo au dossier avant de générer la carte.') from None
            content = student_card_pdf(row, photo, start=request.args.get('debut'), end=request.args.get('fin'),
                                       layout=request.args.get('format', 'carte'))
        except ValueError as exc:
            response = make_response(render_template('student_card_error.html', row=row, error=str(exc),
                                                      title='Carte étudiante'), 400)
        else:
            name = secure_filename(f"{row['nom']}_{row['prenom']}") or cid
            response = send_file(BytesIO(content), mimetype='application/pdf',
                                 download_name=f'Carte_etudiante_{name}.pdf',
                                 as_attachment=False)
        response.headers['Cache-Control'] = 'private, no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        return response
