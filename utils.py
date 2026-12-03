import os, secrets, hmac, hashlib, ssl, smtplib
from datetime import datetime
from urllib.parse import quote
from training_programs import program_name
from campaign import ADMISSION_YEAR, candidate_year
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.application import MIMEApplication
from email.utils import formataddr
import requests
import sib_api_v3_sdk
import base64
from sib_api_v3_sdk.rest import ApiException
from branded_email import DEFAULT_BASE, brand_existing_email, email_plain_text
from school_email import BTS_MARKER, BTS_ADVISER


# =====================================================
# ⚙️ Configuration des variables d'environnement
# =====================================================
MAIL_FROM = os.getenv("SENDER_EMAIL", "ecole@integraleacademy.com")
BASE_URL = os.getenv("BASE_URL", "https://inscriptionsbts.onrender.com")
BREVO_KEY = os.getenv("BREVO_API_KEY")

# =====================================================
# A Brevo message version accepts 99 recipients, including the visible academy address.
BLIND_BATCH_SIZE = 98
MAX_BLIND_RECIPIENTS = 2000 * BLIND_BATCH_SIZE // (BLIND_BATCH_SIZE + 1)


class MailOutcomeUnknown(Exception):
    """The provider may have accepted the request without returning a receipt."""


# ✉️ Envoi d’e-mail via Brevo API (avec suivi)
# =====================================================
def send_mail(to, subject, html, attachments=None, *, copy_admin=True,
              sender_email=None, sender_name=None, reply_to=None, private=False, cc=None,
              bcc=None, attachment_content=None, idempotency_key=None):
    """
    Envoie un e-mail via l’API Brevo
    → + copie automatique à gestion@integraleacademy.com
    """
    html = brand_existing_email(subject, html)
    if BTS_MARKER in html or 'data-admissions-mail="aurelie"' in html:
        sender_email = sender_email or BTS_ADVISER['email']
        sender_name = sender_name or BTS_ADVISER['name'] + ' · Intégrale Academy'
        reply_to = reply_to or BTS_ADVISER['email']
    api_key = BREVO_KEY
    sender_email = sender_email or MAIL_FROM

    if not api_key:
        print("❌ Clé Brevo manquante, mail non envoyé.")
        return False

    # 📩 DESTINATAIRES = candidat + copie admin
    to_list = [{"email": to}]
    if copy_admin:
        to_list.append({"email": "gestion@integraleacademy.com"})

    url = "https://api.brevo.com/v3/smtp/email"
    headers = {
        "accept": "application/json",
        "api-key": api_key,
        "content-type": "application/json",
    }

    data = {
        "sender": {"email": sender_email, "name": sender_name or "Intégrale Academy"},
        "to": to_list,
        "subject": subject,
        "htmlContent": html,
        "textContent": email_plain_text(html),
        "tags": ["parcoursup"],
    }
    if reply_to:
        data["replyTo"] = {"email": reply_to, "name": sender_name or "Intégrale Academy"}
    if cc:
        seen = {recipient["email"].strip().casefold() for recipient in to_list}
        cc_list = []
        for address in ([cc] if isinstance(cc, str) else cc):
            address = address.strip()
            if address and address.casefold() not in seen:
                cc_list.append({"email": address})
                seen.add(address.casefold())
        if cc_list:
            data["cc"] = cc_list

    if bcc:
        blind = [{"email": address} for address in dict.fromkeys(bcc) if address.casefold() != to.casefold()]
        if len(blind) > MAX_BLIND_RECIPIENTS:
            raise ValueError("Trop de destinataires en copie cachée.")
        if len(blind) > BLIND_BATCH_SIZE:
            visible = data.pop("to")
            data["messageVersions"] = [
                {"to": visible, "bcc": blind[start:start+BLIND_BATCH_SIZE]}
                for start in range(0, len(blind), BLIND_BATCH_SIZE)
            ]
        elif blind:
            data["bcc"] = blind
    if idempotency_key:
        data["headers"] = {"IdempotencyKey": idempotency_key}
    if attachment_content is not None:
        filename, content = attachment_content
        data["attachment"] = [{"name": filename, "content": base64.b64encode(content).decode("ascii")}]

    # 📎 Pièces jointes
    if attachments:
        files = []
        for path in attachments:
            try:
                with open(path, "rb") as f:
                    b64 = base64.b64encode(f.read()).decode()
                    files.append({
                        "content": b64,
                        "name": os.path.basename(path)
                    })
            except Exception as e:
                print(f"⚠️ Erreur ajout pièce jointe {path}: {e}")
        if files:
            data.setdefault("attachment", []).extend(files)

    try:
        r = requests.post(url, headers=headers, json=data, timeout=15)
        if not private:
            print("📦 Réponse Brevo mail:", r.text)

        if not r.ok:
            if idempotency_key and (r.status_code >= 500 or r.status_code == 408):
                raise MailOutcomeUnknown()
            print(f"⚠️ Erreur envoi mail ({r.status_code})" if private else f"⚠️ Erreur envoi mail ({r.status_code}): {r.text}")
            return False

        resp = r.json()
        message_id = resp.get("messageId") or (resp.get("messageIds") or [None])[0]
        if idempotency_key and not message_id:
            raise MailOutcomeUnknown()
        if idempotency_key and resp.get("messageIds"):
            message_id = ", ".join(resp["messageIds"])
        if not private:
            print(f"✅ Mail envoyé via Brevo à {to_list} — ID: {message_id}")
        return message_id

    except Exception as e:
        if idempotency_key:
            raise MailOutcomeUnknown() from e
        print("Échec de l’envoi privé." if private else f"❌ Erreur envoi mail via Brevo: {e}")
        return False


