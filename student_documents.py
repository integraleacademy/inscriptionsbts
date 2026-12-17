"""School documents for the authenticated student's own dossier only."""
from contextlib import closing
from datetime import date
from functools import wraps
from io import BytesIO
import re

from pathlib import Path
from flask import abort, g, redirect, render_template, request, send_file, session, url_for
from werkzeug.exceptions import NotFound
from werkzeug.utils import secure_filename

from campaign import candidate_year
from admission_journey import confirmed_enrollment
from candidate_access import get_authenticated_student
from candidate_photos import load_candidate_portrait
from certificates import certificate_pdf
from student_card_copies import (CARD_PDF_PATH, WALLET_PDF_PATH, WALLET_PRESENTATION_PATH,
                                 StudentCard, card_faces, card_reference, present_card, signed_card)
from student_cards import CARD_FACTS, card_information, student_card_dates, student_card_pdf
from student_wallet import current_signer, student_pass
from student_calendar import student_calendar, student_placement

def enrollment_message(row):
    status = (row.get('statut') or '').lower()
    if confirmed_enrollment(status, row.get('date_confirmee'), row.get('date_reconfirmee')):
        return ''
    if status == 'annulee':
        return 'Ta candidature est annulée. Contacte l’école pour faire le point sur tes documents.'
    return 'Tes documents seront disponibles ici après la confirmation de ton inscription.'


