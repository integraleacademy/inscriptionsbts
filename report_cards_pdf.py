"""Generate one private A4 document at a time, without temporary files on disk."""
from datetime import date
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, KeepTogether, LongTable,
                               PageTemplate, Paragraph, Spacer, Table, TableStyle)

from report_cards import number
from training_programs import BTS_LABELS

NAVY, BLUE, MUTED = '#102B58', '#2352A5', '#4E617C'
INK, LINE, FAINT, WHITE = '#172C48', '#D6E0ED', '#F3F7FC', '#FFFFFF'
WIDTH, HEIGHT = A4
MARGIN = 34
BODY = WIDTH - 2 * MARGIN
REG, BOLD = 'ReportRegular', 'ReportBold'


@lru_cache(maxsize=1)
def _resources():
    from PIL import Image
    assets = Path(__file__).parent / 'assets'
    for font, style in ((REG, 'Regular'), (BOLD, 'Bold')):
        path = assets / 'certificates' / 'fonts' / f'LiberationSans-{style}.ttf'
        pdfmetrics.registerFont(TTFont(font, str(path)))
    with Image.open(assets / 'student_cards' / 'integrale_academy_official.png') as logo:
        logo.thumbnail((220, 220))
        return ImageReader(logo.copy())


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
    mask = canvas.beginPath()
    mask.circle(MARGIN+24, HEIGHT-44, 23)
    canvas.saveState()
    canvas.clipPath(mask, stroke=0)
    canvas.drawImage(_resources(), MARGIN-3, HEIGHT-71, 54, 54, mask='auto')
    canvas.restoreState()
    right = WIDTH - MARGIN
    canvas.setFont(BOLD, 9.5)
    canvas.drawString(MARGIN+62, HEIGHT-33, 'INTÉGRALE ACADEMY')
    canvas.setFillColor(WHITE)
    canvas.setFont(BOLD, 21)
    canvas.drawString(MARGIN+62, HEIGHT-60, title)
    canvas.setFont(BOLD, 13)
    canvas.drawRightString(right, HEIGHT-37, f'Semestre {term.number}   /   {term.year_label}')
    canvas.setFont(REG, 10)
    canvas.drawRightString(right, HEIGHT-57, f'Du {_date(term.start)} au {_date(term.end)}')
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
    elif term.end >= report['today']:
        data.extend([Spacer(1, 5), _p('Résultats provisoires', 9, '#89550B', True)])
    avg = number(student['average']) + (' / 20' if student['average'] is not None else '')
    figures = [_p('MOYENNE GÉNÉRALE', 8, BLUE, True, TA_RIGHT), Spacer(1, 4),
               _p(avg, 17, NAVY, True, TA_RIGHT), Spacer(1, 3),
               _p('Classe  ' + number(report['average']), 9.5, MUTED, False, TA_RIGHT)]
    return Table([[data, figures]], colWidths=[BODY-145, 145], style=[
        ('BACKGROUND', (0,0), (-1,-1), HexColor(FAINT)),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('LEFTPADDING', (0,0), (-1,-1), 14), ('RIGHTPADDING', (0,0), (-1,-1), 14),
        ('TOPPADDING', (0,0), (-1,-1), 12), ('BOTTOMPADDING', (0,0), (-1,-1), 12),
    ])


def _results(student, detail):
    if detail:
        widths = [66, BODY-66-46-64-177, 46, 64, 177]
        titles = ['Date', 'Matière et évaluation', 'Coef.', 'Résultat', 'Commentaire du formateur']
    else:
        widths = [160, 43, 58, 54, BODY-315]
        titles = ['Matière et formateur', 'Notes', 'Élève', 'Classe', 'Appréciation du semestre']
    rows = [[_p(t, 8.6, WHITE, True, TA_CENTER if 0 < i < 4 and not (i == 1 and detail) else 0)
             for i, t in enumerate(titles)]]
    if detail:
        for grade in student['grades']:
            label = [_p(grade['subject'], 9.3, NAVY, True), _p(grade['title'], 9)]
            if grade['trainer']:
                label.append(_p(grade['trainer'], 8.1, MUTED))
            rows.append([_p(_date(grade['day']), 8.6), label, _p(grade['coef_label'], 9, INK, False, TA_CENTER),
                         _p(grade['label'], 9, BLUE, True, TA_CENTER), _p(grade['comment'] or '—')])
    else:
        for row in student['subjects']:
            subject = row['subject']
            label = [_p(subject['name'], 9.5, NAVY, True)]
            if subject['trainers']:
                label.append(_p(subject['trainers'], 8.2, MUTED))
            rows.append([label, _p(row['count'], 9, MUTED, False, TA_CENTER),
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


def _conclusion(student):
    if student['overall']:
        comment = [_p(student['overall'], 10)]
    else:
        comment = [Spacer(1, 38)]
    return Table([[[_p('Appréciation générale', 10.5, NAVY, True), Spacer(1, 7), *comment],
                   [_p('Visa de la direction', 9, MUTED, True, TA_CENTER), Spacer(1, 48)]]],
                 colWidths=[BODY - 134, 134], style=[
                     ('VALIGN', (0,0), (-1,-1), 'TOP'), ('BOX', (0,0), (-1,-1), .7, HexColor(LINE)),
                     ('LINEBEFORE', (1,0), (1,0), .7, HexColor(LINE)),
                     ('TOPPADDING', (0,0), (-1,-1), 10), ('BOTTOMPADDING', (0,0), (-1,-1), 10),
                     ('LEFTPADDING', (0,0), (-1,-1), 11), ('RIGHTPADDING', (0,0), (-1,-1), 11)
                 ])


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
    total = (f"{count} note{'s' if count > 1 else ''} dans la moyenne générale. " if count
             else "Aucune note chiffrée pour ce semestre. ")
    end = [Spacer(1, 10), _p(total +
           "Les notes publiées sont ramenées sur 20 et pondérées par leurs coefficients. "
           "Les absences, les dispenses et les travaux non notés ne comptent pas dans la moyenne.", 8.5, MUTED)]
    if not detail:
        end.extend([Spacer(1, 15), _conclusion(student)])
    story.append(KeepTogether(end))
    doc.build(story)
    return output.getvalue()
