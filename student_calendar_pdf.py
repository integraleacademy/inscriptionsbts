"""One A4 landscape page per published year of the private alternance calendar."""
from calendar import monthrange
from datetime import date
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree

from reportlab.graphics import renderPDF
from reportlab.graphics.shapes import Drawing
from reportlab.graphics.svgpath import SvgPath
from reportlab.lib.colors import HexColor

from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from person_names import person_name
from planning_pdf import MONTHS
from training_programs import BTS_LABELS, program_name

WIDTH, HEIGHT = landscape(A4)
LEFT, RIGHT = 26, WIDTH - 26
NAVY, INK, SOFT, BLUE = '#11294B', '#152F4C', '#445F79', '#134F94'
STYLES = {
    'school': ('Centre de formation', '#174F90', '#FFFFFF'),
    'company': ('En entreprise', '#D6F1E8', '#095C4A'),
    'weekend': ('Week-end', '#E9EEF3', '#50687D'),
    'public_holiday': ('Férié en semaine', '#FFE2A8', '#77420B'),
    'holiday': ('Vacances', '#CFEAF9', '#245375'),
    'closed': ('Fermeture', '#F6DBD8', '#803938'),
    'outside': ('Hors période', '#F8F9FB', '#8392A3'),
}
ASSETS = Path(__file__).parent / 'assets'
REGULAR, BOLD = 'Alternance-Regular', 'Alternance-Bold'


@lru_cache(maxsize=1)
def _resources():
    for font in (REGULAR, BOLD):
        file = 'LiberationSans-' + font.split('-')[-1] + '.ttf'
        pdfmetrics.registerFont(TTFont(font, str(ASSETS / 'certificates/fonts' / file)))
    # Use the Academy's vector mark on the navy header, with no background or mask.
    svg = ElementTree.parse(ASSETS.parent / 'static/academy-bird.svg').getroot()
    logo = Drawing(100, 96)
    logo.translate(0, 96)
    logo.scale(1, -1)
    for path in svg.findall('{http://www.w3.org/2000/svg}path'):
        logo.add(SvgPath(path.attrib['d'], fillColor=HexColor(svg.attrib['fill']), strokeColor=None))
    return logo


def _ranges(kinds):
    """Bridge only intervening weekends and public holidays, never an unknown weekday."""
    spans = []
    opened = False
    for number, kind in enumerate(kinds, 1):
        if kind == 'school':
            if opened:
                spans[-1][1] = number
            else:
                spans.append([number, number])
            opened = True
        elif kind not in ('weekend', 'public_holiday'):
            opened = False
    return [f'{a:02d}–{b:02d}' if a != b else f'{a:02d}' for a, b in spans]


def _short(day):
    return day.strftime('%d/%m/%Y')


def _long(day):
    return f"{'1er' if day.day == 1 else day.day} {MONTHS[day.month-1]} {day.year}"