def register_student_documents(app, db_connect, upload_dir):
    from training_programs import program_name
    app.jinja_env.globals.setdefault('program_name', program_name)
    @app.after_request
    def student_document_headers(response):
        if request.path == '/espace/documents' or request.path.startswith('/espace/documents/'):
            response.headers.update({
                'Cache-Control': 'private, no-store',
                'Referrer-Policy': 'no-referrer',
                'X-Content-Type-Options': 'nosniff',
            })
            response.vary.add('Cookie')
        return response

    def student_required(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            reference = kwargs.get('reference')
            if reference and not re.fullmatch('[a-f0-9]{64}', reference):
                abort(404)
            identity = get_authenticated_student(app, db_connect, allow_initial=True)
            if request.endpoint == 'student_card_document':
                face = kwargs.get('face')
                if face is not None and face not in ('recto', 'verso'):
                    abort(404)
                if not identity or identity['must_change']:
                    session['_return_to_student_card'] = {'reference': reference, 'face': face} if face else reference or True
            if not identity:
                return redirect('/espace/connexion')
            if identity['must_change']:
                return redirect('/espace/mot-de-passe')
            if set(request.args) - {'download'} or (
                'download' in request.args and request.args.getlist('download') != ['1']
            ):
                abort(400)
            with closing(db_connect()) as conn:
                cid = identity['candidate_id']
                if reference and card_reference(cid) != reference:
                    if getattr(g, 'student_preview', None):
                        abort(404)
                    # A student can have several enrollments. Open the pass holder's
                    # dossier only if it belongs to this same authenticated account.
                    members = conn.execute('SELECT candidate_id FROM student_account_members WHERE account_id=?',
                                           (identity['account_id'],))
                    cid = next((m[0] for m in members if card_reference(m[0]) == reference), None)
                row = conn.execute('SELECT * FROM candidats WHERE id=?', (cid,)).fetchone()
            if not row:
                abort(404)
            return fn(dict(row), *args, **kwargs)
        return wrapped

    def certificate_content(row):
        if not row.get('nom') or not row.get('prenom'):
            raise ValueError('Identité incomplète.')
        if getattr(g, 'campus_test_time', None):
            from reportlab.pdfgen.canvas import Canvas
            from reportlab.lib.pagesizes import A4
            output = BytesIO()
            page = Canvas(output, pagesize=A4)
            page.setTitle("Certificat de scolarité · Spécimen")
            page.setFillColorRGB(.07,.17,.29)
            page.rect(0,720,A4[0],122,fill=1,stroke=0)
            page.drawImage(str(Path(app.static_folder)/'academy-official-logo.png'),48,744,210,74,
                           preserveAspectRatio=True,anchor='w',mask='auto')
            page.setFont('Helvetica-Bold',23)
            page.drawString(48,614,'Certificat de scolarité')
            page.setFont('Helvetica',14)
            page.drawString(48,550, f"{row['prenom']} {row['nom']} est inscrite en BTS {row['bts']}")
            page.drawString(48,523, "à Intégrale Academy pour l’année scolaire 2026-2027.")
            page.setFont('Helvetica-Bold',12)
            page.drawString(48,140,'SPÉCIMEN · Profil fictif sans valeur officielle')
            page.save()
            return output.getvalue()
        from pypdf import PdfReader, PdfWriter
        source = PdfReader(BytesIO(certificate_pdf(row)))
        writer = PdfWriter()
        writer.add_page(source.pages[0])
        writer.add_metadata({'/Title': 'Certificat de scolarité', '/Author': 'Intégrale Academy'})
        output = BytesIO()
        writer.write(output)
        return output.getvalue()

    def card_portrait(row):
        try:
            photo, _, _ = load_candidate_portrait(row, upload_dir(), db_connect)
        except NotFound:
            raise ValueError('Ta photo d’identité est manquante ou illisible. Contacte l’école pour compléter ton dossier.') from None
        return photo

    def card_document(row):
        if getattr(g, 'campus_test_time', None):
            dates = student_card_dates(row, today=g.campus_test_time.date())
            pdf = student_card_pdf(row, None, start=dates['start'], end=dates['end'], specimen=True)
            return StudentCard(pdf, date.fromisoformat(dates['start']), date.fromisoformat(dates['end']), False)
        with closing(db_connect()) as conn:
            copy = signed_card(conn, row['id'])
        if copy:
            return copy
        photo = card_portrait(row)
        try:
            dates = student_card_dates(row)
            pdf = student_card_pdf(row, photo, start=dates['start'], end=dates['end'])
            return StudentCard(pdf, date.fromisoformat(dates['start']), date.fromisoformat(dates['end']), False)
        except ValueError:
            raise ValueError('L’équipe doit compléter tes informations avant de rendre ta carte disponible. Contacte l’école.') from None

    def availability(row):
        message = enrollment_message(row)
        certificate_error = card_error = message
        card = None
        if not message:
            try:
                certificate_content(row)
            except ValueError:
                certificate_error = 'L’équipe doit compléter tes informations avant de rendre ton certificat disponible. Contacte l’école.'
            try:
                card = card_document(row)
            except ValueError as exc:
                card_error = str(exc)
        return certificate_error, card_error, card

    def wallet_signer():
        with closing(db_connect()) as conn:
            try:
                return current_signer(conn, app.secret_key)
            except ValueError:
                return None

    def documents_page(row, *, status=200, wallet_error=None):
        certificate_error, card_error, card = availability(row)
        calendar = None
        if not enrollment_message(row):
            with closing(db_connect()) as conn:
                calendar = student_calendar(conn, row['id'])
        return render_template(
            'student_documents.html', title='Mes documents · Intégrale Academy', row=row,
            year=candidate_year(row), calendar=calendar, certificate_error=certificate_error, card_error=card_error,
            wallet_available=not getattr(g,"campus_test_time",None) and not card_error and wallet_signer() is not None, wallet_error=wallet_error,
            reference=card_reference(row['id']), card=card, card_facts=CARD_FACTS, card_info=card_information(row, card) if card else {},
        ), status

    def file_response(content, row, title, extension, mimetype):
        name = secure_filename(f"{row['nom']}_{row['prenom']}") or 'etudiant'
        return send_file(BytesIO(content), mimetype=mimetype,
                         download_name=f'{title}_{name}.{extension}',
                         as_attachment=extension != 'pdf' and request.args.get('download') == '1', conditional=False)

    @app.get('/espace/documents')
    @student_required
    def student_documents(row):
        return documents_page(row)

    @app.get('/espace/documents/calendrier-alternance.pdf')
    @student_required
    def student_calendar_document(row):
        if enrollment_message(row):
            return documents_page(row, status=403)
        with closing(db_connect()) as conn:
            conn.execute('BEGIN')
            calendar = student_calendar(conn, row['id'])
            if calendar:
                placement = student_placement(conn, row, calendar)
        if not calendar:
            return documents_page(row, status=409)
        from student_calendar_pdf import calendar_pdf
        name = secure_filename(f"{calendar.code}_{row['nom']}_{row['prenom']}")[:120]
        return send_file(BytesIO(calendar_pdf(calendar, row, placement)), mimetype='application/pdf',
                         download_name=f'Calendrier_{name}_{calendar.span}.pdf',
                         as_attachment=False, conditional=False)

    @app.get(WALLET_PRESENTATION_PATH)
    @app.get(WALLET_PDF_PATH)
    @app.get(CARD_PDF_PATH)
    @student_required
    def student_card_document(row, reference=None, face=None):
        if enrollment_message(row):
            return documents_page(row, status=403)
        try:
            card = card_document(row)
        except ValueError:
            return documents_page(row, status=409)
        if face:
            return present_card(card, face, url_for('student_card_document', reference=reference))
        return file_response(card.pdf, row, 'Carte_etudiant_des_metiers', 'pdf', 'application/pdf')

    def wallet_response(row, face):
        if enrollment_message(row):
            return documents_page(row, status=403)
        signer = wallet_signer()
        if signer is None:
            return documents_page(row, status=503, wallet_error='L’ajout à Cartes Apple est momentanément indisponible.')
        try:
            content = student_pass(row, card_document(row), signer, face=face)
        except ValueError:
            return documents_page(row, status=409)
        if face == 'both':
            return file_response(content, row, 'Carte_recto_verso', 'pkpasses', 'application/vnd.apple.pkpasses')
        return file_response(content, row, f'Carte_{face}', 'pkpass', 'application/vnd.apple.pkpass')

    @app.get('/espace/documents/carte-etudiante/<style>.pkpasses')
    @app.get('/espace/documents/carte-etudiante.pkpasses')
    @student_required
    def student_card_wallet_bundle(row, style=None):
        if style not in (None, 'modele'):
            abort(404)
        return wallet_response(row, 'both')

    @app.get('/espace/documents/carte-etudiante/<face>.pkpass')
    @app.get('/espace/documents/carte-etudiante.pkpass')
    @student_required
    def student_card_wallet(row, face='recto'):
        if face not in ('recto', 'verso'):
            abort(404)
        return wallet_response(row, face)

    @app.get('/espace/documents/certificat-scolarite.pdf')
    @student_required
    def student_certificate(row):
        if enrollment_message(row):
            return documents_page(row, status=403)
        try:
            content = certificate_content(row)
        except ValueError:
            return documents_page(row, status=409)
        return file_response(content, row, 'Certificat_scolarite', 'pdf', 'application/pdf')

    @app.get('/espace/documents/carte-etudiante/<face>.png')
    @student_required
    def student_card_image(row, face):
        if face not in ('recto', 'verso'):
            abort(404)
        if enrollment_message(row):
            return documents_page(row, status=403)
        try:
            card = card_document(row)
        except ValueError:
            return documents_page(row, status=409)
        output = BytesIO()
        image, = card_faces(card.pdf, (0 if face == 'recto' else 1,))
        image.save(output, format='PNG')
        return file_response(output.getvalue(), row, f'Carte_etudiante_{face}', 'png', 'image/png')
