"""Generate one private A4 document at a time, without temporary files on disk."""
from datetime import date
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from flask import g, has_request_context
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, Image, KeepTogether, LongTable,
                               PageTemplate, Paragraph, Spacer, Table, TableStyle)

from report_cards import number
from person_names import trainer_label, trainer_list
from training_programs import BTS_LABELS

NAVY, BLUE, MUTED = '#102B58', '#2352A5', '#4E617C'
INK, LINE, FAINT, WHITE = '#172C48', '#D6E0ED', '#F3F7FC', '#FFFFFF'
WIDTH, HEIGHT = A4
MARGIN = 34
BODY = WIDTH - 2 * MARGIN
REG, BOLD = 'ReportRegular', 'ReportBold'


@lru_cache(maxsize=1)
def _resources():
    assets = Path(__file__).parent / 'assets'
    for font, style in ((REG, 'Regular'), (BOLD, 'Bold')):
        path = assets / 'certificates' / 'fonts' / f'LiberationSans-{style}.ttf'
        pdfmetrics.registerFont(TTFont(font, str(path)))


ROOT = Path(__file__).parent


@lru_cache(maxsize=1)
def _direction_assets():
    # The same two images, in the same order, as the school's certificate.
    # Keep the originals in the existing protected document pipeline.
    with ZipFile(ROOT / 'static/templates/certificat_scolarite_presentiel.docx') as source:
        return tuple(source.read(f'word/media/image{i}.png') for i in (1, 2))


def _visa():
    content = [_p('Visa de la direction', 9, NAVY, True, TA_CENTER),
               Spacer(1, 3), _p('Clément VAILLANT · Directeur général', 8, MUTED, False, TA_CENTER)]
    if has_request_context() and getattr(g,'campus_test_time',None):
        return content + [Spacer(1, 12), _p('SPÉCIMEN · Sans valeur officielle',8,MUTED,True,TA_CENTER)]
    seal, signature = _direction_assets()
    content.append(Table([[Image(BytesIO(seal),width=113,height=39.46,mask='auto'),
                           Image(BytesIO(signature),width=74,height=41.43,mask='auto')]],
                         colWidths=[116,76], rowHeights=[45], hAlign='CENTER',
                         style=[('VALIGN',(0,0),(-1,-1),'MIDDLE'),
                                ('LEFTPADDING',(0,0),(-1,-1),1),('RIGHTPADDING',(0,0),(-1,-1),1)]))
    return content


def _date(value):
    return date.fromisoformat(value).strftime('%d/%m/%Y')


def _p(text, size=9, color=INK, bold=False, align=0):
    style = ParagraphStyle('result', fontName=BOLD if bold else REG, textColor=HexColor(color),
                           fontSize=size, leading=size * 1.26, alignment=align, splitLongWords=True)
    return Paragraph(escape(' '.join(str(text).split())), style)


def _line(text, size, limit):
    value = ' '.join(text.split())
    if pdfmetrics.stringWidth(value, REG, size) <= limit:
        return value
    while value and pdfmetrics.stringWidth(value + '…', REG, size) > limit:
        value = value[:-1]
    return value + '…'


def _stationery(canvas, doc, report, student, title):
    term = report['term']
    canvas.saveState()
    canvas.setFillColor(NAVY)
    canvas.rect(0, HEIGHT-88, WIDTH, 88, fill=1, stroke=0)
    canvas.setFillColor('#F4C564')
    canvas.rect(0, HEIGHT-91, WIDTH, 3, fill=1, stroke=0)
    canvas.drawImage(str(ROOT / 'static/academy-official-logo.png'), MARGIN, HEIGHT-69,
                     width=167, height=50, preserveAspectRatio=True, mask='auto')
    right = WIDTH - MARGIN
    canvas.setFillColor(WHITE)
    canvas.setFont(BOLD, 19)
    canvas.drawRightString(right, HEIGHT-32, title)
    canvas.setFont(BOLD, 13)
    canvas.drawRightString(right, HEIGHT-52, f'Semestre {term.number}   /   {term.year_label}')
    canvas.setFont(REG, 10)
    canvas.drawRightString(right, HEIGHT-69, f'Du {_date(term.start)} au {_date(term.end)}')
    canvas.setStrokeColor(LINE)
    canvas.line(MARGIN, 43, right, 43)
    canvas.setFont(REG, 8.5)
    canvas.setFillColor(MUTED)
    canvas.drawString(MARGIN, 27, _line(student['name'], 8.5, 245))
    canvas.drawRightString(right, 27, f"Intégrale Academy     •     Édité le {_date(report['today'])}     •     Page {doc.page}")
    canvas.restoreState()


