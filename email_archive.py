"""Read-only copies of sent e-mails. Keep their presentation and omit personal links."""
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlsplit

import requests
from lxml import etree, html

from branded_email import COMPANY_COVER, SCHOOL_COVER, SECURITY_COVER, TITLE_COVER, DEFAULT_BASE, _environment, email_plain_text
from school_email import SENDERS


URL = re.compile(r'https?://[^\s<>)]+', re.I)
MASK = '[lien personnel masqué]'
PRESENTATION_TAGS = set('html head title style body table caption colgroup col thead tbody tfoot tr th td '
                        'p div section article header footer main span center font h1 h2 h3 h4 h5 h6 '
                        'ul ol li strong b em i u s small sup sub br hr blockquote pre code a img'.split())
PRESENTATION_ATTRS = set('lang dir class style align valign colspan rowspan cellpadding cellspacing '
                         'width height border bgcolor color face size role alt'.split())
STATIC_IMAGE = re.compile(r'/static/(?:[\w-]+/)*[\w.-]+\.(?:png|jpe?g|gif|webp)', re.I)

LOGO_PATH = '/static/academy-official-logo.png'
MAIL_IMAGES = {
    'Intégrale Academy': LOGO_PATH,
    'BTS en alternance à Intégrale Academy': '/static/emails/bts-alternance.jpg',
    'Aurélie': '/static/' + SENDERS['aurelie']['avatar'],
    'Aurélie BAYARD-CHAUSSEZ': '/static/messaging/aurelie.png',
    'Memoji de Aurélie CHAUSSEZ': '/static/messaging/aurelie.png',
    'Clément VAILLANT': '/static/messaging/clement.png',
    'L’équipe Intégrale Academy': '/static/messaging/academy.png',
    **{alt: '/static/' + path for path, alt in (COMPANY_COVER, SCHOOL_COVER, SECURITY_COVER, TITLE_COVER)},
    **{'Memoji de ' + sender['name']: '/static/' + sender['avatar'] for sender in SENDERS.values()},
}


def archived_body(markup):
    return URL.sub(MASK, email_plain_text(markup))


def _image_src(src, hosts):
    try:
        url = urlsplit(src)
    except ValueError:
        return None
    if ((url.scheme or url.netloc) and (url.scheme not in ('http', 'https') or url.netloc not in hosts)):
        return None
    return url.path if STATIC_IMAGE.fullmatch(url.path) else None


def preview_html(markup, notice=None):
    if not markup or not markup.strip():
        return ''
    try:
        doc = html.document_fromstring(markup, parser=html.HTMLParser(remove_comments=True))
    except (etree.ParserError, ValueError):
        return ''
    hosts = {urlsplit(DEFAULT_BASE).netloc, urlsplit(os.getenv('BASE_URL') or DEFAULT_BASE).netloc}
    for node in list(doc.iter()):
        if node.tag not in PRESENTATION_TAGS:
            node.drop_tree()
            continue
        if node.tag == 'img':
            src = _image_src(node.get('src', ''), hosts) or MAIL_IMAGES.get(node.get('alt'))
            if not src and 'mail-hero' in node.get('class', '').split():
                src = '/static/emails/security-journey.jpg'
            if not src:
                node.drop_tree()
                continue
        for key in list(node.attrib):
            if key not in PRESENTATION_ATTRS:
                del node.attrib[key]
        if node.tag == 'img':
            node.set('src', src)
        # The mail designs use inline CSS and media queries. External CSS resources
        # and tracking pixels have no place in an archived copy.
        if node.tag == 'style':
            if re.search(r'url\s*\(|@import|https?://', node.text or '', re.I):
                node.drop_tree()
            continue
        if re.search(r'url\s*\(|https?://', node.get('style', ''), re.I):
            del node.attrib['style']
    # Older cached copies lost the logo when Brevo rewrote its image address.
    # This particular header always has the same logo as the original mail template.
    for header in doc.xpath("//td[h1[@class='email-heading'] and p[@class='email-accent'] and not(img)]"):
        shell = _environment.get_template('email_base.html').render(official_logo_url=LOGO_PATH)
        logo = html.document_fromstring(shell).find(".//img[@class='email-logo']")
        if logo is not None:
            header.insert(0, logo)
    # Dropping an element can move its tail to a node already visited above.
    for node in doc.iter():
        if node.tag != 'style' and node.text:
            node.text = URL.sub(MASK, node.text)
        if node.tail:
            node.tail = URL.sub(MASK, node.tail)
    head = doc.find('head')
    if head is None:
        head = etree.Element('head')
        doc.insert(0, head)
    head.insert(0, etree.Element('meta', charset='utf-8'))
    etree.SubElement(head, 'meta', name='viewport', content='width=device-width, initial-scale=1')
    if notice and doc.body is not None:
        label = etree.Element('aside', style='padding:12px 18px;background:#fff6dc;color:#59471c;font:14px/1.5 Arial,sans-serif;text-align:center')
        label.text = notice
        doc.body.insert(0, label)
    return html.tostring(doc, encoding='unicode', method='html', doctype='<!doctype html>')


def brevo_original(message_id, recipient, sent_day):
    """Retrieve only the personalized copy belonging to this archived delivery."""
    api_key = os.getenv('BREVO_API_KEY')
    if not api_key or not message_id or not recipient:
        return ''
    base = 'https://api.brevo.com/v3/smtp/emails'
    headers = {'api-key': api_key, 'accept': 'application/json'}
    address = recipient.strip().casefold()
    today = datetime.now(timezone.utc).date()
    dates = {}
    if sent_day:
        last_day = min(sent_day + timedelta(days=1), today)
        dates = dict(startDate=min(sent_day - timedelta(days=1), last_day).isoformat(), endDate=last_day.isoformat())
    # The message ID identifies the send. Keep the date defaults for recent
    # deliveries; older deliveries require a short explicit date range.
    by_id = {'messageId': message_id}
    if sent_day and sent_day < today - timedelta(days=28):
        by_id.update(dates)
    queries = [by_id]
    if dates:
        queries.append({'email': recipient, **dates})
    try:
        for params in queries:
            response = requests.get(base, params=params, headers=headers, timeout=4, allow_redirects=False)
            if response.status_code != 200:
                logging.getLogger(__name__).warning('Brevo mail archive list: HTTP %s', response.status_code)
                if response.status_code == 400 and params is by_id:
                    continue
                return ''
            for item in response.json().get('transactionalEmails') or ():
                if (item.get('messageId', '').strip('<>') != message_id.strip('<>') or
                        item.get('email', '').strip().casefold() != address or not item.get('uuid')):
                    continue
                response = requests.get(f"{base}/{quote(item['uuid'], safe='')}", headers=headers,
                                        timeout=4, allow_redirects=False)
                if response.status_code != 200:
                    logging.getLogger(__name__).warning('Brevo mail archive content: HTTP %s', response.status_code)
                    return ''
                content = response.json()
                if content.get('email', '').strip().casefold() == address:
                    return preview_html(content.get('body') or '')
                return ''
    except (requests.RequestException, ValueError, TypeError, AttributeError) as error:
        logging.getLogger(__name__).warning('Brevo mail archive response: %s', type(error).__name__)
    return ''
