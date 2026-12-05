"""Render the complete Ministry document for posters and the portrait for classic Wallet."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from student_cards import PHOTO_BOX, TEMPLATE_SIZE


FONT_DIR = Path(__file__).parent / 'assets/certificates/fonts'
PAPER = '#ffffff'
INK = '#242a49'
LABEL = '#505671'


@lru_cache(maxsize=96)
def _font(size, bold):
    weight = 'Bold' if bold else 'Regular'
    return ImageFont.truetype(str(FONT_DIR / f'LiberationSans-{weight}.ttf'), size)


def _line(draw, x, y, width, text, size, scale, *, bold=False, ink=INK):
    if not text:
        return
    font = _font(size * scale, bold)
    length = draw.textlength(text, font=font)
    if length > width * scale:
        font = _font(max(1, int(font.size * width * scale / length)), bold)
    draw.text((x * scale, y * scale), text, font=font, fill=ink, anchor='lt')


def _field(draw, x, y, width, label, value, scale, *, size=17, wrap=False):
    if value:
        _line(draw, x, y, width, label, 11, scale, bold=True, ink=LABEL)
        if wrap and draw.textlength(value, font=_font(size * scale, True)) > width * scale:
            splits = [i for i in range(1, len(value)) if value[i - 1] in ' -']
            split = min(splits or [len(value) // 2], key=lambda i: abs(i - len(value) / 2))
            line_size = min(size, 17)
            _line(draw, x, y + 15, width, value[:split].strip(), line_size, scale, bold=True)
            _line(draw, x, y + 17 + line_size, width, value[split:].strip(), line_size, scale, bold=True)
            return
        _line(draw, x, y + 15, width, value, size, scale, bold=True)


def _paste_face(sheet, image, x, y, width, height, scale):
    scaled = ImageOps.contain(image, (width * scale, height * scale), Image.Resampling.LANCZOS)
    sheet.paste(scaled, (x * scale + (width * scale - scaled.width) // 2,
                         y * scale + (height * scale - scaled.height) // 2))


def _thumbnail(image, signed):
    if signed:
        # A scan can have different margins or alignment. Keep its entire face.
        return ImageOps.pad(image, (270, 180), Image.Resampling.LANCZOS, color='white')
    # The original PDF uses the ISO badge format. Reuse the exact portrait
    # rectangle used to draw it, including its white margins and the whole face.
    sx, sy = image.width / TEMPLATE_SIZE[0], image.height / TEMPLATE_SIZE[1]
    left, top, right, bottom = PHOTO_BOX
    return image.crop((round(left*sx), round(top*sy), round(right*sx), round(bottom*sy)))


def _poster(image, side, info, scale):
    # Keep the header and the side crop clear on varying phone sizes.
    sheet = Image.new('RGB', (358 * scale, 448 * scale), PAPER)
    _paste_face(sheet, image, 9, 58, 340, 214, scale)
    draw = ImageDraw.Draw(sheet)
    if side == 'recto':
        _field(draw, 26, 276, 306, 'Titulaire', info['holder'], scale, size=23, wrap=True)
        _field(draw, 26, 334, 306, 'Formation', info['course'], scale, size=18, wrap=True)
        _field(draw, 26, 395, 96, 'Né(e) le', info['birth'], scale, size=16)
        _field(draw, 130, 395, 96, 'Valable du', info['start'], scale, size=16)
        _field(draw, 235, 395, 97, 'Au', info['end'], scale, size=16)
    else:
        _field(draw, 26, 279, 306, 'Établissement', info['school'], scale, size=23)
        _line(draw, 26, 334, 306, info['street'], 17, scale)
        _line(draw, 26, 357, 306, info['city'], 17, scale)
        _field(draw, 26, 391, 149, 'Direction', info['director'], scale, size=16)
        _field(draw, 186, 391, 146, 'Téléphone', info['phone'], scale, size=16)
    return sheet


def wallet_images(image, side, info, *, signed, facsimile=False):
    images = {}
    portrait = _thumbnail(image, signed) if side == 'recto' and not facsimile else None
    for scale, suffix in ((1, ''), (2, '@2x'), (3, '@3x')):
        assets = {'artwork': _poster(image, side, info, scale)}
        if facsimile:
            strip = Image.new('RGB', (375*scale, 144*scale), PAPER)
            _paste_face(strip, image, 0, 0, 375, 144, scale)
            assets['strip'] = strip
        if portrait is not None:
            assets['thumbnail'] = ImageOps.contain(portrait, (90*scale, 90*scale), Image.Resampling.LANCZOS)
        for name, asset in assets.items():
            output = BytesIO()
            asset.save(output, 'PNG')
            images[f'{name}{suffix}.png'] = output.getvalue()
    return images