def _summary(report, student):
    term = report['term']
    info = BTS_LABELS.get(report['promotion']['bts'], report['program'])
    promotion = report['promotion']
    placement = promotion['nom']
    if promotion['bts'] in BTS_LABELS:
        year = '1re' if term.number <= 2 else '2e'
        placement = (f"{report['program']}   •   {year} année   •   "
                     f"Promotion {promotion['date_debut'][:4]}–{promotion['date_fin'][:4]}")
    data = [
        _p(student['name'], 16, NAVY, True), Spacer(1, 4), _p(info, 10, INK, True),
        _p(placement, 9, MUTED)
    ]
    if not student['eligible']:
        data.extend([Spacer(1, 5), _p('Aperçu sans résultat publié', 9, '#89550B', True)])
    elif report.get('approved'):
        data.extend([Spacer(1,5),_p('Document validé par la direction', 9, BLUE, True)])
    elif term.end >= report['today']:
        data.extend([Spacer(1, 5), _p('Résultats provisoires', 9, '#89550B', True)])
    avg = number(student['average']) + (' / 20' if student['average'] is not None else '')
    figures = [_p('MOYENNE GÉNÉRALE', 8, BLUE, True, TA_RIGHT), Spacer(1, 4),
               _p(avg, 17, NAVY, True, TA_RIGHT), Spacer(1, 3),
               _p('' if report.get('personal') else 'Classe  ' + number(report['average']), 9.5, MUTED, False, TA_RIGHT)]
    return Table([[data, figures]], colWidths=[BODY-145, 145], style=[
        ('BACKGROUND', (0,0), (-1,-1), HexColor(FAINT)),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('LEFTPADDING', (0,0), (-1,-1), 14), ('RIGHTPADDING', (0,0), (-1,-1), 14),
        ('TOPPADDING', (0,0), (-1,-1), 12), ('BOTTOMPADDING', (0,0), (-1,-1), 12),
    ])


def _results(student, detail):
    if detail:
        widths = [64, BODY-64-52-64-174, 52, 64, 174]
        titles = ['Date', 'Matière et évaluation', 'Coef. du devoir', 'Résultat', 'Commentaire du formateur']
    else:
        widths = [154, 38, 42, 48, 48, BODY-330]
        titles = ['Matière et formateur', 'Notes', 'Coef.', 'Élève', 'Classe', 'Appréciation du semestre']
    rows = [[_p(t, 8.6, WHITE, True, TA_CENTER if int(detail) < i < len(titles)-1 else 0)
             for i, t in enumerate(titles)]]
    if detail:
        for grade in student['grades']:
            label = [_p(grade['subject'], 9.3, NAVY, True),
                     _p(grade['subject_weight'], 8.1, MUTED), _p(grade['title'], 9)]
            if grade['trainer']:
                label.append(_p(trainer_label(grade['trainer']), 8.1, MUTED))
            rows.append([_p(_date(grade['day']), 8.6), label, _p(grade['coef_label'], 9, INK, False, TA_CENTER),
                         _p(grade['label'], 9, BLUE, True, TA_CENTER), _p(grade['comment'] or '—')])
    else:
        for row in student['subjects']:
            subject = row['subject']
            label = [_p(subject['name'], 9.5, NAVY, True)]
            if subject['trainers']:
                # Older approved snapshots may still carry both display formats.
                label.append(_p(trainer_list(subject['trainers'].split(', ')), 8.2, MUTED))
            rows.append([label, _p(row['count'], 9, MUTED, False, TA_CENTER),
                         _p(subject['shared_unit'] or subject['display_coef'], 9, INK, True, TA_CENTER),
                         _p(number(row['average']), 10, BLUE, True, TA_CENTER),
                         _p(number(subject['average']), 9.5, MUTED, False, TA_CENTER),
                         _p(row['comment'] or '—', 9.2)])
    if len(rows) == 1:
        return _p('Aucune évaluation publiée sur cette période.', 10, MUTED)
    return LongTable(rows, colWidths=widths, repeatRows=1, splitInRow=1, style=TableStyle([
        ('BACKGROUND', (0,0), (-1,0), HexColor(NAVY)),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), (HexColor(WHITE), HexColor(FAINT))),
        ('LINEBELOW', (0,1), (-1,-1), .45, HexColor(LINE)),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('TOPPADDING', (0,0), (-1,-1), 7), ('BOTTOMPADDING', (0,0), (-1,-1), 7),
        ('LEFTPADDING', (0,0), (-1,-1), 6), ('RIGHTPADDING', (0,0), (-1,-1), 6),
    ]))


