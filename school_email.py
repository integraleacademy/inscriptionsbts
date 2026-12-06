"""CRM-inspired school mail layouts and the two authorized sender identities."""
from html import escape

from branded_email import BTS_COVER, COMPANY_COVER, FORM_MARKER, render_branded_email
from person_names import person_name
from urllib.parse import urlsplit


# Public professional details already used by the academy's assistance site.
# Assets: existing admissions memoji (Aurélie) and integraleconnect.com (Clément).
SENDERS = {
    'clement': dict(id='clement', name=person_name('VAILLANT', 'Clément'), role='Directeur · Intégrale Academy',
                    email='clement@integraleacademy.com', phone='04 22 47 07 68',
                    phone_link='+33422470768', avatar='messaging/clement.png'),
    'aurelie': dict(id='aurelie', name='Aurélie BAYARD-CHAUSSEZ', role='Chargée des relations clients',
                    email='aurelie@integraleacademy.com', phone='04 87 83 06 15',
                    phone_link='+33487830615', avatar='messaging/aurelie.png',
                    mobile='07 69 39 04 57', mobile_link='+33769390457'),
}
BTS_ADVISER = {**SENDERS['aurelie'], 'role': 'Responsable des BTS'}
BTS_ADMISSIONS_CONTACT = {**BTS_ADVISER, 'name': 'Aurélie Chaussé'}
LAYOUTS = {'crm': 'Signature CRM', 'letter': 'Courrier personnel'}
DEFAULT_ACCENT = 'On avance avec vous.'


BTS_LAYOUT = 'bts'
BTS_MARKER = '<body data-academy-email="v1" data-bts-mail="aurelie" ' + FORM_MARKER


def render_bts_email(title, content_html, *, eyebrow='BTS · Admissions', accent_title='',
                     preview_text='', action_url=None, action_label=None, security_note='', sender=None, **context):
    return render_branded_email(title, content_html, eyebrow=eyebrow, accent_title=accent_title,
                                preview_text=preview_text, action_url=action_url, action_label=action_label,
                                security_note=security_note, sender=sender or BTS_ADVISER, bts=True, cover=BTS_COVER, **context)


def email_options(data, *, bts=False):
    """One validated set of options for individual and group messages."""
    options = {key: data.get(key, default) for key, default in (
        ('sender_id', 'clement'), ('layout', 'crm'), ('accent_title', DEFAULT_ACCENT),
        ('action_url', ''), ('action_label', ''))}
    if not isinstance(options['sender_id'], str) or options['sender_id'] not in SENDERS:
        raise ValueError('Choisissez Clément VAILLANT ou Aurélie BAYARD-CHAUSSEZ comme expéditeur.')
    if not isinstance(options['layout'], str) or (options['layout'] not in LAYOUTS and not (bts and options['layout'] == BTS_LAYOUT)):
        raise ValueError('Choisissez une présentation proposée.')
    accent = options['accent_title']
    if not isinstance(accent, str) or len(accent) > 120 or any(ord(c) < 32 for c in accent):
        raise ValueError('La phrase en italique doit tenir sur une ligne de 120 caractères maximum.')
    options['accent_title'] = accent.strip()
    for field in ('action_url', 'action_label'):
        if not isinstance(options[field], str):
            raise ValueError('Vérifiez le texte et le lien du bouton.')
        options[field] = options[field].strip()
    url, label = options['action_url'], options['action_label']
    if url:
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or len(url) > 2000 or any(ord(c) < 33 for c in url):
            raise ValueError('Le bouton doit mener vers une adresse https:// valide.')
        if not label or len(label) > 80 or any(ord(c) < 32 for c in label):
            raise ValueError('Nommez le bouton (80 caractères maximum sur une ligne).')
    else:
        options['action_label'] = ''
    if bts:
        options.update(sender_id='aurelie', layout=BTS_LAYOUT)
    return options


def message_paragraphs(body):
    return ''.join('<p>' + '<br>'.join(escape(p).split('\n')) + '</p>' for p in body.split('\n\n'))


def render_school_email(subject, body, sender_id='clement', layout='crm', *, action_url='', action_label='', accent_title=DEFAULT_ACCENT, security_note='', eyebrow=None):
    if not isinstance(sender_id, str) or sender_id not in SENDERS:
        raise ValueError('Choisissez Clément VAILLANT ou Aurélie BAYARD-CHAUSSEZ comme expéditeur.')
    if not isinstance(layout, str) or layout not in (*LAYOUTS, BTS_LAYOUT):
        raise ValueError('Choisissez une présentation proposée.')
    if not isinstance(accent_title, str) or len(accent_title)>120 or any(ord(c)<32 for c in accent_title):
        raise ValueError('La phrase en italique doit tenir sur une ligne de 120 caractères maximum.')
    content = message_paragraphs(body)
    options = dict(accent_title=accent_title.strip(), preview_text=body.replace('\n', ' ')[:160],
                   action_url=action_url, action_label=action_label, security_note=security_note)
    if layout == BTS_LAYOUT:
        return render_bts_email(subject, content, eyebrow=eyebrow or 'BTS · Scolarité', **options), dict(BTS_ADVISER)
    sender = dict(SENDERS[sender_id])
    html = render_branded_email(subject, content, eyebrow=eyebrow or 'Vie de l’école',
                                sender=sender, letter=layout == 'letter',
                                cover=COMPANY_COVER if eyebrow == 'RELATIONS ENTREPRISES' else None, **options)
    return html, sender


def school_message_content(data, *, eyebrow=None, bts=False):
    if not isinstance(data, dict):
        raise ValueError('Requête invalide.')
    channel = data.get('channel', 'email')
    subject = str(data.get('subject') or '').strip()
    body = str(data.get('body') or '').strip()
    if channel not in ('email', 'sms') or not body or len(body) > (20000 if channel == 'email' else 1600) or '\x00' in body:
        raise ValueError('Saisissez un message valide (20 000 caractères par e-mail, 1 600 par SMS).')
    if channel == 'sms':
        return dict(channel=channel, subject='', body=body, html='', sender={})
    if not subject or len(subject) > 200 or any(ord(char) < 32 for char in subject):
        raise ValueError('Saisissez un objet de 200 caractères maximum sur une ligne.')
    html, sender = render_school_email(subject, body, eyebrow=eyebrow, **email_options(data, bts=bts))
    return dict(channel=channel, subject=subject, body=body, html=html, sender=sender)
