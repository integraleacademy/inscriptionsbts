"""Public download and facing-page preview of the apprenticeship brochure."""
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from flask import abort, send_file
from security_intake import CALENDARS
from pypdf import PdfReader, PdfWriter, Transformation
from pypdf.generic import Fit


BROCHURE = Path(__file__).parent / 'assets' / 'brochures' / 'Brochure-Parcours-securite-alternance-2027.pdf'


def send_security_planning(session_key):
    if session_key not in CALENDARS:
        abort(404)
    return send_file(BROCHURE.with_name(f'Planning-alternance-{session_key}.pdf'), mimetype='application/pdf')


@lru_cache(maxsize=1)
def _spread_preview():
    # The source ships with each deploy. Cache its composed pages once per worker.
    reader = PdfReader(BROCHURE)
    pages = list(reader.pages)
    spreads = [pages[:1]] + [pages[start:start + 2] for start in range(1, len(pages), 2)]
    writer = PdfWriter()
    source_to_spread = []
    for spread_index, group in enumerate(spreads):
        first = len(source_to_spread) + 1
        last = first + len(group) - 1
        if len(group) == 1:
            writer.add_page(group[0])
        else:
            height = max(page.cropbox.height for page in group)
            sheet = writer.add_blank_page(sum(page.cropbox.width for page in group), height)
            left = 0
            for page in group:
                # Align visible edges. Some source pages also include printer's bleed.
                box = page.cropbox
                offset = Transformation().translate(tx=left - box.left, ty=height - box.top)
                sheet.merge_transformed_page(page, offset)
                left += box.width
        label = str(first) if first == last else f'{first}–{last}'
        writer.set_page_label(spread_index, spread_index, prefix=label)
        source_to_spread.extend([spread_index] * len(group))

    def copy_bookmarks(entries, parent=None):
        preceding = parent
        for entry in entries:
            if isinstance(entry, list):
                copy_bookmarks(entry, preceding)
            else:
                index = reader.get_destination_page_number(entry)
                target = source_to_spread[index] if index is not None and index >= 0 else None
                preceding = writer.add_outline_item(entry.title, target, parent=parent, fit=Fit.fit())

    copy_bookmarks(reader.outline)
    writer.add_metadata({'/Title': 'Parcours sécurité en alternance 2027 – Doubles pages', '/Author': 'Intégrale Academy'})
    writer.page_layout = '/SinglePage'
    writer.page_mode = '/UseNone'
    output = BytesIO()
    writer.write(output)
    content = output.getvalue()
    return content, sha256(content).hexdigest()


def send_security_brochure(*, preview):
    if not preview:
        return send_file(BROCHURE, as_attachment=False)
    content, etag = _spread_preview()
    return send_file(BytesIO(content), mimetype='application/pdf', etag=etag,
                     download_name=f'{BROCHURE.stem}-doubles-pages.pdf')