def _conclusion(student, detail):
    visa = _visa()
    if detail:
        return Table([[visa]], colWidths=[216], hAlign='RIGHT', style=[
            ('BOX',(0,0),(-1,-1),.7,HexColor(LINE)),
            ('TOPPADDING',(0,0),(-1,-1),8), ('BOTTOMPADDING',(0,0),(-1,-1),5)])
    text = [_p('Appréciation générale', 10.5, NAVY, True), Spacer(1, 7),
            _p(student['overall'] or '—', 10)]
    return Table([[text,visa]], colWidths=[BODY-216,216], style=[
        ('VALIGN',(0,0),(-1,-1),'TOP'), ('BOX',(0,0),(-1,-1),.7,HexColor(LINE)),
        ('LINEBEFORE',(1,0),(1,0),.7,HexColor(LINE)),
        ('TOPPADDING',(0,0),(-1,-1),9), ('BOTTOMPADDING',(0,0),(-1,-1),6),
        ('LEFTPADDING',(0,0),(-1,-1),10), ('RIGHTPADDING',(0,0),(-1,-1),10)])


def render_pdf(report, student, *, detail=False):
    _resources()
    title = 'Relevé de notes' if detail else 'Bulletin scolaire'
    output = BytesIO()
    doc = BaseDocTemplate(output, pagesize=A4, title=title, author='Intégrale Academy')
    frame = Frame(MARGIN, 58, BODY, HEIGHT-169, topPadding=0, bottomPadding=0,
                  leftPadding=0, rightPadding=0)
    doc.addPageTemplates(PageTemplate(id='report', frames=[frame],
                         onPage=lambda c,d: _stationery(c,d,report,student,title)))
    count = student['count']
    story = [_summary(report, student), Spacer(1, 18),
             _p('Détail des évaluations' if detail else 'Résultats par matière', 12, NAVY, True),
             Spacer(1, 8), _results(student, detail)]
    total = (f"{count} note{'s' if count > 1 else ''} sur le semestre. " if count
             else "Aucune note chiffrée pour ce semestre. ")
    method = ("Les notes publiées sont ramenées sur 20 et pondérées par les coefficients des devoirs. "
              "La moyenne générale pondère les moyennes des matières par leurs coefficients d’examen. "
              "Les matières sans note, les absences et les dispenses sont exclues du calcul.")
    if report['excluded']:
        method += " Une matière de coefficient zéro ne compte pas dans la moyenne générale."
    if report['provisional']:
        method += " * Coefficient provisoire de 1 en attendant le coefficient de la matière."
    end = [Spacer(1, 10)]
    if report['shared_u4']:
        unit = student['units']['U4']
        mark = number(unit['average']) + (' / 20' if unit['average'] is not None else '')
        end.extend([_p('U4 · Relation commerciale interculturelle · ' + mark + ' · Coefficient 7', 9.5, NAVY, True),
                    _p('Les moyennes en français et en anglais ont le même poids. '
                       'Si une seule est disponible, elle compte pour toute l’épreuve.', 8.5, MUTED), Spacer(1, 6)])
    end.append(_p(total + method, 8.5, MUTED))
    end.extend([Spacer(1, 12), _conclusion(student,detail)])
    story.append(KeepTogether(end))
    doc.build(story)
    return output.getvalue()
