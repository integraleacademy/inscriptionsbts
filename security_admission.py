"""Interview invitation for validated security apprenticeship applications."""
from html import unescape
import base64
from pathlib import Path
from urllib.parse import urlencode

from branded_email import SECURITY_COVER, render_branded_email
from school_email import SENDERS


ADVISER = SENDERS['aurelie']
BROCHURE_PATH = Path(__file__).parent / 'assets' / 'brochures' / 'parcours-securite-alternance.pdf'
BROCHURE_NAME = 'Brochure_Parcours_securite_en_alternance.pdf'


def validation_brochure():
    """Freeze the provided PDF into the preview, then send those same bytes."""
    try:
        content = BROCHURE_PATH.read_bytes()
    except OSError as exc:
        raise ValueError('La brochure du parcours sécurité est indisponible. Réessayez après sa remise en place.') from exc
    if not content.startswith(b'%PDF-'):
        raise ValueError('La brochure du parcours sécurité doit être un fichier PDF valide.')
    return {'name': BROCHURE_NAME, 'content': base64.b64encode(content).decode('ascii')}


def validation_subject(*, reminder=False):
    if reminder:
        return 'Parcours sécurité en alternance · Pense à programmer ton entretien'
    return 'Ta candidature est validée · Parcours sécurité en alternance'


def validation_notice(first, *, reminder=False, sms=False):
    first = unescape(first or '')
    if sms:
        return (f'Intégrale Academy · Bonjour {first}, ta candidature au parcours sécurité en alternance est validée. '
                f'Contacte Aurélie pour un entretien : {ADVISER["phone"]} ou {ADVISER["mobile"]}. '
                'Retrouve ses coordonnées dans le mail reçu.')
    return render_branded_email(
        'Programmons ton entretien.' if reminder else 'Ta candidature est validée.',
        template='emails/security_validation.html', first=first, reminder=reminder, sender=ADVISER,
        eyebrow='Admissions', accent_title='Parcours sécurité en alternance', cover=SECURITY_COVER,
        preview_text='Rencontre Aurélie pour préparer la suite. Ta brochure est jointe à ce mail.',
        closing='À très bientôt,', contact_url='mailto:' + ADVISER['email'] + '?' + urlencode({
            'subject': 'Entretien – Parcours sécurité en alternance',
        }))
