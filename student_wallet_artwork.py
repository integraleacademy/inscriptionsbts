"""Place one uncut card face and legible details in Apple's two image layouts."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


FONT_DIR = Path(__file__).parent / 'assets/certificates/fonts'
PAPER = '#f3f4f8'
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


def _strip(image, side, info, scale):
    # A store-card strip is only 144 points high. Keep the whole original on
    # the left and use the previously empty space for large, high-contrast type.
    sheet = Image.new('RGB', (375 * scale, 144 * scale), PAPER)
    _paste_face(sheet, image, 4, 2, 224, 140, scale)
    draw = ImageDraw.Draw(sheet)
    if side == 'recto':
        _field(draw, 237, 9, 125, 'Né(e) le', info['birth'], scale)
        _field(draw, 237, 54, 125, 'Valable du', info['start'], scale)
        _field(draw, 237, 99, 125, 'Au', info['end'], scale)
    else:
        _field(draw, 237, 22, 126, 'Direction', info['director'], scale, size=16)
        _field(draw, 237, 85, 126, 'Téléphone', info['phone'], scale, size=16)
    return sheet


def _poster(image, side, info, scale):
    # Keep the header and the side crop clear on varying phone sizes.
    sheet = Image.new('RGB', (358 * scale, 448 * scale), PAPER)
    _paste_face(sheet, image, 22, 62, 314, 198, scale)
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


def wallet_images(image, side, info):
    images = {}
    for scale, suffix in ((1, ''), (2, '@2x'), (3, '@3x')):
        for name, render in (('strip', _strip), ('artwork', _poster)):
            output = BytesIO()
            render(image, side, info, scale).save(output, 'PNG')
            images[f'{name}{suffix}.png'] = output.getvalue()
    return images