# =====================================================
# 📱 ENVOI DE SMS AVEC BREVO (VERSION 2025 FINALE)
# =====================================================
def send_sms_brevo(phone_number, message):
    api_key = BREVO_KEY
    print("🟡 DEBUG — Début send_sms_brevo()")
    print("🟡 DEBUG — Numéro :", phone_number)
    print("🟡 DEBUG — Clé Brevo détectée :", "OUI" if api_key else "NON")

    if not api_key:
        print("❌ BREVO_API_KEY manquant.")
        return False

    configuration = sib_api_v3_sdk.Configuration()
    configuration.api_key['api-key'] = api_key
    api_instance = sib_api_v3_sdk.TransactionalSMSApi(sib_api_v3_sdk.ApiClient(configuration))
    sender = "INTACADEMY"  # 11 caractères max, pas d’espace

    # ✅ Ajout du paramètre unicode_enabled=True
    sms = sib_api_v3_sdk.SendTransacSms(
        sender=sender,
        recipient=phone_number,
        content=message,
        type="transactional",
        unicode_enabled=True
    )

    try:
        response = api_instance.send_transac_sms(sms)
        print("📦 Réponse Brevo SMS complète:", response)

        sms_id = getattr(response, "messageId", None) or getattr(response, "message_id", None)
        print(f"✅ SMS envoyé à {phone_number} — ID: {sms_id}")

        return sms_id

    except ApiException as e:
        print(f"❌ Erreur API Brevo : {e}")
        return False
    except Exception as e:
        print(f"❌ Erreur inattendue SMS : {e}")
        return False


# =====================================================
# 🔢 Numérotation de dossier
# =====================================================
def dossier_number(now=None, counter=1, year=ADMISSION_YEAR, series="BTS"):
    now = now or datetime.now()
    return f"{year}{series}{now.strftime('%d')}{now.strftime('%m')}{counter:04d}"

# =====================================================
# 🔐 Génération et signature de token
# =====================================================
def new_token():
    return secrets.token_urlsafe(32)

def sign_token(value: str) -> str:
    secret = os.getenv("SECRET_KEY", "dev-secret")
    return hmac.new(secret.encode(), value.encode(), hashlib.sha256).hexdigest()

def make_signed_link(path: str, token: str) -> str:
    sig = sign_token(token)
    base = os.getenv("BASE_URL", "https://inscriptionsbts.onrender.com").rstrip("/")
    return f"{base}{path}?token={token}&sig={sig}"

# =====================================================
# 📘 NOMS COMPLETS DES BTS (mapping local pour éviter boucle d'import)
# =====================================================
BTS_LABELS = {
    "MCO": "BTS MANAGEMENT COMMERCIAL OPÉRATIONNEL (MCO)",
    "MOS": "BTS MANAGEMENT OPÉRATIONNEL DE LA SÉCURITÉ (MOS)",
    "PI": "BTS PROFESSIONS IMMOBILIÈRES (PI)",
    "NDRC": "BTS NÉGOCIATION ET DIGITALISATION DE LA RELATION CLIENT (NDRC)",
    "CG": "BTS COMPTABILITÉ ET GESTION (CG)",
    "CI": "BTS COMMERCE INTERNATIONAL (CI)"
}


# =====================================================
# ✉️ Envoi d’e-mail via Gmail SMTP (indépendant de Brevo)
# =====================================================
def send_mail_gmail(to, subject, html):
    try:
        mail_from = os.getenv("MAIL_FROM")
        mail_pass = os.getenv("MAIL_PASS")

        html = brand_existing_email(subject, html)
        msg = MIMEMultipart("alternative")
        msg["From"] = mail_from
        msg["To"] = to
        msg["Subject"] = subject

        msg.attach(MIMEText(email_plain_text(html), "plain", "utf-8"))
        msg.attach(MIMEText(html, "html", "utf-8"))

        server = smtplib.SMTP("smtp.gmail.com", 587)
        server.starttls()
        server.login(mail_from, mail_pass)
        server.send_message(msg)
        server.quit()

        print(f"📨 Mail envoyé via Gmail à {to}")
        return True

    except Exception as e:
        print("❌ Erreur Gmail SMTP:", e)
        return False

def candidate_dossier_url(slug):
    base = os.getenv('BASE_URL', DEFAULT_BASE).rstrip('/')
    return (base + '/espace/' + quote(slug, safe='') + '?vue=candidature' if slug else
            base + '/espace/mon-dossier')


def get_mail_context(row, lien_espace=None, lien_confirmation=None):
    """
    Retourne un dictionnaire standard, SANS importer app.py.
    Le vrai nom du BTS sera ajouté dans app.py juste après l'appel.
    """

    slug = row.get("slug_public")
    if not lien_espace:
        lien_espace = candidate_dossier_url(slug)

    # 👉 On ne mappe PAS ici (sinon boucle d’import)
    bts_code = (row.get("bts") or "").strip().upper()

    return {
        "rentree_annee": candidate_year(row),
        "program_code": bts_code,
        "prenom": row.get("prenom", ""),
        "form_nom": row.get("nom", ""),
        "form_prenom": row.get("prenom", ""),
        "form_email": row.get("email", ""),
        "form_tel": row.get("tel", ""),
        "numero_dossier": row.get("numero_dossier", ""),
        "form_mode_label": row.get("mode", ""),
        "bts_label": BTS_LABELS.get(bts_code, program_name(bts_code)),
        "lien_espace": lien_espace,
        "lien_candidat": candidate_dossier_url(slug),
        "lien_confirmation": lien_confirmation or "",
    }