class Sheet:
    def __init__(self, pdf):
        self.pdf = pdf

    def box(self, x, top, width, height, color):
        self.pdf.setFillColor(color)
        self.pdf.rect(x, HEIGHT-top-height, width, height, stroke=0, fill=1)

    def text(self, x, baseline, value, size=9, color=INK, bold=False, align='left', limit=None):
        value = ' '.join(str(value).split())
        font = BOLD if bold else REGULAR
        if limit:
            width = pdfmetrics.stringWidth(value, font, size)
            if width > limit:
                size = max(6.6, size * limit / width)
                if pdfmetrics.stringWidth(value, font, size) > limit:
                    value = value[:240]
                    while value and pdfmetrics.stringWidth(value + '…', font, size) > limit:
                        value = value[:-1]
                    value += '…'
        self.pdf.setFont(font, size)
        self.pdf.setFillColor(color)
        method = {'left': self.pdf.drawString, 'center': self.pdf.drawCentredString,
                  'right': self.pdf.drawRightString}[align]
        method(x, HEIGHT-baseline, value)
        return pdfmetrics.stringWidth(value, font, size)

    def heading(self, calendar, page, row, placement):
        self.box(0, 0, WIDTH, 76, NAVY)
        self.box(0, 75, WIDTH, 2.4, '#FBC763')
        self.pdf.saveState()
        self.pdf.translate(LEFT, HEIGHT-59)
        self.pdf.scale(.46, .46)
        renderPDF.draw(_resources(), self.pdf, 0, 0)
        self.pdf.restoreState()
        title = program_name(calendar.code)
        if calendar.code in BTS_LABELS:
            title += '     /     ' + BTS_LABELS[calendar.code].removeprefix('BTS ').upper()
        self.text(87, 24, title, 10, '#FFCC65', True, limit=580)
        self.text(87, 54, 'Calendrier prévisionnel d’alternance', 24, '#FFFFFF', True, limit=555)
        suffix = 'ʳᵉ' if page.number == 1 else 'ᵉ'
        self.text(RIGHT, 27, f'{page.number}{suffix} ANNÉE', 10.4, '#D7E6F3', True, 'right')
        self.text(RIGHT, 54, page.label, 19.5, '#FFFFFF', True, 'right')
        who = person_name(row.get('nom'), row.get('prenom')) or 'Intégrale Academy'
        name_width = self.text(LEFT, 99, who, 12.4, INK, True, limit=254 if placement.company else 410)
        if placement.company:
            x = LEFT + name_width + 22
            self.text(x, 99, placement.company, 10.6, SOFT, True, limit=475-x)
        if placement.start:
            info = f'Contrat du {_short(placement.start)} au {_short(placement.end)}'
        else:
            info = f'Cycle du {_short(calendar.start)} au {_short(calendar.end)}'
        self.text(RIGHT, 99, info, 10.4, NAVY, True, 'right', 318)
        mode = {'presentiel': 'Puget-sur-Argens   •   Présentiel',
                'distanciel': 'À distance en visioconférence'}.get(row.get('mode'))
        school = 'Intégrale Sécurité Formations   /   Intégrale Academy'
        self.text(LEFT, 117, school + ('   •   ' + mode if mode else ''), 9.4, SOFT, limit=510)
        if placement.hours:
            hours = f'{placement.hours:,}'.replace(',', ' ')
            self.text(RIGHT, 117, f'{hours} h prévues en formation', 9.5, SOFT, True, 'right')
        self.box(LEFT, 130, RIGHT-LEFT, .6, '#C7D5E4')

    def grid(self, page):
        days = page.days
        present = set(days.values())
        legends = [(label, bg) for key, (label, bg, _) in STYLES.items() if key in present]
        x = LEFT
        gap = min(26, (RIGHT-LEFT-sum(17+pdfmetrics.stringWidth(s, BOLD, 9.1) for s, _ in legends))
                  / max(1, len(legends)-1))
        for label, bg in legends:
            self.box(x, 143, 12, 11, '#BDCADA' if bg == '#F8F9FB' else bg)
            self.box(x+.55, 143.55, 10.9, 9.9, bg)
            x += 17 + self.text(x+17, 152, label, 9.1, INK, True) + gap

        month_width, summary_width = 85, 129
        cell = (RIGHT-LEFT-month_width-summary_width)/31
        summary_x = RIGHT-summary_width/2
        self.box(LEFT, 167, RIGHT-LEFT, 22, NAVY)
        self.text(LEFT+7, 181.5, 'MOIS', 9, '#FFFFFF', True)
        for day in range(31):
            self.text(LEFT+month_width+(day+.5)*cell, 181.5, day+1, 8.8, '#FFFFFF', True, 'center')
        self.text(summary_x, 181.5, 'AU CENTRE¹', 8.7, '#FFFFFF', True, 'center')
        months = [(d.year, d.month) for d in days if d.day == 1]
        height = 285 / len(months)
        for index, (year, month) in enumerate(months):
            top = 189+height*index
            if index % 2 == 0:
                self.box(LEFT, top, RIGHT-LEFT, height, '#F1F5F9')
            self.text(LEFT+7, top+height/2+3.1, MONTHS[month-1].capitalize(), 9.8, NAVY, True)
            kinds = []
            for number in range(1, monthrange(year, month)[1]+1):
                day = date(year, month, number)
                kind = days[day]
                kinds.append(kind)
                _, bg, fg = STYLES[kind]
                x = LEFT+month_width+(number-1)*cell
                self.box(x+.35, top+.35, cell-.7, height-.7, bg)
                self.text(x+cell/2, top+height/2-2.7, 'LMMJVSD'[day.weekday()], 6.7, fg, kind == 'school', 'center')
                self.text(x+cell/2, top+height/2+6.6, number, 8.5, fg, kind in ('school','company','public_holiday'), 'center')
            ranges = _ranges(kinds)
            label = ' / '.join(ranges) or '—'
            lines = [label]
            if pdfmetrics.stringWidth(label, BOLD, 8.6) > summary_width-6:
                split = (len(ranges)+1)//2
                lines = [' / '.join(ranges[:split]), ' / '.join(ranges[split:])]
            for line_index, line in enumerate(lines):
                baseline = top+height/2+3+(line_index-(len(lines)-1)/2)*9.4
                self.text(summary_x, baseline, line, 9.6 if len(lines)==1 else 8.4,
                          SOFT if not ranges else BLUE, True, 'center', summary_width-6)
            if month == 1 and index:
                self.box(LEFT, top-.7, RIGHT-LEFT, 1.4, NAVY)
        self.box(LEFT, 474, RIGHT-LEFT, .6, '#B1C4D7')

    def footer(self, calendar, page, placement, index):
        self.text(LEFT, 490, '¹ Les cases bleues indiquent les jours au centre de formation. Les congés et horaires en entreprise relèvent de l’employeur.', 9.1, SOFT)
        self.text(LEFT, 512, 'Parcours de formation', 10.8, NAVY, True)
        self.text(LEFT, 528, f'Début du cycle de la promotion le {_long(calendar.start)}.', 9.4)
        self.text(LEFT, 541, f'Fin du cycle le {_long(calendar.end)}.', 9.4)
        x = 426
        notice = calendar.note
        self.text(x, 512, 'Calendrier de la promotion' if notice else 'Périodes de formation', 10.8, NAVY, True)
        self.text(x, 528, notice or 'Pour les examens, les dates de ta convocation font foi.', 9.4, limit=RIGHT-x)
        self.text(x, 541, 'Consulte ton planning de la semaine pour connaître les horaires de cours.', 9.4, limit=RIGHT-x)
        self.box(LEFT, 554, RIGHT-LEFT, .6, '#B1C4D7')
        self.text(LEFT, 572, 'INTÉGRALE ACADEMY' + ('    /    RNCP ' + placement.rncp if placement.rncp else ''), 8.5, NAVY, True)
        self.text(WIDTH/2, 572, 'Ce calendrier prévisionnel ne justifie pas les heures réalisées.', 8.6, SOFT, align='center')
        self.text(RIGHT, 572, f'{index}  /  {len(calendar.pages)}', 9, NAVY, True, 'right')


def calendar_pdf(calendar, row, placement):
    target = BytesIO()
    pdf = Canvas(target, pagesize=(WIDTH, HEIGHT), pageCompression=1)
    pdf.setAuthor('Intégrale Academy')
    pdf.setTitle('Calendrier prévisionnel d’alternance · ' + program_name(calendar.code))
    sheet = Sheet(pdf)
    for index, page in enumerate(calendar.pages, 1):
        sheet.heading(calendar, page, row, placement)
        sheet.grid(page)
        sheet.footer(calendar, page, placement, index)
        pdf.showPage()
    pdf.save()
    return target.getvalue()
