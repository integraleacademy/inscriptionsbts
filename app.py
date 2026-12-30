from person_names import person_name
from contextlib import closing, contextmanager

import os, sqlite3, json, uuid, shutil
import fcntl
import tempfile
from datetime import datetime, timedelta, timezone
from training_programs import BACHELOR_DMS, BTS_LABELS as BTS_PROGRAMS, SECURITY, catalog, is_professional_title, program_name
from admission_options import DISCOVERY_SOURCES, PROFILE_GROUPS, discovery_source, profile_fields
from security_intake import age_on, dossier_fields as security_identity_fields, today as paris_today
import mos_aps
from place_search import register_place_search
from candidate_access import (
    ensure_student_login_activity, get_authenticated_student, register_candidate_access, student_access_status,
)
from candidate_messages import register_candidate_messages, _equal as same_csrf_token
from candidate_photos import photo_response, register_candidate_photos
from formation_intake import admission_titles, open_title_promotions, ensure_schema as ensure_formation_schema, register_formation_intake
from branded_email import brand_existing_email, brevo_alert_html
from mail_catalogue import register_mail_catalogue
from school_email import BTS_ADVISER
from admission_journey import admission_journey
from admission_commissions import register_commissions
from brochure_prospects import ensure_schema as ensure_brochure_schema, paris_stamp
from bts_brochures import register_brochures
from candidate_email_history import email_preview, history as candidate_email_history
from email_archive import archived_body, preview_html
from candidate_csv_import import register_candidate_import
from candidate_creation import register_candidate_creation
from bts_applications import duplicate_options, group_duplicate, record_application
from candidate_project import project_context, register_candidate_project
from candidate_pdf import application_pdf
from opco_contracts import directory_contracts
from candidate_statuses import annotate_candidate_statuses, EMPLOYMENT_STATUS
from candidate_workflows import register_candidate_workflows
from candidate_cnaps import collection_sent_dates, register_candidate_cnaps
from candidate_calendly import register_candidate_calendly
from candidate_documents import DOC_FIELDS, document_name, load_verif_docs, register_candidate_documents, document_preview_response
from london_mobility import has_mobility_archive, london_context, register_london_mobility
from student_cards import register_student_cards, student_card_dates
from student_card_copies import register_signed_cards, signed_card_schema
from student_documents import register_student_documents
from student_wallet import wallet_schema
from student_wallet_admin import register_wallet_settings
from student_preview import register_student_preview
from trainer_access import register_trainer_access
from apple_campus import register_apple_campus
from company_portal import register_company_portal
from daily_login import register_daily_login
from promotions import register_promotions, ensure_promotions_schema, get_candidate_promotion, list_promotions
from planning import register_planning
from planning_portal import register_planning_portal, get_portal_today
from planning_sync import register_planning_sync
from trainer_availability import register_trainer_availability
from trainer_admin_planning import register_admin_trainer_planning
from legacy_links import snapshot_legacy_links, verify_legacy_link
from campaign import (ADMISSION_YEAR, OPENS_AT, OPENING_LABEL, BACHELOR_OPENING_LABEL, BACHELOR_OPENS_AT, BACHELOR_PERIOD,
                      BACHELOR_YEAR, bachelor_is_open, campaign_is_open, candidate_year)
from flask import Flask, g, has_app_context, render_template, request, redirect, url_for, send_file, session, abort, jsonify, flash
from werkzeug.utils import secure_filename
from utils import send_mail, send_sms_brevo, new_token, sign_token, make_signed_link
from dotenv import load_dotenv
from parcoursup import bp_parcoursup
from sms_templates import sms_text
from mail_templates import mail_html
from utils import candidate_dossier_url, get_mail_context
from utils import BTS_LABELS


# ============================
# 🔒 STARTUP INTEGRITY CHECK – STRICT (Parcoursup inclus)
# ============================
import os, re, sys, json, glob

def _read(p):
    try:
        with open(p, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return None

def run_startup_integrity_checks():
    print("\n================= 🔎 INTÉGRITÉ PROJET – DÉMARRAGE STRICT =================")
    if os.getenv("INTEGRITY_CHECK", "1") == "0":
        print("⚠️  INTEGRITY_CHECK=0 → contrôle désactivé (non recommandé en prod).")
        return

    # --- 1) FICHIERS CRITIQUES À PRÉSENCE OBLIGATOIRE ---
    DATA_DIR = os.getenv("DATA_DIR", "/data")
    required_files = [
        # Python
        "app.py",
        "parcoursup.py",
        "mail_templates.py",
        "sms_templates.py",
        # Templates & statiques
        "templates/index.html",
        "templates/admin.html",
        "templates/parcoursup.html",
        "templates/email_base.html",
        "static/js/main_front.js",
        "static/js/main_admin.js",
        "static/js/application-2027.js",
        "static/js/admission-validation.js",
        "static/js/place-autocomplete.js",
        "static/js/bts-management.js",
        "static/js/workspace-shell.js",
        "static/css/bts-experience.css",
        "templates/candidate_sheet.html",
        "admission_options.py",
        "place_search.py",
        "candidate_access.py",
        "candidate_messages.py",
        "message_assistant.py",
        "templates/_message_tools.html",
        "static/js/message-assistant.js",
        "static/css/message-assistant.css",
        "candidate_documents.py",
        "candidate_photos.py",
        "candidate_creation.py",
        "candidate_project.py",
        "templates/_candidate_project_fields.html",
        "candidate_statuses.py",
        "templates/candidate_create.html",
        "static/css/candidate-create.css",
        "static/js/candidate-create.js",
        "student_cards.py",
        "student_card_copies.py",
        "assets/student_cards/carte_etudiante_original.pdf",
        "assets/student_cards/integrale_academy_official.png",
        "templates/_candidate_student_card.html",
        "templates/student_card_error.html",
        "certificates.py",
        "assets/certificates/manifest.json",
        "assets/certificates/models.pdf",
        "assets/certificates/fonts/LiberationSans-Regular.ttf",
        "assets/certificates/fonts/LiberationSans-Bold.ttf",
        "assets/certificates/fonts/LiberationSans-Italic.ttf",
        "static/js/candidate-photo.js",
        "static/css/candidate-editor.css",
        "candidate_workflows.py",
        "opco_contracts.py",
        "opco_convergence.py",
        "akto_portal.py",
        "akto_sync.py",
        "akto_convergence.py",
        "templates/_akto_settings.html",
        "opco_sync.py",
        "contract_display.py",
        "wedof_contract_data.py",
        "templates/_wedof_contracts_panel.html",
        "templates/_wedof_contracts_list.html",
        "templates/_opco_empty.html",
        "static/js/wedof-contracts.js",
        "templates/_opco_settings.html",
        "static/css/wedof-contracts.css",
        "trainer_access.py",
        "teaching.py",
        "teaching_reminders.py",
        "gradebook.py",
        "trainer_reports.py",
        "templates/trainer_reports.html",
        "static/js/trainer-reports.js",
        "static/css/trainer-reports.css",
        "grade_averages.py",
        "report_appreciations.py",
        "report_cards.py",
        "report_cards_pdf.py",
        "templates/admin_reports.html",
        "static/js/admin-reports.js",
        "static/css/admin-reports.css",
        "student_workspace.py",
        "student_documents.py",
        "templates/student_documents.html",
        "static/css/student-documents.css",
        "static/js/student-documents.js",
        "absence_reasons.py",
        "templates/_student_portal_nav.html",
        "templates/student_home.html",
        "templates/student_absences.html",
        "templates/student_absence_detail.html",
        "templates/student_absence_bulk.html",
        "templates/_absence_periods.html",
        "templates/_absence_form_fields.html",
        "templates/_absence_evidence.html",
        "templates/student_company.html",
        "templates/admin_absence_requests.html",
        "templates/admin_absence_review.html",
        "static/css/student-workspace.css",
        "static/js/student-workspace.js",
        "curriculum_topics.py",
        "templates/gradebook.html",
        "static/js/gradebook.js",
        "static/js/student-login.js",
        "static/css/gradebook.css",
        "static/css/trainer-portal.css",
        "templates/teaching_course.html",
        "templates/teaching_index.html",
        "static/js/teaching.js",
        "static/css/teaching.css",
        "company_portal.py",
        "company_registry.py",
        "reference_data/company_nomenclatures.json",
        "static/js/company-registry.js",
        "static/js/company-admin.js",
        "static/css/company-admin.css",
        "static/admissions/company-space-illustration.webp",
        "static/admissions/daily/company-space-illustration.webp",
        "templates/_bts_contact.html",
        "static/css/bts-contact.css",
        "templates/enrollment_access_preview.html",
        "static/js/enrollment-access.js",
        "templates/company_auth.html",
        "templates/company_admin.html",
        "templates/company_create.html",
        "templates/_company_admin_ui.html",
        "templates/_company_profile_overview.html",
        "templates/_company_profile_registry.html",
        "templates/_company_profile_students.html",
        "templates/_company_profile_access.html",
        "templates/company_detail.html",
        "templates/company_dashboard.html",
        "templates/company_attendance.html",
        "templates/_company_fields.html",
        "templates/_company_attendance_table.html",
        "static/css/company-space.css",
        "templates/trainer_admin.html",
        "templates/trainer_login.html",
        "templates/trainer_password.html",
        "templates/trainer_forgot_password.html",
        "templates/trainer_dashboard.html",
        "static/css/trainer-space.css",
        "static/js/trainer-space.js",
        "daily_login.py",
        "promotions.py",
        "planning.py",
        "subject_catalog.py",
        "planning_holidays.py",
        "planning_portal.py",
        "planning_sync.py",
        "trainer_availability.py",
        "trainer_workload.py",
        "trainer_admin_planning.py",
        "trainer_notifications.py",
        "templates/email_trainer_availability.html",
        "templates/_trainer_admin_planning.html",
        "templates/_trainer_admin_availability.html",
        "templates/_trainer_portal_nav.html",
        "static/css/trainer-admin-planning.css",
        "static/js/trainer-admin-planning.js",
        "static/css/academy-vibrant.css",
        "templates/trainer_availability.html",
        "templates/trainer_detail.html",
        "templates/trainer_access_preview.html",
        "static/css/trainer-availability.css",
        "static/js/trainer-availability.js",
        "static/css/trainer-workload.css",
        "static/js/trainer-workload.js",
        "static/css/planning-sync.css",
        "static/js/planning-sync.js",
        "templates/portal_planning.html",
        "templates/_portal_today.html",
        "templates/_portal_course.html",
        "static/css/portal-planning.css",
        "static/js/portal-planning.js",
        "planning_pdf.py",
        "branded_email.py",
        "templates/planning_admin.html",
        "templates/planning_subjects.html",
        "templates/planning_rooms.html",
        "static/css/planning-catalog.css",
        "static/js/planning-catalog.js",
        "static/js/subject-catalog.js",
        "static/css/subject-catalog.css",
        "static/css/planning.css",
        "static/js/planning.js",
        "templates/promotions_admin.html",
        "static/css/academy-neutral.css",
        "static/css/daily-login.css",
        "static/css/promotions.css",
        "static/js/promotions.js",
        "static/js/candidate-promotion.js",
        "templates/document_preview.html",
        "legacy_links.py",
        "templates/candidate_login.html",
        "templates/candidate_verify.html",
        "templates/student_password.html",
        "templates/student_forgot_password.html",
        "templates/student_reset_password.html",
        "static/css/public-refinement.css",
        "static/css/candidate-refinement.css",
        "static/css/candidate-access.css",
        "static/js/admission-celebration.js",
        "static/js/candidate-refinement.js",
        "static/admissions/countries-fr.json",
        "static/css/styles.css",
        "static/logo-integrale.png",
        "static/academy-official-logo.png",
    ]
    required_files.extend(f"static/admissions/daily/{role}-{day}.webp"
                          for role in ("student", "trainer")
                          for day in ("mon", "tue", "wed", "thu", "fri", "sat", "sun"))
    missing = [p for p in required_files if not os.path.exists(p)]
    if not os.path.exists(DATA_DIR):
        missing.append(DATA_DIR + "/ (répertoire)")
    if missing:
        print("❌ Fichiers/répertoires manquants :")
        for m in missing: print("   •", m)
        sys.exit(1)
    print("✅ Fichiers critiques présents.")

    # --- 2) ENV REQUISES ---
    env_required = {
        "BREVO_API_KEY": os.getenv("BREVO_API_KEY"),
        "SENDER_EMAIL": os.getenv("SENDER_EMAIL", "ecole@integraleacademy.com"),
        "BASE_URL": os.getenv("BASE_URL", "https://inscriptionsbts.onrender.com"),
    }
    if not env_required["BREVO_API_KEY"]:
        print("❌ BREVO_API_KEY manquant (requis pour mails/SMS).")
        sys.exit(1)
    print(f"✅ Env OK (SENDER_EMAIL={env_required['SENDER_EMAIL']}, BASE_URL={env_required['BASE_URL']})")

    # --- 3) ROUTES FLASK DÉFINIES (tous .py) ---
    py_sources = {}
    for p in ["app.py", "parcoursup.py", "mail_templates.py", "sms_templates.py", "place_search.py", "candidate_access.py", "candidate_messages.py", "candidate_documents.py", "candidate_photos.py", "candidate_creation.py", "candidate_workflows.py", "trainer_access.py", "company_portal.py", "promotions.py", "planning.py", "planning_portal.py", "planning_sync.py", "trainer_availability.py", "trainer_workload.py", "trainer_admin_planning.py", "teaching.py", "teaching_reminders.py", "gradebook.py", "student_workspace.py", "student_documents.py"]:
        py_sources[p] = _read(p)

    route_regex = re.compile(r"""@(?:app|bp_[a-zA-Z0-9_]+)\.(?:route|get|post|put|delete)\(\s*['"]([^'"]+)['"]""")
    defined_routes = set()
    for name, src in py_sources.items():
        if not src: continue
        for r in route_regex.findall(src):
            # Normalise: on retire la partie paramétrée (ex: /admin/delete/<id> -> /admin/delete/)
            r_norm = re.sub(r"<[^>]+>", "", r)
            if not r_norm.endswith("/") and "/" in r and "<" in r:
                r_norm += "/"  # facilite les comparaisons par préfixe
            defined_routes.add(r_norm)

    # --- 4) ROUTES PARCOURSUP INDISPENSABLES ---
    required_parcoursup = [
        "/parcoursup",
        "/parcoursup/import",
        "/parcoursup/check",
        "/parcoursup/delete/",      # avec <cid>
        "/parcoursup/check-sms",
        "/parcoursup/logs/",        # avec <cid>
        "/brevo-sms-webhook",
        "/brevo-mail-webhook",
    ]
    missing_routes = []
    for need in required_parcoursup:
        ok = any(
            need == r or need.startswith(r) or r.startswith(need)
            for r in defined_routes
        )
        if not ok: missing_routes.append(need)
    if missing_routes:
        print("❌ Routes Parcoursup manquantes côté Flask :")
        for r in missing_routes: print("   •", r)
        sys.exit(1)
    print("✅ Routes Parcoursup détectées.")

    # --- 5) FETCH() DANS JS DOIVENT EXISTER EN ROUTES PYTHON ---
    js_fetch_targets = set()
    fetch_regex = re.compile(r"""fetch\(\s*['"](/[^'"]+)['"]""")
    for js_path in ["static/js/main_front.js", "static/js/main_admin.js", "static/js/application-2027.js", "static/js/bts-management.js", "static/js/place-autocomplete.js"]:
        js = _read(js_path) or ""
        for u in fetch_regex.findall(js):
            # on ignore les querystrings et paramètres dynamiques
            u_clean = u.split("?")[0]
            js_fetch_targets.add(u_clean)

    # Construire une version "prefix-friendly" des routes
    def _matches_defined(u):
        # exemple: /admin/delete/123 doit matcher /admin/delete/
        for r in defined_routes:
            if u == r:
                return True
            # si la route définie est paramétrée, on a ajouté un trailing "/" plus haut
            if r.endswith("/") and u.startswith(r):
                return True
        return False

    bad = [u for u in js_fetch_targets if not _matches_defined(u)]
    if bad:
        print("❌ Des endpoints sont appelés en JS mais non définis en Python :")
        for b in sorted(bad): print("   •", b)
        sys.exit(1)
    print(f"✅ {len(js_fetch_targets)} endpoints JS → tous présents côté Flask.")

    # --- 6) TEMPLATE MAIL DE BASE DOIT AVOIR LES PLACEHOLDERS ---
    base_html_path = os.path.join(os.getcwd(), "templates", "email_base.html")
    base_mail = _read(base_html_path) or ""
    print(f"📂 Vérification email_base.html → {base_html_path}")

    # Autorise aussi {{ email_content | safe }}
    if ("{{ email_title" not in base_mail) or ("{{ email_content" not in base_mail):
        print("❌ templates/email_base.html doit contenir {{ email_title }} et {{ email_content }}.")
        sys.exit(1)
    if "logo_url" not in base_mail:
        print("⚠️  (recommandé) Utiliser {{ logo_url }} dans email_base.html pour l’image.")
    print("✅ email_base.html OK.")


    print("🎉 INTÉGRITÉ OK – Démarrage de l’application.\n")

# 👉 Appelle le contrôle immédiatement au démarrage :

# 🩵 Signal de vie immédiat pour Render
print("🚀 Lancement Flask en cours… (Render healthcheck OK)")
import sys; sys.stdout.flush()

run_startup_integrity_checks()
# ============================ FIN AUTO-CHECK ============================



load_dotenv()

# =====================================================
# 📎 GESTION DES PIÈCES JUSTIFICATIVES
# =====================================================

# 📦 Préfixes utilisés pour nommer les fichiers de manière déterministe
FILE_PREFIX = {
    "ci": "CI",
    "photo": "Photo",
    "carte_vitale": "CarteVitale",
    "cv": "CV",
    "lm": "LettreMotivation",
    "dms_diplome": "DiplomeCertification",
    "dms_experience": "ExperienceSecuritePrivee",
    "autre": "Complement",
}



def get_candidat(conn, cid):
    """Récupère un candidat complet par ID."""
    cur = conn.cursor()
    cur.execute("SELECT * FROM candidats WHERE id=?", (cid,))
    row = cur.fetchone()
    return dict(row) if row else None

def parse_list(v):
    """Convertit le JSON stocké des fichiers en vraie liste Python."""
    try:
        data = json.loads(v or "[]")
        if isinstance(data, list):
            return data
        return []
    except Exception:
        return []

app = Flask(__name__)
app.jinja_env.globals.update(bachelor_is_open=bachelor_is_open, bachelor_opening=BACHELOR_OPENING_LABEL,
                             bachelor_period=BACHELOR_PERIOD, bachelor_code=BACHELOR_DMS)
# 🔒 Limite maximale pour les uploads (50 Mo)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024

# 🛑 Erreur fichiers trop lourds (413)
@app.errorhandler(413)
def too_large(e):
    return (
        render_template(
            "error_upload.html",
            message="Le fichier que vous essayez d’envoyer est trop volumineux (maximum 8 Mo par fichier)."
        ),
        413
    )
     
app.secret_key = os.getenv("SECRET_KEY", "change-me")
# 🔐 Protection du module Parcoursup (toutes les routes /parcoursup)
@bp_parcoursup.before_request
def protect_parcoursup_routes():
    if not session.get("admin_ok"):
        return redirect(url_for("login"))

# 🔧 Rendre la fonction now() accessible dans les templates Jinja
@app.context_processor
def inject_now():
    return {'now': datetime.utcnow, 'server_now': datetime.utcnow().isoformat() + 'Z', 'admission_year': ADMISSION_YEAR, 'opening_iso': OPENS_AT.isoformat(), 'opening_label': OPENING_LABEL, 'candidate_year': candidate_year, 'selected_year': request.args.get('rentree', str(ADMISSION_YEAR)), 'profile_groups': PROFILE_GROUPS, 'discovery_sources': DISCOVERY_SOURCES}

# 🕓 Filtre Jinja pour convertir une chaîne ISO en datetime
from datetime import datetime

@app.template_filter("to_datetime")
def to_datetime(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except Exception:
        try:
            return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
        except Exception:
            return datetime.utcnow()

if "parcoursup" not in app.blueprints:
    app.register_blueprint(bp_parcoursup)
else:
    print("⚠️ Blueprint 'parcoursup' déjà enregistré — enregistrement ignoré.")


# =====================================================
# 🔤 Filtres Jinja pour affichage PDF
# =====================================================

@app.template_filter('modeemo')
def modeemo(value):
    if not value:
        return ""
    return "🏫 Présentiel" if value.lower() == "presentiel" else "💻 Distanciel"

@app.template_filter('btsfull')
def btsfull(value):
    if value == "MOS": return "BTS Management Opérationnel de la Sécurité (MOS)"
    if value == "MCO": return "BTS Management Commercial Opérationnel (MCO)"
    if value == "PI": return "BTS Professions Immobilières (PI)"
    if value == "CI": return "BTS Commerce International (CI)"
    if value == "NDRC": return "BTS Négociation et Digitalisation de la Relation Client (NDRC)"
    if value == "CG": return "BTS Comptabilité et Gestion (CG)"
    return program_name(value)

@app.template_filter('bacdisp')
def bacdisp(value):
    if not value: return ""
    if "prévu" in value.lower(): return value
    if "oui" in value.lower(): return "Oui"
    if "non" in value.lower(): return "Non"
    return value

@app.template_filter('nirsp')
def nirsp(value):
    if not value: return ""
    value = value.replace(" ", "")
    return " ".join([value[i:i+2] for i in range(0, len(value), 2)]).strip()

@app.template_filter('dmy')
def dmy(value):
    try:
        from datetime import datetime
        return datetime.fromisoformat(value).strftime("%d/%m/%Y")
    except Exception:
        return value



# =====================================================
# 🎨 Filtres d'affichage Jinja unifiés
# =====================================================
import unicodedata

def _normalize(s: str) -> str:
    if not s: return ""
    return ''.join(c for c in unicodedata.normalize('NFD', s) if unicodedata.category(c) != 'Mn')

def _fmt_date_dmy(s: str) -> str:
    if not s: return ""
    try:
        if "T" in s or ":" in s:
            dt = datetime.fromisoformat(s.replace("Z",""))
            return dt.strftime("%d/%m/%Y")
        return datetime.strptime(s, "%Y-%m-%d").strftime("%d/%m/%Y")
    except Exception:
        return s

def _nir_spaced(nir: str) -> str:
    """Formate le NIR en groupes exacts ex: 1 93 09 74 256 233 79"""
    if not nir:
        return ""
    raw = (nir or "").strip().upper().replace(" ", "")
    groups, cuts, i = [], [1,2,2,2,3,3,2], 0
    for c in cuts:
        groups.append(raw[i:i+c])
        i += c
        if i >= len(raw):
            break
    return " ".join([g for g in groups if g])

def _bts_full(code: str) -> str:
    code = (code or "").strip().upper()
    return BTS_LABELS.get(code, program_name(code))

def _mode_emoji(mode: str) -> str:
    m = _normalize((mode or "").strip().lower())
    if "pres" in m: return "🏫 Présentiel"
    if "dist" in m: return "💻 Distanciel"
    return mode or ""

def _bac_status_display(v: str) -> str:
    s = _normalize((v or "").strip().lower())
    if s in {"oui","yes","true","1"}: return "Oui"
    if s in {"non","no","false","0"}: return "Non"
    if "prev" in s: return v
    return (v or "").strip() or "—"

# 🔗 Enregistrement global
app.jinja_env.filters["dmy"]      = _fmt_date_dmy
app.jinja_env.filters["paris_stamp"] = paris_stamp
app.jinja_env.filters["nirsp"]    = _nir_spaced
app.jinja_env.filters["btsfull"]  = _bts_full
app.jinja_env.filters["modeemo"]  = _mode_emoji
app.jinja_env.filters["bacdisp"]  = _bac_status_display



# =====================================================
# 💾 CONFIGURATION DU STOCKAGE PERSISTANT (Render)
# =====================================================

# 📁 Dossier persistant (base de données et PDF)
DATA_DIR = os.getenv("DATA_DIR", "/data")
os.makedirs(DATA_DIR, exist_ok=True)

# 📦 Base SQLite stockée sur le disque Render
DB_PATH = os.path.join(DATA_DIR, "app.db")

# 📂 Dossier des fichiers uploadés
# ⚠️ Pour qu’ils soient persistants aussi, on les place dans /data/uploads
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)


ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD")  # optional

STATUTS = [
    ("preinscription", "Candidature à étudier", "gray"),
    ("validee", "Candidature validée", "blue"),
    ("confirmee", "Inscription confirmée", "gold"),
    ("reconf_en_cours", "Reconfirmation en cours", "orange"),
    ("reconfirmee", "Présence reconfirmée", "green"),
    ("annulee", "Candidature annulée", "red"),
    ("docs_non_conformes", "Docs non conformes", "black"),
]

def db():
    path = getattr(g, "campus_test_db", DB_PATH) if has_app_context() else DB_PATH
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def normalize_nir(nir: str) -> str:
    """Nettoie le NIR sans modifier sa structure (garde 2A/2B pour l'affichage)."""
    if not nir:
        return ""
    return nir.strip().upper().replace(" ", "")

def normalize_candidate_names(values):
    """Persist the same readable identity formatting as the application form."""
    for key in ("nom", "prenom", "resp_nom", "resp_prenom"):
        if key in values:
            clean = " ".join(str(values.get(key) or "").split())
            values[key] = clean.upper() if key.endswith("nom") and not key.endswith("prenom") else clean.title()
    return values

def validate_nir(nir_raw, date_naissance_str, sexe_str):
    """Valide le NIR (clé + cohérence date + sexe). 
    Conserve 2A/2B dans la valeur stockée, mais effectue la vérification avec conversion temporaire."""
    if not nir_raw:
        return False, "Numéro de sécurité sociale manquant."

    nir_clean = normalize_nir(nir_raw)

    # 🔁 copie temporaire pour le calcul (convertit juste pour la vérif)
    if not re.fullmatch(r"[0-9]{5}(?:[0-9]{2}|2[AB])[0-9]{8}", nir_clean):
        return False, "Le numéro doit comporter 15 caractères ; 2A et 2B sont autorisés pour la Corse."
    nir_calc = nir_clean.replace("2A", "19").replace("2B", "18")
    digits = "".join(ch for ch in nir_calc if ch.isdigit())

    if len(digits) != 15:
        return False, "Le numéro de sécurité sociale doit comporter 15 caractères (chiffres ou A/B)."

    # ✅ Vérification de la clé de contrôle
    try:
        corps, cle = digits[:13], int(digits[13:15])
        calc = 97 - (int(corps) % 97)
        if calc != cle:
            return False, "Le numéro et sa clé de contrôle ne correspondent pas. Vérifiez les 15 caractères sur votre attestation de droits : l’erreur peut se trouver n’importe où dans le numéro, pas seulement dans les deux derniers chiffres."
    except Exception:
        return False, "Format du NIR invalide."

    # ✅ Cohérence date
    if date_naissance_str:
        try:
            annee = int(date_naissance_str[:4])
            mois = int(date_naissance_str[5:7])
            yy_expected = str(annee)[-2:]
            mm_expected = f"{mois:02d}"
            yy, mm = digits[1:3], digits[3:5]

            if yy != yy_expected:
                return False, f"L'année ({yy}) ne correspond pas à la date ({yy_expected})."

            if mm.isdigit() and 1 <= int(mm) <= 12 and mm != mm_expected:
                return False, f"Le mois ({mm}) ne correspond pas au mois de naissance ({mm_expected})."
        except Exception:
            return False, "Date de naissance invalide."

    # ✅ Cohérence sexe
    try:
        s = int(digits[0])
        sexe_str = (sexe_str or "").lower()
        if (sexe_str.startswith("h") and s != 1) or (sexe_str.startswith("f") and s != 2):
            return False, "Le sexe indiqué ne correspond pas au NIR."
    except Exception:
        return False, "Format du NIR invalide."

    return True, ""




from cyclades_data import schema as ensure_cyclades_schema


def init_db():
    conn = db()
    cur = conn.cursor()
    cur.execute("""
CREATE TABLE IF NOT EXISTS candidats (
    id TEXT PRIMARY KEY,
    numero_dossier TEXT,
    created_at TEXT,
    updated_at TEXT,
    nom TEXT, prenom TEXT, sexe TEXT,
    date_naissance TEXT, ville_naissance TEXT, cp_naissance TEXT,
    pays_naissance TEXT, nationalite TEXT,
    num_secu TEXT, email TEXT, tel TEXT,
    adresse TEXT, cp TEXT, ville TEXT,
    bts TEXT, mode TEXT,
    bac_status TEXT, bac_type TEXT, bac_autre TEXT,
    permis_b INTEGER,
    est_mineur INTEGER,
    resp_nom TEXT, resp_prenom TEXT, resp_email TEXT, resp_tel TEXT,
    mos_parcours TEXT,
    aps_souhaitee INTEGER, aps_session TEXT,
    projet_pourquoi TEXT, projet_objectif TEXT, projet_passions TEXT,
    projet_qualites TEXT, projet_motivation TEXT, projet_recherche TEXT, projet_travail TEXT,
    fichiers_ci TEXT, fichiers_photo TEXT, fichiers_carte_vitale TEXT, fichiers_cv TEXT, fichiers_lm TEXT,
    statut TEXT,
    label_aps INTEGER, label_aut_ok INTEGER, label_cheque_ok INTEGER,
    token_confirm TEXT, token_confirm_exp TEXT,
    token_reconfirm TEXT, token_reconfirm_exp TEXT,
    commentaires TEXT,
    verif_docs TEXT, nouveau_doc INTEGER,
    replace_token TEXT, replace_token_exp TEXT, replace_meta TEXT,
    label_ypareo INTEGER, label_carte_etudiante INTEGER,
    ypareo_id TEXT, ypareo_statut TEXT, ypareo_erreur TEXT,
    ypareo_cursus_id TEXT, ypareo_cursus_statut TEXT,
    ypareo_cursus_erreur TEXT,
    ypareo_id_personne TEXT, ypareo_id_cursus TEXT,
    ypareo_id_dossier TEXT, ypareo_inscriptions TEXT,
    ypareo_af_statut TEXT, ypareo_af_error TEXT,
    ypareo_af_url_affectation TEXT, ypareo_af_id_numerique TEXT,
    ypareo_af_synced_at TEXT,
    ypareo_sync_at TEXT,
    date_validee TEXT, date_confirmee TEXT, date_reconfirmee TEXT,
    slug_public TEXT,
    rentree_annee INTEGER NOT NULL DEFAULT 2026,
    bts_duplicate_of TEXT
);
""")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS logs (
        id TEXT PRIMARY KEY,
        candidat_id TEXT,
        numero_dossier TEXT,
        type TEXT,
        payload TEXT,
        created_at TEXT
    );
    """)
    ensure_cyclades_schema(conn)
    ensure_formation_schema(conn)
    ensure_brochure_schema(conn)
    ensure_student_login_activity(conn)
    wallet_schema(conn)
    signed_card_schema(conn)
    conn.commit()
    conn.close()

def ensure_schema():
    import sqlite3
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute('BEGIN IMMEDIATE')

    # Vérifie les colonnes existantes
    cur.execute("PRAGMA table_info(candidats)")
    cols = [r[1] for r in cur.fetchall()]

    expected_cols = [
        "nationalite", "raison_aps", "diplome_obtenu", "fichiers_autres", "infos_parcours_securite", "discovery_source",
        "dms_niveau", "dms_experience_mois", "fichiers_dms_diplome", "fichiers_dms_experience",
        "projet_qualites", "projet_motivation", "projet_recherche", "projet_travail",
        "verif_docs", "nouveau_doc", "replace_token", "replace_token_exp", "replace_meta",
        "label_ypareo", "label_carte_etudiante",
        "date_validee", "date_confirmee", "date_reconfirmee", "slug_public", "review_started_at",
        "ypareo_id", "ypareo_statut", "ypareo_erreur", "ypareo_cursus_id",
        "ypareo_cursus_statut", "ypareo_cursus_erreur",
        "ypareo_id_personne", "ypareo_id_cursus", "ypareo_id_dossier",
        "ypareo_inscriptions", "ypareo_af_statut", "ypareo_af_error",
        "ypareo_af_url_affectation", "ypareo_af_id_numerique",
        "ypareo_af_synced_at", "ypareo_sync_at"
    ]

    for col in expected_cols:
        if col not in cols:
            print(f"🧱 Ajout automatique de la colonne {col} dans 'candidats'")
            cur.execute(f"ALTER TABLE candidats ADD COLUMN {col} TEXT DEFAULT ''")

    if "email_html" not in {r[1] for r in cur.execute("PRAGMA table_info(logs)")}:
        cur.execute("ALTER TABLE logs ADD COLUMN email_html TEXT")
    # Returning a dossier to analysis starts a new commission cycle, in the same write transaction.
    cur.execute("""CREATE TRIGGER IF NOT EXISTS candidate_review_reopened
        AFTER UPDATE OF statut ON candidats
        WHEN NEW.statut='preinscription' AND OLD.statut IS NOT NEW.statut
        BEGIN UPDATE candidats SET review_started_at=CURRENT_TIMESTAMP WHERE id=NEW.id; END""")
    conn.commit()
    conn.close()

# ✅ Appel après définition
with app.app_context():
    init_db()
    ensure_schema()



import time
import sqlite3

# =====================================================
# 🧾 Vérifie et ajoute les colonnes apprentissage si manquantes
# =====================================================
def ensure_apprentissage_fields():
    conn = db()
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(candidats)")
    cols = [r[1] for r in cur.fetchall()]

    if "entreprise_trouvee" not in cols:
        cur.execute("ALTER TABLE candidats ADD COLUMN entreprise_trouvee TEXT DEFAULT ''")
    if "recherches_commencees" not in cols:
        cur.execute("ALTER TABLE candidats ADD COLUMN recherches_commencees TEXT DEFAULT ''")

    conn.commit()
    conn.close()

# 🔁 Exécuter la vérification au démarrage
with app.app_context():
    ensure_apprentissage_fields()

# =====================================================
# 🎓 Vérifie et ajoute la colonne BACCALAURÉAT si manquante
# =====================================================
def ensure_baccalaureat_field():
    conn = db()
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(candidats)")
    cols = [r[1] for r in cur.fetchall()]
    if "baccalaureat" not in cols:
        cur.execute("ALTER TABLE candidats ADD COLUMN baccalaureat TEXT DEFAULT ''")
        print("🧱 Colonne 'baccalaureat' ajoutée à la table 'candidats'")
    conn.commit()
    conn.close()

with app.app_context():
    ensure_baccalaureat_field()

# =====================================================
# 🧾 Vérifie et ajoute la colonne "cid" dans la table logs si manquante
# =====================================================
def ensure_logs_cid_column():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(logs)")
    cols = [r[1] for r in cur.fetchall()]
    if "cid" not in cols:
        print("🧩 Ajout automatique de la colonne 'cid' dans logs…")
        cur.execute("ALTER TABLE logs ADD COLUMN cid TEXT")
    cur.execute("CREATE INDEX IF NOT EXISTS logs_by_candidate_type ON logs(candidat_id,type)")
    cur.execute("CREATE INDEX IF NOT EXISTS logs_by_legacy_candidate_type ON logs(cid,type)")
    conn.commit()
    conn.close()

with app.app_context():
    ensure_logs_cid_column()


def log_event(candidat, type_, payload_dict, email_html=None):
    cid = candidat["id"] if isinstance(candidat, dict) else candidat
    nd = candidat.get("numero_dossier","") if isinstance(candidat, dict) else ""
    payload = json.dumps(payload_dict, ensure_ascii=False)
    archived_html = preview_html(email_html) if email_html and type_ == "MAIL_ENVOYE" else None
    attempt = 0
    while attempt < 5:
        try:
            conn = db()
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO logs (id, candidat_id, numero_dossier, type, payload, created_at, email_html) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (str(uuid.uuid4()), cid, nd, type_, payload, datetime.now().isoformat(), archived_html)
            )
            conn.commit()
            conn.close()
            return
        except sqlite3.OperationalError as e:
            if "locked" in str(e).lower():
                attempt += 1
                print(f"⚠️ DB verrouillée (tentative {attempt}/5), nouvelle tentative dans 0.3s…")
                time.sleep(0.3)
            else:
                print("❌ Erreur log_event :", e)
                break
        except Exception as e:
            print("❌ Erreur inattendue log_event :", e)
            break


def send_dossier_mail(row, subject, html, kind):
    recipient = row.get('email', '')
    html = brand_existing_email(subject, html)
    provider = send_mail(recipient, subject, html)
    log_event(row, 'MAIL_ENVOYE' if provider else 'MESSAGE_ECHEC',
              dict(type=kind, canal='email', destinataire=recipient, objet=subject,
                   message=archived_body(html), message_id=str(provider or '')), html)


def require_admin():
    return session.get("admin_ok", False)

# =====================================================
# 🕓 Ajout automatique de la colonne "last_relance" dans la table candidats
# =====================================================
def ensure_relance_field():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(candidats)")
    cols = [r[1] for r in cur.fetchall()]
    if "last_relance" not in cols:
        print("🧩 Ajout automatique de la colonne 'last_relance' dans candidats…")
        cur.execute("ALTER TABLE candidats ADD COLUMN last_relance TEXT")
        conn.commit()
    conn.close()

with app.app_context():
    ensure_relance_field()



# =========================
# 🔐 PAGE DE CONNEXION SÉCURISÉE
# =========================
LOGIN_EMAIL = os.getenv("LOGIN_EMAIL", "clement@integraleacademy.com")
LOGIN_PASSWORD = os.getenv("LOGIN_PASSWORD", "Lv15052021@")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if email == LOGIN_EMAIL and password == LOGIN_PASSWORD:
            session["admin_ok"] = True
            flash("Connexion réussie", "success")
            destination = request.args.get("next", "")
            return redirect(destination if destination.startswith("/") and not destination.startswith("//") else url_for("admin"))
        else:
            return render_template("login.html", error="Identifiants incorrects.")

    # si déjà connecté → admin
    if session.get("admin_ok"):
        return redirect(url_for("admin"))
    return render_template("login.html")


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if not ADMIN_PASSWORD:
        return redirect(url_for("admin"))
    if request.method == "POST":
        pwd = request.form.get("password")
        if pwd == ADMIN_PASSWORD:
            session["admin_ok"] = True
            return redirect(url_for("admin"))
        flash("Mot de passe incorrect", "error")
    return render_template("admin_login.html", title="Admin – Connexion")

@app.route("/health")
def health():
    return "ok"

@app.route("/login-pole", methods=["GET", "POST"])
@app.get("/admin/pole-alternance")
def retired_partner_portal():
    session.pop("polealternance", None)
    return "Cet espace partenaire n’est plus disponible.", 410


@contextmanager
def edit_application_drafts():
    path = os.path.join(DATA_DIR, "drafts.json")
    with open(path + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        drafts = []
        if os.path.exists(path):
            with open(path, encoding="utf-8") as source:
                drafts = json.load(source)
        yield drafts
        with tempfile.NamedTemporaryFile("w", dir=DATA_DIR, delete=False, encoding="utf-8") as target:
            try:
                json.dump(drafts, target, indent=2, ensure_ascii=False)
                target.close()
                os.replace(target.name, path)
            finally:
                if os.path.exists(target.name):
                    os.unlink(target.name)


@app.route("/admin/reprendre-plus-tard")
def admin_reprendre_plus_tard():
    # 🔐 Même protection que l’admin
    if not require_admin():
        return redirect("/login")

    DATA_DIR = os.getenv("DATA_DIR", "/data")
    DRAFT_PATH = os.path.join(DATA_DIR, "drafts.json")

    drafts = []
    if os.path.exists(DRAFT_PATH):
        try:
            with open(DRAFT_PATH, "r", encoding="utf-8") as f:
                drafts = json.load(f)
        except:
            drafts = []

    # 📌 Connexion DB pour vérifier les candidats existants
    conn = db()
    cur = conn.cursor()

    rows = []
    for d in drafts:
        form = d.get("full_form", {})

        email = form.get("email", "")

        # 🔍 Vérifie si l'email existe dans la table candidats (= inscrit)
        existing = cur.execute(
            "SELECT 1 FROM candidats WHERE email = ?", (email,)
        ).fetchone()

        deja_inscrit = 1 if existing else 0

        rows.append({
            "id": d.get("id"),
            "nom": form.get("nom", "—"),
            "prenom": form.get("prenom", "—"),
            "email": email,
            "tel": form.get("tel", "—"),
            "bts": form.get("bts", "—"),
            "mode": form.get("mode", ""),
            "updated_at": d.get("timestamp", "—"),
            "resume_link": d.get("resume_link", "#"),
            "deja_inscrit": deja_inscrit   # 👈 Pour afficher ✔️ / ❌
        })

    return render_template("admin_reprendre_plus_tard.html", rows=rows)



@app.route("/admin/reprendre-plus-tard/delete/<token>", methods=["POST"])
def admin_delete_draft(token):
    if not require_admin():
        abort(403)

    with edit_application_drafts() as drafts:
        drafts[:] = [d for d in drafts if d.get("id") != token]
    return jsonify({"ok": True})



# =====================================================
# 🎯 Vérifie et ajoute la colonne "souhaite_accompagnement" si manquante
# =====================================================
def ensure_souhaite_accompagnement_field():
    conn = db()
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(candidats)")
    cols = [r[1] for r in cur.fetchall()]

    if "souhaite_accompagnement" not in cols:
        cur.execute("ALTER TABLE candidats ADD COLUMN souhaite_accompagnement TEXT DEFAULT ''")
        print("🧱 Colonne 'souhaite_accompagnement' ajoutée à la table 'candidats'")

    conn.commit()
    conn.close()


# ---------------- Public: Candidatures ----------------

def admissions_available():
    portal = get_portal_status()
    manual_closed = portal.get("campaign_year") == ADMISSION_YEAR and portal.get("status") == "closed"
    return campaign_is_open() and not manual_closed


def admission_landing():
    portal = get_portal_status()
    with closing(db()) as conn:
        titles = admission_titles(conn)
    page = render_template(
        "admissions_landing.html", title="Candidatures · Intégrale Academy",
        bts_programs=BTS_PROGRAMS, title_offers=titles, admission_open=admissions_available(),
        scheduled=not campaign_is_open(), bachelor_open=bachelor_is_open(),
        bachelor_opening_iso=BACHELOR_OPENS_AT.isoformat(),
        portal_message=portal.get("message", "") if portal.get("campaign_year") == ADMISSION_YEAR else "",
    )
    return page, {"Cache-Control": "no-store"}


@app.route("/")
def index():
    return admission_landing()


from vtc_gateway import bp as vtc_gateway_bp
app.register_blueprint(vtc_gateway_bp)


@app.get("/vtc", strict_slashes=False)
def vtc_offers():
    return render_template("vtc_offers.html", title="Examen pratique VTC · Intégrale Academy")


@app.get("/titres-professionnels")
def title_selection():
    preview = request.args.get("preview") == "1"
    if preview and not require_admin():
        return redirect(url_for("login", next=request.full_path))
    return render_title_journey(code=request.args.get("formation") or None, preview=preview)


@app.route("/candidature")
def candidature():
    preview = require_admin() and request.args.get("preview") == "1"
    if request.args.get("preview") == "1" and not require_admin():
        return redirect(url_for("login", next="/candidature?preview=1"))
    if not admissions_available() and not preview:
        return redirect(url_for("index"))
    return render_template("index.html", title="Choisir ma formation · Intégrale Academy",
                           bts_programs=BTS_PROGRAMS, selected_bts=request.args.get("bts", "").upper(),
                           aps_sessions=mos_aps.available_sessions(ADMISSION_YEAR, paris_today()), aps_price=mos_aps.PRICE,
                           bts_contact=BTS_ADVISER, saved_data=None, preview=preview)


register_place_search(app)
register_candidate_access(app, db, lambda *args, **kwargs: send_mail(*args, copy_admin=False, **kwargs), log_event)
register_candidate_messages(app, db, lambda *args, **kwargs: send_mail(*args, copy_admin=False, **kwargs), lambda *args, **kwargs: send_sms_brevo(*args, **kwargs), log_event)
register_candidate_documents(app, db, lambda: UPLOAD_DIR, require_admin)
register_candidate_project(app, db, require_admin, log_event)
register_candidate_photos(app, db, lambda: UPLOAD_DIR, require_admin, log_event)
register_candidate_creation(app, db, require_admin, normalize_candidate_names, log_event)
register_brochures(app, db, require_admin, lambda *args, **kwargs: send_mail(*args, **kwargs))
register_candidate_import(app, db, require_admin, normalize_candidate_names)
register_student_cards(app, db, lambda: UPLOAD_DIR, require_admin)
register_signed_cards(app, db, require_admin)
register_student_documents(app, db, lambda: UPLOAD_DIR)
register_wallet_settings(app, db, require_admin)
candidate_workflow_response = register_candidate_workflows(
    app, db, lambda *args, **kwargs: send_mail(*args, **kwargs),
    lambda *args, **kwargs: send_sms_brevo(*args, **kwargs), log_event,
    lambda status: campaign_rows(status))
register_candidate_cnaps(app, db, candidate_workflow_response)
register_candidate_calendly(app, db, require_admin)
register_daily_login(app)
register_promotions(app, db, require_admin)
register_trainer_access(app, db, lambda *args, **kwargs: send_mail(*args, copy_admin=False, **kwargs), require_admin, upload_dir=lambda: UPLOAD_DIR)
register_planning(app, db, require_admin)
register_planning_portal(app, db)
register_apple_campus(app, db)
register_company_portal(app, db, lambda *args, **kwargs: send_mail(*args, copy_admin=False, **kwargs), require_admin,
                        upload_dir=lambda: UPLOAD_DIR)
register_trainer_availability(app, db, lambda *args, **kwargs: send_mail(*args, copy_admin=False, **kwargs))
register_admin_trainer_planning(app, db, require_admin)
capture_planning_revision = register_planning_sync(app, db, require_admin)
from cyclades import register_cyclades, sheet_status as cyclades_sheet_status
register_cyclades(app, db, require_admin, DATA_DIR, lambda *args: send_mail(*args, copy_admin=False, private=True))
from akto_sync import register_akto
from akto_convergence import register_akto_convergence
from opco_contracts import register_opco_contracts
register_akto(app, db, require_admin, DATA_DIR)
register_akto_convergence(app, db, require_admin)
register_opco_contracts(app, db, require_admin)
from opco_sync import register_opcos
register_opcos(app, db, require_admin, DATA_DIR)
from apprenticeship import register_apprenticeship
register_apprenticeship(app, db, require_admin)
from teaching import register_teaching
register_teaching(app, db, lambda: UPLOAD_DIR, require_admin)
from student_workspace import register_student_workspace, student_home_summary
register_student_workspace(app, db, lambda: UPLOAD_DIR, require_admin)
import student_hub
student_hub.register_student_hub(app, db)
from student_pwa import register_student_pwa
register_student_pwa(app, db)
from campus_admin import register_campus_admin, sheet_context, enrollment_return_url, ENROLLED
register_campus_admin(app, db, require_admin)
from school_messaging import register_school_messaging
register_mail_catalogue(app, require_admin)
register_school_messaging(app, db, require_admin, lambda *args, **kwargs: send_mail(*args, copy_admin=False, **kwargs), lambda *args: send_sms_brevo(*args))


@app.route("/ouverture.ics")
def opening_calendar():
    if request.args.get("formation") == "bachelor-dms":
        start = BACHELOR_OPENS_AT.astimezone(timezone.utc)
        slug = f"bachelor-dms-{BACHELOR_YEAR}"
        summary = "Ouverture des inscriptions au Bachelor DMS en alternance"
        site = "https://admissions.integraleconnect.com/"
        event_url = site + "bachelor-dms/candidature"
    else:
        start = OPENS_AT
        slug = f"bts-{ADMISSION_YEAR}"
        summary = f"Ouverture des candidatures BTS en alternance et titres professionnels {ADMISSION_YEAR} - Integrale Academy"
        site = event_url = "https://inscriptionsbts.onrender.com/"
    end = start + timedelta(minutes=30)
    content = "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Integrale Academy//Admissions//FR",
        "BEGIN:VEVENT", f"UID:{slug}-opening@integraleacademy.com", f"DTSTAMP:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}",
        f"DTSTART:{start:%Y%m%dT%H%M%SZ}", f"DTEND:{end:%Y%m%dT%H%M%SZ}", f"SUMMARY:{summary}",
        f"DESCRIPTION:Candidatez sur {site}", f"URL:{event_url}", "END:VEVENT", "END:VCALENDAR", ""
    ])
    return content, 200, {"Content-Type": "text/calendar; charset=utf-8", "Content-Disposition": f"attachment; filename=ouverture-{slug}.ics"}


def save_files(field_key: str, cand_id: str, *, written=None):
    """
    Sauvegarde les fichiers du champ `field_key` pour le candidat `cand_id`
    dans un dossier dédié : /uploads/<cand_id>/
    avec un nom clair : <PREFIX>_<cand_id>[_2].ext
    """
    files = request.files.getlist(field_key)
    saved = []
    prefix = FILE_PREFIX.get(field_key, field_key)

    # 📁 Crée un sous-dossier par candidat
    cand_dir = os.path.join(UPLOAD_DIR, cand_id)
    os.makedirs(cand_dir, exist_ok=True)

    idx = 1
    for f in files:
        if not f or not f.filename:
            continue
        _, ext = os.path.splitext(secure_filename(f.filename))
        base = f"{prefix}_{cand_id}{'' if idx == 1 else f'_{idx}'}{ext.lower()}"
        if written is not None:
            # Keep existing uploads intact while the title submission is being committed.
            base = f"{prefix}_{cand_id}_{uuid.uuid4().hex}{ext.lower()}"
        dest = os.path.join(cand_dir, base)
        if written is not None:
            written.append(dest)
        f.save(dest)
        saved.append(dest)
        idx += 1

    return saved

# --- Convertit une valeur Oui/Non en booléen (1 ou 0) ---
def b(v):
    """Convertit les réponses 'Oui', 'True', '1', etc. en 1, sinon 0."""
    if v is None:
        return 0
    s = str(v).strip().lower()
    return 1 if s in ("on", "true", "1", "yes", "oui") else 0

# =====================================================
# 💾 SAUVEGARDE DU BROUILLON ("Reprendre plus tard")
# =====================================================
@app.route("/save_draft", methods=["POST"])
def save_draft():
    if not admissions_available():
        return jsonify(success=False, error=f"Les candidatures ouvriront le {OPENING_LABEL}."), 403
    data = request.get_json(silent=True)
    full_form = data.get("full_form") if isinstance(data, dict) else None
    if isinstance(full_form, dict) and (full_form.get("bts") == BACHELOR_DMS or full_form.get("title_promotion_id") or is_professional_title(full_form.get("bts"))):
        return jsonify(success=False, error="Ouvre le formulaire de la session choisie."), 400
    return save_application_draft(full_form, ADMISSION_YEAR)


def save_application_draft(full_form, year):
    if not isinstance(full_form, dict) or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", str(full_form.get("email", ""))):
        return jsonify(success=False, error="Indique une adresse e-mail valide pour recevoir ton lien de reprise."), 400
    if str(full_form.get("admin_preview", "")) == "1":
        return jsonify(success=False, error="Cet aperçu ne permet pas d’enregistrer un brouillon."), 403
    full_form = normalize_candidate_names(full_form.copy())
    for key in ("csrf", "submission_token"):
        full_form.pop(key, None)
    full_form["rentree_annee"] = year
    token = new_token()
    resume_link = url_for("reprendre_formulaire", token=token, _external=True)
    with edit_application_drafts() as drafts:
        drafts.append({"id": token, "resume_link": resume_link, "full_form": full_form,
                       "timestamp": datetime.now().isoformat()})
    send_mail(full_form["email"], "Reprenez votre candidature – Intégrale Academy",
              mail_html("reprendre_plus_tard", prenom=full_form.get("prenom", ""),
                        bts_label=full_form.get("bts", "BTS"), program_code=full_form.get("bts"), lien_espace=resume_link))
    return jsonify(success=True, link=resume_link)


# =====================================================
# 🔁 ROUTE DE REPRISE DU FORMULAIRE
# =====================================================
@app.route("/reprendre/<token>")
def reprendre_formulaire(token):
    path = os.path.join(DATA_DIR, "drafts.json")
    drafts = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as source:
            drafts = json.load(source)
    draft = next((d for d in drafts if d.get("id") == token), None)
    saved_full_form = (draft or {}).get("full_form", {})
    if saved_full_form.get("bts") == BACHELOR_DMS:
        return render_bachelor_journey(saved_data=saved_full_form)
    if saved_full_form.get("title_promotion_id"):
        if not admissions_available():
            return redirect(url_for("index", _anchor="ouverture-tp"))
        with closing(db()) as conn:
            rows = open_title_promotions(conn, saved_full_form["title_promotion_id"])
        if not rows or (rows[0]["bts"], rows[0]["rentree_annee"]) != (saved_full_form.get("bts"), saved_full_form.get("rentree_annee")):
            flash("La session de ce brouillon n’est plus disponible. Choisis une session ouverte.", "info")
            return redirect(url_for("title_selection"))
        return render_title_journey(rows[0]["bts"], rows[0], saved_data=saved_full_form)
    if is_professional_title(saved_full_form.get("bts")):
        if saved_full_form.get("rentree_annee") != ADMISSION_YEAR:
            return redirect(url_for("title_selection", formation=saved_full_form["bts"]))
        return render_title_journey(code=saved_full_form["bts"], saved_data=saved_full_form)
    if not admissions_available():
        return redirect(url_for("index"))
    if not draft:
        abort(404)
    if saved_full_form.get("rentree_annee") != ADMISSION_YEAR:
        flash("Ce brouillon concerne une ancienne rentrée. Commencez une nouvelle candidature pour septembre 2027.", "info")
        return redirect(url_for("candidature"))

    return render_template("index.html", bts_programs=BTS_PROGRAMS, bts_contact=BTS_ADVISER,
                           aps_sessions=mos_aps.available_sessions(ADMISSION_YEAR, paris_today()), aps_price=mos_aps.PRICE,
                           saved_data=saved_full_form, preview=False)


def validate_application(form, files, *, program_code=None):
    required = ("nom", "prenom", "sexe", "date_naissance", "ville_naissance", "cp_naissance", "pays_naissance", "nationalite", "email", "email_confirm", "tel", "adresse", "cp", "ville", "num_secu", "permis_b", "projet_pourquoi", "projet_objectif", "projet_passions")
    dms_level = None
    if program_code == BACHELOR_DMS:
        dms_level = form.get("dms_niveau")
        if dms_level not in ("5", "4"):
            return "Pour candidater au Bachelor DMS, indique ton diplôme ou ta certification de niveau 5 ou 4."
        if not 1 <= len(form.get("diplome_obtenu", "").strip()) <= 160:
            return "Indique l’intitulé de ton diplôme ou de ta certification (160 caractères maximum)."
        if dms_level == "4":
            months = form.get("dms_experience_mois", "").strip()
            if not re.fullmatch(r"[0-9]{1,4}", months) or int(months) < 36:
                return "Avec un niveau 4, il faut au moins 3 ans (36 mois) d’expérience dans le secteur de la sécurité privée."
    else:
        required += ("baccalaureat", "bac_type")
    if any(not (form.get(k) or "").strip() for k in required):
        return "Complétez les champs obligatoires avant d’envoyer votre candidature."
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", form.get("email", "")) or form.get("email", "").lower() != form.get("email_confirm", "").lower():
        return "Les deux adresses e-mail doivent être valides et identiques."
    if program_code:
        if form.get("mode") != "presentiel":
            return "Les cours de cette formation ont lieu à l’école à Puget-sur-Argens, Côte d’Azur."
        if form.get("bts") != program_code:
            return "La formation doit correspondre à la session choisie."
    elif form.get("bts") not in BTS_PROGRAMS or form.get("mode") not in {"presentiel", "distanciel"}:
        return "Choisissez votre BTS et votre mode de formation."
    if form.get("sexe") not in ("Homme", "Femme"):
        return "Précisez le sexe indiqué sur votre état civil."
    if not re.fullmatch(r"0[1-9]\d{8}", form.get("tel", "")):
        return "Indiquez un numéro de téléphone français à 10 chiffres."
    try:
        birth = datetime.strptime(form["date_naissance"], "%Y-%m-%d").date()
        today = datetime.now().date()
        if birth >= today:
            return "Vérifiez votre date de naissance."
        age = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
        if age < 18 and any(not form.get(k, "").strip() for k in ("resp_nom", "resp_prenom", "resp_email", "resp_tel")):
            return "Les coordonnées de votre responsable légal sont obligatoires."
        if age < 18 and (not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", form.get("resp_email", "")) or not re.fullmatch(r"0[1-9]\d{8}", form.get("resp_tel", ""))):
            return "Vérifiez l’e-mail et le téléphone de votre responsable légal."
    except ValueError:
        return "Vérifiez votre date de naissance."
    valid, message = validate_nir(form["num_secu"], form["date_naissance"], form["sexe"])
    if not valid and form["num_secu"] != "123456789123456":
        return message
    if form.get("bts") == "MOS":
        if form.get("mos_parcours") not in {"bac_pro_ms", "bac_pro_ms_en_cours", "carte_cnaps", "autre"}:
            return "Précisez votre situation pour le BTS MOS."
        if form.get("mos_parcours") == "autre" and form.get("aps_souhaitee") not in {"oui", "non"}:
            return "Précisez votre souhait concernant la formation APS."
        if form.get("mos_parcours") == "autre" and form.get("aps_souhaitee") == "oui":
            sessions = mos_aps.available_sessions(ADMISSION_YEAR, paris_today())
            keys = form.getlist("aps_session") if hasattr(form, "getlist") else [form.get("aps_session", "")]
            allowed = {s.key for s in sessions} or {""}
            if len(keys) > 1 or form.get("aps_session", "") not in allowed:
                return "Choisis une session APS proposée pour le BTS MOS. Si les dates ont changé, actualise la page."
    if not dms_level and form.get("bac_type") == "Autre" and not form.get("bac_autre", "").strip():
        return "Précisez votre type de baccalauréat."
    search_fields = ("entreprise_trouvee", "recherches_commencees")
    for key in search_fields if program_code else (*search_fields, "cherche_idf"):
        if form.get(key) not in ("oui", "non"):
            return "Complétez les réponses concernant votre recherche d’entreprise."
    if form.get("bts") == "MOS" and form.get("mos_parcours") == "autre" and form.get("aps_souhaitee") == "non" and not form.get("raison_aps", "").strip():
        return "Précisez la solution envisagée pour la formation APS."
    try:
        profile_fields(form)
        discovery_source(form)
    except ValueError as exc:
        return str(exc)
    if form.get("consent") != "1":
        return "Confirmez l’exactitude de vos informations."
    return validate_guided_uploads(files, dms_level=dms_level)


def dms_document_keys(level):
    if level == "4":
        return ("dms_diplome", "dms_experience")
    return ("dms_diplome",) if level == "5" else ()


def validate_guided_uploads(files, *, security=False, dms_level=None):
    allowed = {"ci": {"pdf", "jpg", "jpeg", "png"}, "ci2": {"pdf", "jpg", "jpeg", "png"}, "photo": {"jpg", "jpeg", "png"}, "carte_vitale": {"pdf"}, "cv": {"pdf"}, "lm": {"pdf"}}
    for key in dms_document_keys(dms_level):
        allowed[key] = {"pdf", "jpg", "jpeg", "png"}
    for key, extensions in allowed.items():
        submitted = [file for file in files.getlist(key) if file and file.filename]
        if not submitted and key != "ci2" and not (security and key in ("cv", "lm")):
            return f"Ajoutez le justificatif obligatoire : {DOC_FIELDS[key][1]}."
        if (security or key == "dms_diplome") and len(submitted) > 1:
            return "Choisissez un seul fichier par emplacement."
        for file in submitted:
            extension = file.filename.rsplit(".", 1)[-1].lower()
            file.seek(0, 2); size = file.tell(); file.seek(0)
            if extension not in extensions or not 0 < size <= 8 * 1024 * 1024:
                return "Un justificatif a un format non accepté ou dépasse 8 Mo."
            if not security and key in ("carte_vitale", "cv", "lm") and size < 10 * 1024:
                return "Un PDF semble vide ou incomplet (moins de 10 Ko). Transmettez un document lisible."
            header = file.read(8); file.seek(0)
            if (extension == "pdf" and not header.startswith(b"%PDF-")) or (extension in ("jpg", "jpeg") and not header.startswith(b"\xff\xd8")) or (extension == "png" and not header.startswith(b"\x89PNG\r\n\x1a\n")):
                return "Le contenu d’un justificatif ne correspond pas à son format. Vérifiez le fichier."
            if security and key == "photo":
                from PIL import Image
                try:
                    with Image.open(file.stream) as image:
                        if image.width * image.height > 40_000_000:
                            return "La photo est trop grande. Réduisez-la avant de la transmettre."
                        image.verify()
                except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                    return "La photo ne peut pas être lue. Choisissez une image JPG ou PNG valide."
                finally:
                    file.seek(0)
    return None


def guided_application_fields(form):
    fields = {key: (form.get(key) or "").strip() for key in (
        "sexe", "date_naissance", "ville_naissance", "cp_naissance", "pays_naissance", "nationalite", "num_secu",
        "adresse", "cp", "ville", "baccalaureat", "bac_type", "bac_autre", "resp_nom", "resp_prenom", "resp_email",
        "resp_tel", "entreprise_trouvee", "recherches_commencees", "cherche_idf", "projet_pourquoi",
        "projet_objectif", "projet_passions",
    )}
    from datetime import date
    birth = date.fromisoformat(fields["date_naissance"])
    today = date.today()
    age = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
    asks_aps = form.get("bts") == "MOS" and form.get("mos_parcours") == "autre"
    aps = int(asks_aps and form.get("aps_souhaitee") == "oui")
    selected_aps = next((s for s in mos_aps.SESSIONS if s.key == form.get("aps_session")), None) if aps else None
    fields.update(mode=form["mode"], est_mineur=int(age < 18), permis_b=int(form.get("permis_b") == "Oui"),
                  consent=int(form.get("consent") == "1"), bac_status=fields["baccalaureat"],
                  mos_parcours=form.get("mos_parcours", "") if form.get("bts") == "MOS" else "",
                  aps_souhaitee=aps, label_aps=aps, raison_aps=form.get("raison_aps", "").strip() if asks_aps and not aps else "",
                  aps_session=selected_aps.label if selected_aps else "", souhaite_accompagnement="")
    fields["discovery_source"] = discovery_source(form)
    if form.get("bts") == BACHELOR_DMS:
        level = form["dms_niveau"]
        fields.update(dms_niveau=level, diplome_obtenu=form["diplome_obtenu"].strip(),
                      dms_experience_mois=str(int(form["dms_experience_mois"])) if level == "4" else "")
        for key in ("baccalaureat", "bac_type", "bac_autre", "bac_status"):
            fields.pop(key, None)
    fields.update(profile_fields(form))
    return fields


def guided_uploads(candidate_id, existing=None, written=None, *, dms_level=None):
    documents = {}
    groups = [("fichiers_ci", ("ci", "ci2")), ("fichiers_photo", ("photo",)),
              ("fichiers_carte_vitale", ("carte_vitale",)), ("fichiers_cv", ("cv",)), ("fichiers_lm", ("lm",))]
    groups.extend((DOC_FIELDS[key][0], (key,)) for key in dms_document_keys(dms_level))
    for column, names in groups:
        if existing and existing[column] not in (None, "", "[]"):
            continue
        paths = [path for name in names for path in save_files(name, candidate_id, written=written)]
        documents[column] = json.dumps(paths)
    return documents


def security_dossier_fields(form, files):
    answers = security_identity_fields(form)
    answers["discovery_source"] = discovery_source(form)
    valid, message = validate_nir(answers["num_secu"], form["birth_date"], answers["sexe"])
    if not valid:
        raise ValueError(message)
    error = validate_guided_uploads(files, security=True)
    if error:
        raise ValueError(error)
    answers.update(profile_fields(form))
    return answers


def attach_formation_dossier(conn, candidate_id, answers, written):
    row = conn.execute("SELECT c.*, s.created_dossier FROM candidats c JOIN formation_submissions s ON s.candidate_id=c.id WHERE c.id=?", (candidate_id,)).fetchone()
    level = answers.get("dms_niveau") if row["bts"] == BACHELOR_DMS else None
    if not row["created_dossier"]:
        answers = {key: value for key, value in answers.items() if row[key] in (None, "")}
    answers.update(guided_uploads(candidate_id, existing=row, written=written, dms_level=level))
    if answers:
        columns = ", ".join(key + "=?" for key in answers)
        conn.execute(f"UPDATE candidats SET {columns} WHERE id=?", [*answers.values(), candidate_id])


@app.route("/submit", methods=["POST"])
def submit():
    if request.form.get("admin_preview") == "1":
        return jsonify(ok=False, error="Cet aperçu ne permet pas de déposer un dossier."), 403
    if not admissions_available():
        return jsonify(ok=False, error=f"Les candidatures ouvriront le {OPENING_LABEL}."), 403
    form = normalize_candidate_names(request.form.copy())
    error = validate_application(form, request.files)
    if error:
        return jsonify(ok=False, error=error), 400
    with closing(db()) as conn:
        row = record_application(conn, form, ADMISSION_YEAR, guided_application_fields(form), guided_uploads)

    # A repeat submission is not proof of ownership of the original private link.
    if row is None:
        destination = url_for("candidate_login")
    else:
        destination = url_for("espace_candidat", slug=row["slug_public"])
        send_application_receipts(row)

    if request.accept_mimetypes.best == "application/json":
        return jsonify(ok=True, redirect=destination, already_received=row is None), 200, {"Cache-Control": "no-store"}
    return redirect(destination)


def send_application_receipts(row):
    """A provider error after commit must not turn a successful deposit into a retry."""
    link = candidate_dossier_url(row["slug_public"])
    label = BTS_LABELS.get(row["bts"], row["bts"])
    mode = ("💻 À distance 100% en ligne (visioconférence)" if row["mode"] == "distanciel"
            else "🏫 En présentiel à Puget-sur-Argens (Var, 83)")
    try:
        html = mail_html(
            "accuse_reception", rentree_annee=ADMISSION_YEAR, prenom=row["prenom"],
            aps_session=row["aps_session"] if row["bts"] == "MOS" and row["aps_souhaitee"] else "",
            bts_label=label, lien_espace=link, numero_dossier=row["numero_dossier"],
            form_nom=row["nom"], form_prenom=row["prenom"], form_email=row["email"],
            form_tel=row["tel"], form_mode_label=mode,
        )
        send_dossier_mail(row, "Nous avons bien reçu votre candidature – Intégrale Academy", html, "accuse_reception")
    except Exception:
        app.logger.exception("Échec de l’accusé de réception BTS par e-mail")
        log_event(row, "MESSAGE_ECHEC", {"type": "accuse_reception", "canal": "email"})

    tel = "+33" + row["tel"][1:]
    try:
        msg = sms_text("accuse_reception", prenom=row["prenom"], bts_label=label, lien_espace=link)
        sent = send_sms_brevo(tel, msg)
    except Exception:
        app.logger.exception("Échec de l’accusé de réception BTS par SMS")
        sent = False
    log_event(row, "SMS_ENVOYE" if sent else "MESSAGE_ECHEC",
              {"type": "accuse_reception", "canal": "sms", "tel": tel})


# ---------------- Admin ----------------

def _admin_filtered_rows(args, *, admission_only=False):
    q = args.get("q", "").strip().lower()
    flt_year = args.get("rentree", str(ADMISSION_YEAR))
    flt_bts = args.get("bts", "")
    flt_statut = args.get("statut", "")
    flt_mode = args.get("mode", "")
    flt_label = args.get("label", "")
    flt_relance = args.get("relances", "")
    flt_carte_manquante = args.get("carte_etudiante_manquante", "")

    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM candidats WHERE bts_duplicate_of IS NULL ORDER BY created_at DESC")
    rows = [dict(r) for r in cur.fetchall()]
    matching_originals = {r[0] for r in conn.execute(
        'SELECT bts_duplicate_of FROM candidats WHERE bts_duplicate_of IS NOT NULL AND instr(lower(numero_dossier),?)>0',
        (q,))} if q else set()
    if not admission_only:
        annotate_candidate_statuses(conn, rows)
    conn.close()

    def is_checked(value):
        return value in (1, "1", True, "true", "True", "on", "yes")

    def match(row):
        ok = flt_year == "all" or str(candidate_year(row)) == flt_year
        if q:
            blob = " ".join([str(row.get(k, "")) for k in ("nom", "prenom", "email", "tel", "bts", "numero_dossier")] + [program_name(row.get("bts"))]).lower()
            ok &= q in blob or row["id"] in matching_originals
        if flt_bts:
            ok &= row.get("bts", "") == flt_bts
        if flt_statut and not flt_carte_manquante:
            ok &= row.get("statut" if admission_only else "display_status", "") == flt_statut
        if flt_mode:
            ok &= row.get("mode", "") == flt_mode
        if flt_relance:
            ok &= row.get("last_relance") not in (None, "", "null")
        if flt_carte_manquante:
            ok &= row.get("statut", "") == "confirmee"
            ok &= not is_checked(row.get("label_carte_etudiante"))
        if flt_label == "APS":
            ok &= is_checked(row.get("label_aps", 0))
        if flt_label == "AUT":
            ok &= is_checked(row.get("label_aut_ok", 0))
        if flt_label == "CHEQUE":
            ok &= is_checked(row.get("label_cheque_ok", 0))
        return ok

    if request.endpoint in {"admin", "admin_json", "admin_export_filtered_xlsx", "admin_export_csv", "admin_export_json"}:
        rows = [r for r in rows if r.get("statut") not in ENROLLED]
    return [r for r in rows if match(r)]


@app.route("/admin")
def admin():
    if not require_admin():
        return redirect(url_for("login"))

    rows = _admin_filtered_rows(request.args)
    for row in rows:
        row['photo_url'] = (url_for('admin_candidate_photo', cid=row['id'])
                            if parse_list(row.get('fichiers_photo')) else None)
    security_ids = [row['id'] for row in rows if row.get('bts') == SECURITY]
    cnaps_collections = {}
    if security_ids:
        with closing(db()) as conn:
            cnaps_collections = collection_sent_dates(conn, security_ids)
    return render_template("admin.html", title="Candidatures · Intégrale Academy", rows=rows,
                           security_program=SECURITY, cnaps_collections=cnaps_collections,
                           statuts=[s for s in STATUTS + [EMPLOYMENT_STATUS] if s[0] not in ENROLLED])


def candidate_birth_date(value):
    value = str(value or '').strip()
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).date()
    except ValueError:
        pass
    try:
        return datetime.strptime(value.replace('-', '/'), '%d/%m/%Y').date()
    except ValueError:
        return None


@app.route("/admin/candidat/<cid>")
def admin_candidate_sheet(cid):
    if not require_admin():
        return redirect(url_for("login", next=request.full_path))
    with closing(db()) as conn:
        row = get_candidat(conn, cid)
        if row:
            if row.get('bts_duplicate_of'):
                return redirect(url_for('admin_candidate_sheet', cid=row['bts_duplicate_of']))
            school_context = sheet_context(conn, cid)
            school_context['linked_deposits'], school_context['matching_deposits'] = duplicate_options(conn, row, UPLOAD_DIR)
            school_context['student_access'] = student_access_status(conn, cid)
            school_context['signed_copy'] = conn.execute(
                'SELECT start,end,revision FROM student_card_copies WHERE candidate_id=?', (cid,)
            ).fetchone()
            intake = conn.execute('SELECT details,legacy_ref FROM formation_submissions WHERE candidate_id=?',(cid,)).fetchone()
            school_context.update(project_context(row, json.loads(intake['details']) if intake else {}))
            school_context['intake_reference'] = intake['legacy_ref'] if intake else ''
            school_context['enrollments_return_url'] = enrollment_return_url(request.args.get('return_to'))
            if row.get('bts') in BTS_LABELS:
                school_context['london_mobility'] = london_context(conn, row)
                if row.get('mode') == 'presentiel':
                    from london_workflow import london_workflow
                    trip = school_context['london_trip']
                    if trip:
                        trip = school_context['london_trip'] = _voyage_public_row(trip)
                    school_context['london_flow'] = london_workflow(conn, trip, school_context['london_mobility'])
                    school_context['london_csrf'] = _csrf_token()
                    school_context['london_categories'] = VOYAGE_CATEGORIES
                school_context['cyclades'] = cyclades_sheet_status(conn, row)
            annotate_candidate_statuses(conn, [row])
            current_promotion = get_candidate_promotion(conn, cid)
            available_promotions = list_promotions(conn, bts=row.get('bts'), rentree_annee=candidate_year(row), active_only=True)
    if not row: abort(404)
    year = candidate_year(row)
    birth_date = candidate_birth_date(row.get('date_naissance'))
    today = paris_today()
    age = age_on(birth_date, today) if birth_date and birth_date <= today else None
    if birth_date:
        row['date_naissance'] = birth_date.isoformat()
    return render_template(
        'candidate_sheet.html', **school_context, row=row, statuts=STATUTS, year=year,
        candidate_age=age, current_promotion=current_promotion, available_promotions=available_promotions,
        candidate_photo_url=url_for('admin_candidate_photo', cid=cid) if parse_list(row.get('fichiers_photo')) else None,
        student_card_dates=student_card_dates(row),
        title=person_name(row.get('nom'), row.get('prenom')) + ' · Plateforme de gestion des BTS',
    )


@app.post('/admin/candidat/<cid>/doublon')
def admin_bts_duplicate(cid):
    if not require_admin():
        abort(403)
    if not same_csrf_token(request.form.get('csrf_token'), session.get('_candidate_message_csrf')):
        abort(400)
    action = request.form.get('action')
    with closing(db()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        original = get_candidat(conn, cid)
        if not original or not group_duplicate(conn, original, request.form.get('other_id'), action, UPLOAD_DIR):
            abort(409, description='Les dossiers ont changé. Rechargez la fiche pour vérifier les deux dépôts.')
    flash('Dépôts regroupés. Les deux historiques et toutes les pièces sont conservés.'
          if action == 'group' else 'Les deux dossiers sont de nouveau distincts.', 'success')
    return redirect(url_for('admin_candidate_sheet', cid=cid), code=303)


@app.get('/admin/candidat/<cid>/emails')
def admin_candidate_emails(cid):
    if not require_admin():
        abort(403)
    with closing(db()) as conn:
        row = get_candidat(conn, cid)
        if not row:
            abort(404)
        messages = candidate_email_history(conn, row)
    response = app.make_response(render_template('_candidate_email_history.html', messages=messages, cid=cid))
    response.headers['Cache-Control'] = 'private, no-store'
    return response


@app.get('/admin/candidat/<cid>/emails/<key>')
def admin_candidate_email_preview(cid, key):
    if not require_admin():
        abort(403)
    with closing(db()) as conn:
        row = get_candidat(conn, cid)
        document = email_preview(conn, row, key) if row else None
    if document is None:
        abort(404)
    response = app.make_response(document)
    response.headers.update({
        'Cache-Control': 'private, no-store', 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff',
        'Content-Security-Policy': "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; "
                                   "base-uri 'none'; form-action 'none'; frame-ancestors 'self'",
    })
    response.vary.add('Cookie')
    return response


@app.post("/admin/candidat/<cid>/informations")
def admin_candidate_information(cid):
    if not require_admin(): abort(403)
    data = request.get_json(silent=True) or {}
    fields = {"nom", "prenom", "email", "tel", "bts", "mode", "adresse", "cp", "ville", "sexe", "date_naissance", "ville_naissance", "cp_naissance", "pays_naissance", "nationalite", "num_secu", "resp_nom", "resp_prenom", "resp_email", "resp_tel", "diplome_obtenu", "baccalaureat", "bac_type", "bac_autre", "entreprise_trouvee", "recherches_commencees", "cherche_idf", "souhaite_accompagnement", "discovery_source"}
    changes = {key: str(value or "").strip() for key, value in data.items() if key in fields}
    normalize_candidate_names(changes)
    if changes.get("discovery_source") and changes["discovery_source"] not in DISCOVERY_SOURCES:
        return jsonify(ok=False, error="Choisissez une origine de candidature dans la liste."), 400
    if not changes: return jsonify(ok=False, error="Aucune modification à enregistrer."), 400
    with closing(db()) as conn:
        ensure_promotions_schema(conn)
        conn.execute('BEGIN IMMEDIATE')
        row = get_candidat(conn, cid)
        if not row: abort(404)
        merged = {**row, **changes}
        if (("bts" in changes and merged.get("bts") not in catalog(conn))
                or ("mode" in changes and merged.get("mode") not in ("presentiel", "distanciel"))):
            return jsonify(ok=False, error="Vérifiez la formation et son mode de suivi."), 400
        placement = get_candidate_promotion(conn, cid)
        if "bts" in changes and placement and merged.get('bts') != placement['bts']:
            return jsonify(ok=False, error="Retirez d’abord la promotion de cet étudiant avant de changer sa formation, puis affectez-lui une promotion correspondante."), 409
        for key in ('email', 'resp_email'):
            if key in changes and (key == 'email' or changes[key]) and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", changes[key]):
                return jsonify(ok=False, error="Vérifiez l’adresse e-mail."), 400
        for key in ('tel', 'resp_tel'):
            if key in changes and changes[key]:
                changes[key] = re.sub(r'[ .()\-]', '', changes[key])
                if not re.fullmatch(r"(?:0[1-9]\d{8}|\+[1-9]\d{7,14})", changes[key]):
                    return jsonify(ok=False, error="Vérifiez le numéro de téléphone."), 400
        if 'date_naissance' in changes:
            birth = candidate_birth_date(changes['date_naissance'])
            today = paris_today()
            if changes['date_naissance'] and (birth is None or birth.year < 1900 or birth > today):
                return jsonify(ok=False, error="Vérifiez la date de naissance."), 400
            changes['est_mineur'] = int(birth is not None and age_on(birth, today) < 18)
        if {"num_secu", "date_naissance", "sexe"}.intersection(changes) and merged.get("num_secu") and merged["num_secu"] != "123456789123456":
            ok, message = validate_nir(merged["num_secu"], merged.get("date_naissance"), merged.get("sexe"))
            if not ok: return jsonify(ok=False, error=message), 400
        changed = {key: value for key, value in changes.items() if row.get(key) != value and not (row.get(key) is None and value == '')}
        if changed:
            conn.execute("UPDATE candidats SET " + ", ".join(key + "=?" for key in changed) + ", updated_at=? WHERE id=?", [*changed.values(), datetime.now().isoformat(), cid])
            conn.commit()
    if changed: log_event(row, "FICHE_MODIFIEE", {"champs": list(changed)})
    return jsonify(ok=True)


@app.post('/admin/candidat/<cid>/parcours')
def admin_candidate_mode(cid):
    if not require_admin(): abort(403)
    if not same_csrf_token(request.headers.get('X-CSRF-Token'), session.get('_candidate_message_csrf')):
        return jsonify(ok=False, error='La session a expiré. Rechargez la fiche.'), 400
    data = request.get_json(silent=True) or {}
    mode = data.get('mode')
    if mode not in ('presentiel', 'distanciel'):
        return jsonify(ok=False, error='Choisissez Présentiel ou Distanciel.'), 400
    with closing(db()) as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = get_candidat(conn, cid)
        if not row: abort(404)
        conn.execute('UPDATE candidats SET mode=?,updated_at=? WHERE id=?', (mode, datetime.now().isoformat(), cid))
        conn.commit()
    if row.get('mode') != mode:
        log_event(row, 'PARCOURS_MODIFIE', {'ancien': row.get('mode'), 'nouveau': mode})
    return jsonify(ok=True, mode=mode)


@app.get('/admin/candidat/<cid>/certificat.pdf')
def admin_candidate_certificate(cid):
    return _certificate_pdf_response(cid)


def _certificate_pdf_response(cid):
    from io import BytesIO
    from certificates import certificate_pdf
    if not require_admin(): abort(403)
    with closing(db()) as conn:
        row = get_candidat(conn, cid)
    if not row: abort(404)
    try:
        content = certificate_pdf(row)
    except ValueError as exc:
        return str(exc), 400
    response = send_file(BytesIO(content), mimetype='application/pdf',
                         download_name=f'Certificat_scolarite_{cid}_{row["mode"]}.pdf',
                         as_attachment=False)
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


def campaign_rows(statut=None):
    args = {"rentree": request.args.get("rentree", str(ADMISSION_YEAR))}
    if statut:
        args["statut"] = statut
    return _admin_filtered_rows(args, admission_only=True)


@app.get("/api/kpi")
def api_kpi():
    if not require_admin():
        abort(403)
    stats = {key: 0 for key, _, _ in STATUTS + [EMPLOYMENT_STATUS]}
    for row in _admin_filtered_rows({"rentree": request.args.get("rentree", str(ADMISSION_YEAR))}):
        if row.get("statut") not in ENROLLED and row.get("display_status") in stats:
            stats[row["display_status"]] += 1
    return jsonify(stats)

# =====================================================
# 🔁 API JSON – Liste simplifiée des candidats pour refresh auto
# =====================================================
@app.route("/admin/json")
def admin_json():
    if not require_admin():
        abort(403)
    rows = _admin_filtered_rows(request.args)
    keys = ("id", "nom", "prenom", "bts", "mode", "tel", "email", "statut", "created_at", "rentree_annee", "display_status", "display_status_label")
    return jsonify(ok=True, rows=[{k: r.get(k) for k in keys} for r in rows])

# =====================================================
# ⚡ API JSON – Détail d'une ligne candidat (refresh dynamique)
# =====================================================
@app.route("/admin/row/<cid>")
def admin_row(cid):
    if not require_admin():
        abort(403)
    conn = db()
    row = conn.execute("SELECT * FROM candidats WHERE id=?", (cid,)).fetchone()
    if row:
        row = dict(row)
        annotate_candidate_statuses(conn, [row])
    conn.close()
    if not row:
        return jsonify(ok=False, error="Candidat introuvable"), 404

    # ✅ Indique au front si le candidat a la carte étudiante cochée
    row["has_badge_carte"] = bool(
    row.get("label_carte_etudiante")
    or row.get("label_carte_ok")
    or row.get("carte_etudiante")
)

    # 🔹 Liste des statuts disponibles pour le <select>
    statuts = [{"key": s[0], "label": s[1]} for s in STATUTS]

    return jsonify(ok=True, row=row, statuts=statuts)


@app.route("/admin/update-field", methods=["POST"])
def admin_update_field():
    if not require_admin():
        abort(403)

    data = request.get_json(force=True)
    cid = data.get("id")
    field = data.get("field")
    value = data.get("value")

    allowed = [
        "nom", "prenom", "bts", "mode", "tel", "email",
        "label_aps", "label_aut_ok", "label_cheque_ok",
        "label_carte_etudiante",
        "commentaires", "nouveau_doc"
    ]

    if field not in allowed:
        return jsonify({"ok": False, "error": "Champ non autorisé"}), 400

    try:
        # 🧩 On garde le type exact selon le champ
        if field.startswith("label_"):
            # c’est une case à cocher → booléen
            value = 1 if str(value).lower() in ("true", "1", "on", "yes") else 0
        else:
            # c’est un champ texte
            value = str(value).strip()

        conn = db()
        if field == 'bts':
            value = value.upper()
            if value not in catalog(conn):
                conn.close()
                return jsonify(ok=False, error="Choisissez une formation proposée."), 400
            ensure_promotions_schema(conn)
            conn.execute('BEGIN IMMEDIATE')
            placement = get_candidate_promotion(conn, cid)
            if placement and value != placement['bts']:
                conn.close()
                return jsonify(ok=False, error="Retirez d’abord la promotion de cet étudiant avant de changer sa formation."), 409
        cur = conn.cursor()
        cur.execute(f"UPDATE candidats SET {field}=?, updated_at=? WHERE id=?",
                    (value, datetime.now().isoformat(), cid))
        conn.commit()

        print(f"🟢 UPDATE-FIELD: id={cid}, field={field}, value={value}")

        # Log interne
        cur.execute("SELECT * FROM candidats WHERE id=?", (cid,))
        row = dict(cur.fetchone())
        log_event(row, "FIELD_UPDATE", {"field": field, "value": value})

        conn.close()
        return jsonify({"ok": True, "value": value})

    except Exception as e:
        print("❌ Erreur update-field :", e)
        return jsonify({"ok": False, "error": str(e)}), 500

@app.route("/admin/update-status", methods=["POST"])
def admin_update_status():
    return candidate_workflow_response("status")






@app.route("/admin/print/<cid>")
def admin_print(cid):
    if not require_admin():
        abort(403)
    from io import BytesIO
    with closing(db()) as conn:
        row = get_candidat(conn, cid)
        if not row:
            abort(404)
        annotate_candidate_statuses(conn, [row])
        directory_contracts(app, conn, [row], include_linked_contracts=True)
        promotion = get_candidate_promotion(conn, cid)
    labels = {key: label for key, label, _ in STATUTS}
    status = row['display_status_label'] or labels.get(row['statut'], row['statut'])
    pdf = application_pdf(row, status=status, promotion=promotion, upload_dir=UPLOAD_DIR,
                          db_connect=db, inventory=candidate_file_inventory(row))
    fname = f"fiche_{row.get('numero_dossier','')}.pdf"
    log_event(row, "PDF_GENERE", {"file": fname})
    response = send_file(BytesIO(pdf), mimetype="application/pdf", as_attachment=False, download_name=fname)
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response

@app.route("/admin/delete/<cid>", methods=["POST"])
def admin_delete(cid):
    if not require_admin(): abort(403)
    conn = db()
    ensure_promotions_schema(conn)
    cur = conn.cursor()
    cur.execute("SELECT * FROM candidats WHERE id=?", (cid,))
    row = cur.fetchone()
    if row:
        row = dict(row)
        cur.execute("DELETE FROM student_promotions WHERE candidate_id=?", (cid,))
        cur.execute("DELETE FROM student_promotion_history WHERE candidate_id=?", (cid,))
        cur.execute("DELETE FROM candidats WHERE id=?", (cid,))
        conn.commit()
        log_event(row, "FICHE_SUPPRIMEE", {})
    conn.close()
    return jsonify({"ok":True})

@app.route("/admin/export.csv")
def admin_export_csv():
    if not require_admin(): abort(403)
    import csv, io
    rows = _admin_filtered_rows(request.args)
    buf = io.StringIO()
    if rows:
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return buf.getvalue(), 200, {"Content-Type":"text/csv; charset=utf-8", "Content-Disposition":"attachment; filename=export.csv"}


@app.route("/admin/export-filtered.xlsx")
def admin_export_filtered_xlsx():
    if not require_admin(): abort(403)
    from io import BytesIO
    from openpyxl import Workbook

    rows = _admin_filtered_rows(request.args)
    headers = list(rows[0].keys()) if rows else [
        "id", "created_at", "numero_dossier", "nom", "prenom", "email", "tel",
        "bts", "mode", "statut", "last_relance"
    ]

    wb = Workbook()
    ws = wb.active
    ws.title = "Export filtré"
    ws.append(headers)

    for row in rows:
        ws.append([row.get(header, "") for header in headers])

    for column_cells in ws.columns:
        max_length = max(len(str(cell.value or "")) for cell in column_cells)
        ws.column_dimensions[column_cells[0].column_letter].width = min(max(max_length + 2, 12), 45)

    out = BytesIO()
    wb.save(out)
    out.seek(0)

    return (
        out.getvalue(),
        200,
        {
            "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "Content-Disposition": "attachment; filename=export_admin_filtre.xlsx"
        },
    )

@app.route("/admin/export.json")
def admin_export_json():
    if not require_admin(): abort(403)
    rows = _admin_filtered_rows(request.args)
    return jsonify(rows)

@app.route("/admin/export-confirmed.xlsx")
def admin_export_confirmed_xlsx():
    if not require_admin(): abort(403)
    import re
    from io import BytesIO
    from openpyxl import Workbook

    def format_nom(v: str) -> str:
        return (v or "").strip().upper()

    def format_prenom(v: str) -> str:
        raw = (v or "").strip().lower()
        if not raw:
            return ""
        return " ".join(part[:1].upper() + part[1:] for part in raw.split())

    def format_tel(v: str) -> str:
        digits = re.sub(r"\D", "", v or "")
        if len(digits) == 10 and digits.startswith("0"):
            return f"{digits[0:2]} {digits[2:4]} {digits[4:6]} {digits[6:8]} {digits[8:10]}"
        return (v or "").strip()

    rows = campaign_rows("confirmee")

    wb = Workbook()
    ws = wb.active
    ws.title = "Inscriptions confirmées"

    headers = ["Nom", "Prénom", "Mail", "Téléphone", "Formation choisie", "Mode de suivi"]
    ws.append(headers)

    for row in rows:
        ws.append([
            format_nom(row.get("nom", "")),
            format_prenom(row.get("prenom", "")),
            row.get("email", ""),
            format_tel(row.get("tel", "")),
            row.get("bts", ""),
            row.get("mode", "")
        ])

    out = BytesIO()
    wb.save(out)
    out.seek(0)

    return (
        out.getvalue(),
        200,
        {
            "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "Content-Disposition": "attachment; filename=inscriptions_confirmees.xlsx"
        },
    )

# =====================================================
# 🧾 GÉNÉRATION CERTIFICAT DE SCOLARITÉ (DOCX UNIQUEMENT)
# =====================================================
@app.route("/admin/generate_certificat/<id>")
def admin_generate_certificat(id):
    return _certificate_legacy_response(id)


# =====================================================
# 🏫 CERTIFICAT DE SCOLARITÉ PRÉSENTIEL
# =====================================================
@app.route("/admin/generate_certificat_presentiel/<id>")
def admin_generate_certificat_presentiel(id):
    return _certificate_legacy_response(id)


def _certificate_legacy_response(cid):
    if request.args.get('preview') == '1':
        return _certificate_pdf_response(cid)
    from io import BytesIO
    from certificates import certificate_word
    if not require_admin(): abort(403)
    with closing(db()) as conn:
        row = get_candidat(conn, cid)
    if not row: abort(404)
    try:
        out = BytesIO()
        certificate_word(row).save(out)
        out.seek(0)
    except ValueError as exc:
        return str(exc), 400
    if request.args.get('ouvrir') == '1':
        from candidate_documents import document_preview_response
        return document_preview_response(out, title='Certificat de scolarité.docx', download_url=request.path)
    response = send_file(out, as_attachment=True, download_name=f'Certificat_scolarite_{cid}_{row["mode"]}.docx',
                         mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
    response.headers['Cache-Control'] = 'private, no-store'
    return response





# =====================================================
# ✉️ ENVOI DU CERTIFICAT DE SCOLARITÉ PAR MAIL
# =====================================================
@app.route("/admin/send_certificat/<id>", methods=["POST"])
def admin_send_certificat(id):
    return candidate_workflow_response("certificate", id)


# =====================================================
# ✉️ ENVOI DU CERTIFICAT DE SCOLARITÉ PRÉSENTIEL PAR MAIL
# =====================================================
@app.route("/admin/send_certificat_presentiel/<id>", methods=["POST"])
def admin_send_certificat_presentiel(id):
    return candidate_workflow_response("certificate", id)


# =====================================================
# 🕓 HISTORIQUE DES ACTIONS (LOGS)
# =====================================================
@app.route("/admin/logs/<cid>")
def admin_logs(cid):
    if not require_admin():
        abort(403)

    conn = db()
    cur = conn.cursor()
    cur.execute("""
        SELECT type, payload, created_at 
        FROM logs 
        WHERE candidat_id=? OR cid=?
        ORDER BY datetime(created_at) DESC
    """, (cid, cid))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()

    # 🧩 Nettoyage : on affiche un résumé lisible
    for r in rows:
        try:
            p = json.loads(r["payload"])
            if isinstance(p, dict):
                r["payload"] = " / ".join(f"{k}: {v}" for k, v in p.items())
        except Exception:
            pass
    return jsonify(rows)


# =====================================================
# 📎 GESTION SIMPLIFIÉE DES PIÈCES JUSTIFICATIVES
# =====================================================

@app.route("/admin/files/<cid>")
def admin_files(cid):
    if not require_admin():
        abort(403)

    with closing(db()) as conn:
        row = get_candidat(conn, cid)
    if not row:
        abort(404)
    files = candidate_file_inventory(row)
    for item in files:
        item['display_name'] = document_name(item['filename'])
        item['url'] = url_for('admin_candidate_document', cid=cid, filename=item['filename'])
    return jsonify(files)


def candidate_file_inventory(row):
    """The admin Documents tab and the printable dossier use the same inventory."""
    verification = load_verif_docs(row)
    files = {}
    for kind, (column, label) in DOC_FIELDS.items():
        for path in parse_list(row.get(column)):
            if not isinstance(path, str) or not os.path.basename(path):
                continue
            name = os.path.basename(path)
            check = verification.get(name) or {}
            if not isinstance(check, dict):
                check = {}
            files.setdefault(name, dict(type=kind, category=kind, label=label, filename=name,
                                        path=path, status=check.get('etat', 'en_attente'),
                                        horodatage=check.get('horodatage', '')))

    # A replacement can be on disk before it has been merged into the dossier.
    directory = os.path.join(UPLOAD_DIR, row['id'])
    try:
        if os.path.realpath(directory) == os.path.join(os.path.realpath(UPLOAD_DIR), row['id']):
            with os.scandir(directory) as entries:
                for entry in entries:
                    if entry.name in files or not entry.is_file(follow_symlinks=False):
                        continue
                    stamp = datetime.fromtimestamp(entry.stat().st_mtime).strftime('%d/%m/%Y à %H:%M')
                    files[entry.name] = dict(type='nouveau', category='nouveau', label='📥 Nouveau document déposé',
                                             filename=entry.name, path=entry.path, status='nouveau', horodatage=stamp)
    except OSError:
        pass
    try:
        meta = json.loads(row.get('replace_meta') or '{}')
    except (TypeError, ValueError):
        meta = {}
    replacements = meta.get('nouveaux_fichiers') if isinstance(meta, dict) else None
    categories = {label: key for key, (_, label) in DOC_FIELDS.items()}
    for replacement in replacements if isinstance(replacements, list) else []:
        if not isinstance(replacement, dict) or not isinstance(replacement.get('fichier'), str):
            continue
        item = files.get(replacement['fichier'])
        if item:
            item['type'] = 'nouveau'
            item['category'] = categories.get(str(replacement.get('label')), item['category'])
            item['label'] = f"📥 Nouveau document déposé — {item['label']}"
    return list(files.values())


@app.route("/admin/files/mark", methods=["POST"])
def admin_files_mark():
    if not require_admin():
        abort(403)

    data = request.json or {}
    cid = data.get("id")
    fname = data.get("filename")
    decision = data.get("decision")  # "conforme" ou "non_conforme"

    if not cid or not fname or decision not in ("conforme", "non_conforme"):
        return jsonify({"ok": False, "error": "paramètres invalides"}), 400

    conn = db()
    conn.execute('BEGIN IMMEDIATE')
    row = get_candidat(conn, cid)
    if not row:
        conn.close()
        return jsonify({"ok": False, "error": "candidat introuvable"}), 404

    verif = load_verif_docs(row)
    horodatage = datetime.now().strftime("%d/%m/%Y à %H:%M")

    # ✅ Marquer le document avec le label humain
    label_associe = ""
    for key, (field, label) in DOC_FIELDS.items():
        file_list = parse_list(row.get(field))
        if any(p.endswith(fname) for p in file_list):
            label_associe = label
            break

    verif[fname] = {
        "etat": decision,
        "horodatage": horodatage,
        "label": label_associe or "Pièce justificative"
    }

    cur = conn.cursor()

    # ❌ Si non conforme → supprimer physiquement le fichier
    if decision == "non_conforme":
        for key, (field, _) in DOC_FIELDS.items():
            file_list = parse_list(row.get(field))
            new_list = [p for p in file_list if not p.endswith(fname)]
            if len(new_list) != len(file_list):
                cur.execute(
                    f"UPDATE candidats SET {field}=?, updated_at=? WHERE id=?",
                    (json.dumps(new_list), datetime.now().isoformat(), cid)
                )
                try:
                    os.remove(os.path.join(UPLOAD_DIR, cid, fname))
                except FileNotFoundError:
                    pass

        # ✅ Mettre à jour le statut global
        cur.execute(
            "UPDATE candidats SET statut=?, verif_docs=?, updated_at=? WHERE id=?",
            ("docs_non_conformes", json.dumps(verif, ensure_ascii=False),
             datetime.now().isoformat(), cid)
        )

    else:
        # ✅ conforme → juste mise à jour
        cur.execute(
            "UPDATE candidats SET verif_docs=?, updated_at=? WHERE id=?",
            (json.dumps(verif, ensure_ascii=False), datetime.now().isoformat(), cid)
        )

    conn.commit()
    conn.close()

    log_event(row, "DOC_MARK", {"file": fname, "decision": decision})
    print(f"✅ Pièce {fname} marquée comme {decision}")
    return jsonify({"ok": True, "horodatage": horodatage})


# 💾 ROUTE : Fusionner les nouveaux fichiers dans les pièces normales
@app.route("/admin/files/merge", methods=["POST"])
def admin_files_merge():
    if not require_admin():
        abort(403)

    data = request.json or {}
    cid = data.get("id")
    if not cid:
        return jsonify({"ok": False, "error": "id manquant"}), 400

    conn = db()
    conn.execute('BEGIN IMMEDIATE')
    row = get_candidat(conn, cid)
    if not row:
        conn.close()
        return jsonify({"ok": False, "error": "candidat introuvable"}), 404

    # Charger le JSON meta existant
    try:
        meta = json.loads(row.get("replace_meta") or "{}")
        nouveaux = meta.get("nouveaux_fichiers", [])
        verif = load_verif_docs(row)
    except Exception:
        nouveaux = []
        verif = {}

    if not nouveaux:
        conn.close()
        return jsonify({"ok": False, "error": "aucun nouveau fichier"}), 400

    # Fusionner chaque nouveau fichier dans la bonne colonne
    for info in nouveaux:
        fname = info.get("fichier")
        label = info.get("label")
        if not fname:
            continue

        # Trouver la colonne correspondante selon le label
        for key, (col, label_ref) in DOC_FIELDS.items():
            if label_ref in label or label in label_ref:
                cur = conn.cursor()
                lst = parse_list(row.get(col))

                # 🧹 Supprime les anciens fichiers du même type
                prefix = fname.split("_")[0]
                lst = [p for p in lst if not os.path.basename(p).startswith(prefix)]

                # ➕ Ajoute la nouvelle version propre (avec le bon chemin)
                lst.append(os.path.join(UPLOAD_DIR, row["id"], fname))

                cur.execute(
                    f"UPDATE candidats SET {col}=?, updated_at=? WHERE id=?",
                    (json.dumps(lst, ensure_ascii=False), datetime.now().isoformat(), cid)
                )

                # 🧹 Remet le statut de ce fichier en "en_attente"
                verif[fname] = {
                    "etat": "en_attente",
                    "horodatage": datetime.now().strftime("%d/%m/%Y à %H:%M"),
                    "label": label
                }

                break

    # 🧩 Enregistrer le dictionnaire verif mis à jour et nettoyer replace_meta
    cur = conn.cursor()
    cur.execute(
        "UPDATE candidats SET nouveau_doc=0, replace_meta=?, verif_docs=?, updated_at=? WHERE id=?",
        ("{}", json.dumps(verif, ensure_ascii=False), datetime.now().isoformat(), cid)
    )

    # 🔄 Recharger la fiche pour nettoyage
    cur.execute("SELECT * FROM candidats WHERE id=?", (cid,))
    row = dict(cur.fetchone())

    # 🧽 Nettoyage des entrées orphelines dans verif_docs
    existing_files = []
    for key, (col, _) in DOC_FIELDS.items():
        existing_files += [os.path.basename(p) for p in parse_list(row.get(col))]

    verif_purged = {f: v for f, v in load_verif_docs(row).items() if f in existing_files}

    cur.execute(
        "UPDATE candidats SET verif_docs=?, updated_at=? WHERE id=?",
        (json.dumps(verif_purged, ensure_ascii=False), datetime.now().isoformat(), cid)
    )
    conn.commit()
    conn.close()

    return jsonify({"ok": True})


# =====================================================
# ✉️ NOTIFICATION DE DOCUMENTS NON CONFORMES
# =====================================================

@app.route("/admin/files/notify", methods=["POST"])
def admin_files_notify():
    return candidate_workflow_response("notify")

# =====================================================
# 📤 PAGE PUBLIQUE – RENVOI DE NOUVELLES PIÈCES
# =====================================================

@app.route("/replace-files", methods=["GET"])
def replace_files_form():
    token = request.args.get("token", "")
    sig = request.args.get("sig", "")
    if not verify_token(token, sig):
        abort(403)

    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM candidats WHERE replace_token=?", (token,))
    row = cur.fetchone()
    conn.close()
    if not row:
        abort(404)

    row = dict(row)
    meta = json.loads(row.get("replace_meta") or "{}")
    pieces = meta.get("pieces", [])
    commentaire = meta.get("commentaire", "")

    return render_template(
        "replace_files.html",
        title="Envoyer mes nouvelles pièces justificatives",
        pieces=pieces,
        commentaire=commentaire,
        token=token,
        sig=sig
    )


@app.route("/replace-files", methods=["POST"])
def replace_files_submit():
    token = request.form.get("token", "")
    sig = request.form.get("sig", "")
    if not verify_token(token, sig):
        abort(403)

    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM candidats WHERE replace_token=?", (token,))
    row = cur.fetchone()
    if not row:
        conn.close()
        abort(404)

    row = dict(row)

    # 🔁 Mise à jour du candidat : on sauvegarde les nouveaux fichiers dans replace_meta
    meta = json.loads(row.get("replace_meta") or "{}")
    nouveaux = []

    for field_name, (col_name, label) in DOC_FIELDS.items():
        files = request.files.getlist(field_name)
        prefix = FILE_PREFIX.get(field_name, field_name)

        # 📁 Dossier du candidat (même principe que save_files)
        cand_dir = os.path.join(UPLOAD_DIR, row["id"])
        os.makedirs(cand_dir, exist_ok=True)

        idx = 1
        for f in files:
            if not f or not f.filename:
                continue
            _, ext = os.path.splitext(secure_filename(f.filename))
            base = f"{prefix}_{row['id']}{'' if idx == 1 else f'_{idx}'}{ext.lower()}"
            dest = os.path.join(cand_dir, base)
            f.save(dest)
            nouveaux.append({"fichier": base, "label": label})
            idx += 1

    meta["nouveaux_fichiers"] = nouveaux

    cur.execute("""
        UPDATE candidats
        SET nouveau_doc=1,
            replace_meta=?,
            updated_at=?,
            statut=?
        WHERE id=?
    """, (
        json.dumps(meta, ensure_ascii=False),
        datetime.now().isoformat(),
        "preinscription",
        row["id"]
    ))
    conn.commit()
        # 🧹 Suppression automatique du badge relance si le candidat a renvoyé ses documents
    try:
        cur.execute("UPDATE candidats SET last_relance=NULL WHERE id=?", (row["id"],))
        conn.commit()
        print(f"🧹 Badge relance supprimé pour {row['prenom']} {row['nom']} (nouveaux docs reçus)")
    except Exception as e:
        print("⚠️ Erreur suppression badge relance (replace-files):", e)

    conn.close()

    # ✉️ Mail à l’admin
    admin_html = render_template(
        "mail_new_docs_admin.html",
        numero=row.get("numero_dossier", ""),
        nom=row.get("nom", ""),
        prenom=row.get("prenom", ""),
        fichiers=[n["fichier"] for n in nouveaux]
    )
    from_addr = os.getenv("MAIL_FROM", "ecole@integraleacademy.com")
    send_mail(from_addr, f"[ADMIN] Nouvelles pièces déposées ({row.get('numero_dossier')})", admin_html)

    log_event(row, "DOCS_RENVOYES", {"files": [n["fichier"] for n in nouveaux]})

    return render_template("replace_ok.html", title="Merci", fichiers=[n["fichier"] for n in nouveaux])








# =====================================================
# 📦 ROUTE : Télécharger toutes les pièces justificatives (ZIP)
# =====================================================

@app.route("/admin/files/download/<cid>")
def admin_files_download(cid):
    if not require_admin():
        abort(403)
    import zipfile, io

    conn = db()
    row = get_candidat(conn, cid)
    if not row:
        abort(404)
    conn.close()

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zipf:
        for key, (field, label) in DOC_FIELDS.items():
            file_list = parse_list(row.get(field))
            for path in file_list:
                if os.path.exists(path):
                    zipf.write(path, arcname=os.path.basename(path))
    buffer.seek(0)

    zip_name = f"pieces_{row.get('numero_dossier','')}.zip"
    return send_file(
        buffer,
        mimetype="application/zip",
        as_attachment=True,
        download_name=zip_name
    )




@app.route("/admin/status/<cid>")
def admin_status(cid):
    if not require_admin():
        abort(403)
    conn = db()
    row = get_candidat(conn, cid)
    conn.close()
    if not row:
        return jsonify({"ok": False, "error": "not found"}), 404
    return jsonify({"ok": True, "statut": row.get("statut")})


# ---------------- Confirmation ----------------

def verify_token(query_token, query_sig):
    import hmac
    if not query_token or len(query_token) > 512 or not re.fullmatch(r'[0-9a-f]{64}', query_sig or ''):
        return False
    return hmac.compare_digest(sign_token(query_token), query_sig) or verify_legacy_link(db, query_token, query_sig)


@app.route("/confirm-inscription", methods=["GET", "POST"])
def confirm_inscription():

    # -------------------- GET --------------------
    if request.method == "GET":
        token = request.args.get("token", "")
        sig = request.args.get("sig", "")

        if not verify_token(token, sig):
            abort(403)

        conn = db()
        cur = conn.cursor()
        cur.execute("SELECT * FROM candidats WHERE token_confirm=?", (token,))
        row = cur.fetchone()

        if not row:
            abort(404)

        row = dict(row)

        # 🛑 L'utilisateur a déjà confirmé son inscription
        if row.get("statut") == "confirmee":
            return render_template(
                "confirm_inscription.html",
                title="Inscription déjà confirmée",
                row=row,
                token=token,
                sig=sig,
                deja=True
            )

        # 🎓 Nom complet du BTS
        bts_label = BTS_LABELS.get(
            (row.get("bts") or "").strip().upper(),
            program_name(row.get("bts"))
        )

        return render_template(
            "confirm_inscription.html",
            title="Confirmer mon inscription",
            row=row,
            token=token,
            sig=sig,
            bts_label=bts_label
        )


    # -------------------- POST --------------------
    token = request.form.get("token", "")
    sig = request.form.get("sig", "")

    if not verify_token(token, sig):
        abort(403)

    c1 = request.form.get("c1") == "on"
    c2 = request.form.get("c2") == "on"
    c3 = request.form.get("c3") == "on"

    if not (c1 and c2 and c3):
        flash("Merci de cocher les 3 cases obligatoires.", "error")
        return redirect(request.referrer or url_for("index"))

    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM candidats WHERE token_confirm=?", (token,))
    row = dict(cur.fetchone())

    # ➕ Mise à jour du statut
    cur.execute(
        "UPDATE candidats SET statut='confirmee', date_confirmee=COALESCE(NULLIF(date_confirmee,''),CURRENT_TIMESTAMP), updated_at=? WHERE id=?",
        (datetime.now().isoformat(), row["id"])
    )
    conn.commit()

    # 🧹 Suppression badge relance
    try:
        cur.execute("UPDATE candidats SET last_relance=NULL WHERE id=?", (row["id"],))
        conn.commit()
    except Exception as e:
        print("⚠️ Erreur suppression badge relance :", e)

    # ---------------------- MAILS ----------------------
    mode_raw = (row.get("mode") or "").lower()

    if "pres" in mode_raw:
        mode_label = "En présentiel (Puget sur Argens, Var)"
    else:
        mode_label = "100% en ligne à distance en visioconférence ZOOM"

    # 👉 Construire lien espace candidat
    lien_espace = candidate_dossier_url(row.get("slug_public"))

    html = mail_html(
        "inscription_confirmee",
        rentree_annee=candidate_year(row),
        program_code=row.get("bts"),
        prenom=row.get("prenom", ""),
        bts_label=BTS_LABELS.get((row.get("bts") or "").strip().upper(), program_name(row.get("bts"))),
        numero_dossier=row.get("numero_dossier", ""),
        form_nom=row.get("nom", ""),
        form_prenom=row.get("prenom", ""),
        form_email=row.get("email", ""),
        form_tel=row.get("tel", ""),
        form_mode_label=mode_label,
        lien_espace=lien_espace   # 👈 ESSENTIEL
    )
    send_dossier_mail(row, "Inscription confirmée – Intégrale Academy", html, "inscription_confirmee")

    log_event(row, "STATUT_CHANGE", {"statut": "confirmee"})

    return render_template("confirm_ok.html", title="Inscription confirmée")





@app.route("/reconfirm")
def reconfirm():
    token = request.args.get("token",""); sig = request.args.get("sig","")
    if not verify_token(token, sig): abort(403)
    conn = db(); cur = conn.cursor()
    cur.execute("SELECT * FROM candidats WHERE token_reconfirm=?", (token,))
    row = cur.fetchone()
    if not row: abort(404)
    row = dict(row)
    cur.execute(
        "UPDATE candidats SET statut='reconfirmee', date_reconfirmee=COALESCE(NULLIF(date_reconfirmee,''),CURRENT_TIMESTAMP), updated_at=? WHERE id=?",
        (datetime.now().isoformat(), row["id"])
    )
    conn.commit()

    # 📱 SMS reconfirmation validée
    tel = (row.get("tel", "") or "").replace(" ", "")
    if tel.startswith("0"):
        tel = "+33" + tel[1:]
    msg = sms_text(
    "reconfirmation_validee",
    prenom=row.get("prenom", ""),
    bts_label=BTS_LABELS.get((row.get("bts") or "").strip().upper(), program_name(row.get("bts")))
)

    send_sms_brevo(tel, msg)
    log_event(row, "SMS_ENVOYE", {"type": "reconfirmation_validee", "tel": tel})


    log_event(row, "STATUT_CHANGE", {"statut": "reconfirmee"})
    return render_template("reconfirm_ok.html", title="Merci ❤️")

# =====================================================
# 🔁 PAGE PUBLIQUE – Reconfirmation manuelle (avec bouton)
# =====================================================

@app.route("/reconfirm-page")
def reconfirm_page():
    token = request.args.get("token", "")
    sig = request.args.get("sig", "")
    if not verify_token(token, sig):
        abort(403)

    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM candidats WHERE token_reconfirm=?", (token,))
    row = cur.fetchone()
    conn.close()
    if not row:
        abort(404)

    row = dict(row)
    prenom = row.get("prenom", "")
    bts_label = BTS_LABELS.get((row.get("bts") or "").strip().upper(), program_name(row.get("bts")))

    return render_template(
        "reconfirm.html",
        prenom=prenom,
        bts_label=bts_label,
        token=token,
        sig=sig,
        title="Confirmer ma présence à la rentrée"
    )


@app.route("/reconfirm-validate", methods=["POST"])
def reconfirm_validate():
    token = request.form.get("token", "")
    sig = request.form.get("sig", "")
    if not verify_token(token, sig):
        abort(403)

    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM candidats WHERE token_reconfirm=?", (token,))
    row = cur.fetchone()
    if not row:
        conn.close()
        abort(404)

    row = dict(row)
    cur.execute(
        "UPDATE candidats SET statut='reconfirmee', date_reconfirmee=COALESCE(NULLIF(date_reconfirmee,''),CURRENT_TIMESTAMP), updated_at=? WHERE id=?",
        (datetime.now().isoformat(), row["id"])
    )
    conn.commit()

    # 🧹 Suppression automatique du badge relance après reconfirmation
    try:
        cur.execute("UPDATE candidats SET last_relance=NULL WHERE id=?", (row["id"],))
        conn.commit()
        print(f"🧹 Badge relance supprimé pour {row['prenom']} {row['nom']} (reconfirmation)")
    except Exception as e:
        print("⚠️ Erreur suppression badge relance (reconfirm-validate):", e)


    conn.close()

    # ✉️ Mail confirmation reconfirmation
    html = mail_html(
        "reconfirmation_validee",
        rentree_annee=candidate_year(row),
        program_code=row.get("bts"),
        prenom=row.get("prenom", ""),
        bts_label=BTS_LABELS.get((row.get("bts") or "").strip().upper(), program_name(row.get("bts")))
    )
    send_dossier_mail(row, "Reconfirmation validée ✅", html, "reconfirmation_validee")

    # 📱 SMS reconfirmation validée
    tel = (row.get("tel", "") or "").replace(" ", "")
    if tel.startswith("0"):
        tel = "+33" + tel[1:]
    msg = sms_text(
        "reconfirmation_validee",
        rentree_annee=candidate_year(row),
        program_code=row.get("bts"),
        prenom=row.get("prenom", ""),
        bts_label=BTS_LABELS.get((row.get("bts") or "").strip().upper(), program_name(row.get("bts")))
    )
    send_sms_brevo(tel, msg)

    log_event(row, "STATUT_CHANGE", {"statut": "reconfirmee"})
    log_event(row, "SMS_ENVOYE", {"type": "reconfirmation_validee", "tel": tel})

    return render_template("reconfirm_ok.html", prenom=row.get("prenom", ""), bts_label=row.get("bts"))



@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

# ------------------------------------------------------------
# 📊 API publique : /data.json
#    → Sert au tableau de bord principal pour afficher le nombre
#      de candidatures à traiter en temps réel.
# ------------------------------------------------------------
@app.route("/data.json")
def data_json():
    try:
        conn = db()
        cur = conn.cursor()
        cur.execute("SELECT statut FROM candidats WHERE bts_duplicate_of IS NULL")
        rows = [r[0] for r in cur.fetchall()]

        # 🔍 Comptage : uniquement les statuts "candidature à traiter"
        a_traiter = len([s for s in rows if not s or s == "preinscription" or s.lower().startswith("pré")])

        payload = {"a_traiter": a_traiter, "total": len(rows)}
        headers = {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*"
        }
        return json.dumps(payload, ensure_ascii=False), 200, headers

    except Exception as e:
        print("❌ Erreur /data.json :", e)
        return json.dumps({"error": str(e)}), 500, {"Access-Control-Allow-Origin": "*"}

# =====================================================
# 👁️ ROUTE : Prévisualiser une pièce justificative
# =====================================================
@app.route("/uploads/<path:filename>")
def preview_upload(filename):
    # Keep historical admin links working through the same private viewer.
    if not require_admin():
        abort(403)
    filename = os.path.basename(filename)
    if not filename or filename in ('.', '..') or '\\' in filename:
        abort(404)
    with closing(db()) as conn:
        rows = [dict(row) for row in conn.execute('SELECT * FROM candidats')]
    for row in rows:
        path = os.path.join(UPLOAD_DIR, row['id'], filename)
        listed = any(filename == os.path.basename(stored)
                     for field, _ in DOC_FIELDS.values()
                     for stored in parse_list(row.get(field)) if isinstance(stored, str))
        if os.path.isfile(path) or listed:
            return redirect(url_for('admin_candidate_document', cid=row['id'], filename=filename))
    abort(404)


# =====================================================
# 🧹 NETTOYAGE AUTOMATIQUE DES DOSSIERS ORPHELINS
# =====================================================
def cleanup_orphan_folders():
    print("🧹 Vérification des dossiers orphelins dans /uploads...")
    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT id FROM candidats")
    valid_ids = {r[0] for r in cur.fetchall()}
    conn.close()

    import shutil
    removed = 0

    for f in os.listdir(UPLOAD_DIR):
        full = os.path.join(UPLOAD_DIR, f)
        if os.path.isdir(full) and f not in valid_ids:
            try:
                shutil.rmtree(full)
                removed += 1
            except Exception as e:
                print(f"⚠️ Impossible de supprimer {f}: {e}")

    if removed:
        print(f"✅ {removed} dossier(s) orphelin(s) supprimé(s) du répertoire uploads.")
    else:
        print("✅ Aucun dossier orphelin trouvé.")


# Lancer le nettoyage une fois au démarrage
with app.app_context():
    cleanup_orphan_folders()

with app.app_context():
    ensure_souhaite_accompagnement_field()


print("🚀 Application Flask démarrée – gestion CNAPS & pièces justificatives OK")

@app.route("/admin/clear-db", methods=["POST"])
def admin_clear_db():
    if not require_admin():
        abort(403)

    conn = db()
    ensure_promotions_schema(conn)
    cur = conn.cursor()
    # Supprimer tous les candidats et logs
    cur.execute("DELETE FROM student_promotions")
    cur.execute("DELETE FROM student_promotion_history")
    cur.execute("DELETE FROM candidats")
    cur.execute("DELETE FROM logs")
    conn.commit()
    conn.close()

    # 🧹 Supprimer tous les sous-dossiers candidats dans /uploads
    try:
        import shutil
        for f in os.listdir(UPLOAD_DIR):
            full = os.path.join(UPLOAD_DIR, f)
            if os.path.isdir(full):
                shutil.rmtree(full)
            elif os.path.isfile(full):
                os.remove(full)
    except Exception as e:
        print("⚠️ Erreur suppression fichiers :", e)

    flash("Base de données et fichiers effacés ✅", "success")
    return redirect(url_for("admin"))

    # =====================================================
# 🧩 AJOUT DU SLUG PUBLIC (IDENTIFIANT UNIQUE)
# =====================================================
def ensure_slug_public():
    conn = db()
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(candidats)")
    cols = [r[1] for r in cur.fetchall()]
    if "slug_public" not in cols:
        print("🧩 Ajout de la colonne slug_public...")
        cur.execute("ALTER TABLE candidats ADD COLUMN slug_public TEXT DEFAULT ''")
        conn.commit()

    # Génération automatique d’un slug pour les candidats sans identifiant public
    cur.execute("SELECT id, slug_public FROM candidats")
    rows = cur.fetchall()
    for cid, slug in rows:
        if not slug:
            new_slug = uuid.uuid4().hex[:10]
            cur.execute("UPDATE candidats SET slug_public=? WHERE id=?", (new_slug, cid))
    conn.commit()
    conn.close()

with app.app_context():
    ensure_slug_public()

    # =====================================================
# 👤 PAGE PUBLIQUE – ESPACE CANDIDAT
# =====================================================
@app.route("/espace/<slug>")
def espace_candidat(slug):
    with closing(db()) as conn:
        if slug is None:  # Read-only student consultation by the administration.
            row = get_candidat(conn, g.student_preview['candidate_id'])
        else:
            row = conn.execute("SELECT * FROM candidats WHERE slug_public=?", (slug,)).fetchone()
        if not row:
            abort(404)
        if dict(row).get('bts_duplicate_of'):
            # Both original receipt links keep showing one current admission decision.
            original = get_candidat(conn, row['bts_duplicate_of'])
            if not original or any(original[key] != row[key] for key in ('nom','prenom','date_naissance','email')):
                return redirect(url_for('candidate_login'))
            row = original
        return render_candidate_portal(conn, dict(row), slug=slug)


@app.get('/consultation-candidat/<cid>')
def admin_candidate_portal(cid):
    if not require_admin():
        abort(403)
    with closing(db()) as conn:
        row = get_candidat(conn, cid)
        if not row:
            abort(404)
        g.student_portal_path = '/espace/mon-dossier'
        return render_candidate_portal(conn, row, admissions_preview=True)


def render_candidate_portal(conn, row, slug=None, admissions_preview=False):
    statut = (row.get('statut') or '').lower()
    commentaire = row.get('commentaires') or ''
    code = (row.get('bts') or '').strip().upper()
    row['bts_label'] = BTS_PROGRAMS.get(code, program_name(code))
    journey = admission_journey(conn, row)

    explications = {
        "preinscription": "Nous avons reçu ta candidature. L’équipe des admissions analyse ton dossier.",
        "validee": "Ta candidature est validée. Dès que tu reçois le lien de l’équipe des admissions, tu peux confirmer ton inscription.",
        "confirmee": "Ton inscription est confirmée. Ton espace étudiant est ouvert.",
        "rentree": "Bienvenue à Intégrale Academy. Retrouve tes cours et ton planning dans ton espace étudiant.",
        "reconf_en_cours": "Confirme que tu souhaites toujours nous rejoindre depuis le lien reçu par e-mail.",
        "reconfirmee": "Ta présence à la rentrée est confirmée. À très bientôt !",
        "docs_non_conformes": "Certains documents doivent être remplacés ou complétés. Consulte ton e-mail pour les transmettre.",
        "annulee": "Ta candidature a été annulée. Notre équipe reste disponible si tu souhaites faire le point.",
    }

    explication_statut = explications.get(statut, "Retrouve ici le suivi de ta candidature.")

    student_preview = bool(getattr(g, 'student_preview', None))
    identity = None
    if student_preview or (journey['enrolled'] and not admissions_preview):
        identity = get_authenticated_student(app, db)
    own_session = identity and identity['candidate_id'] == row['id']
    is_student_space = bool(own_session and (student_preview or request.args.get('vue') == 'etudiant'))
    portal_today = student_overview = student_url = None
    if is_student_space:
        capture_planning_revision('student', 'today', row['id'])
        portal_today = get_portal_today(conn, 'student', row['id'])
        student_overview = student_home_summary(conn, identity)
        student_hub.decorate_week(portal_today)
        student_overview.update(student_hub.overview(conn, row, student_overview.pop('events'), details=True))
    elif journey['enrolled']:
        if admissions_preview:
            student_url = url_for('admin_espace_candidat', cid=row['id'])
        else:
            student_url = url_for('student_dashboard' if own_session else 'candidate_login')

    photo_url = None
    if parse_list(row.get('fichiers_photo')):
        photo_url = (url_for('candidate_photo', slug=slug) if slug is not None
                     else url_for('admin_candidate_photo', cid=row['id']))
    portal_label = 'étudiant' if is_student_space else 'candidat'
    response = app.make_response(render_template(
        "espace_candidat.html",
        title=f"Mon espace {portal_label} · Intégrale Academy",
        portal_label=portal_label, is_student_space=is_student_space, adviser=BTS_ADVISER,
        student_session=identity if is_student_space else None, admissions_preview=admissions_preview,
        journey=journey, student_url=student_url,
        aps_choice=mos_aps.find_session(row.get("aps_session")) if code == "MOS" and row.get("aps_souhaitee") else None,
        row=row,
        portal_today=portal_today,
        student_overview=student_overview,
        statut=statut,
        explication_statut=explication_statut,
        commentaire=commentaire,
        candidate_photo_url=photo_url
    ))
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.vary.add('Cookie')
    return response


def _candidate_photo_response(row):
    return photo_response(row, UPLOAD_DIR, db)


@app.get('/admin/candidat/<cid>/photo')
def admin_candidate_photo(cid):
    if not require_admin(): abort(403)
    with closing(db()) as conn:
        row = get_candidat(conn, cid)
    return photo_response(row, UPLOAD_DIR, db, original=request.args.get("original") == "1")


@app.get('/espace/<slug>/photo')
def candidate_photo(slug):
    with closing(db()) as conn:
        row = conn.execute('SELECT * FROM candidats WHERE slug_public=?', (slug,)).fetchone()
    return _candidate_photo_response(row)




    # =====================================================
# 👁️ LIEN DIRECT DEPUIS L’ADMIN VERS L’ESPACE CANDIDAT
# =====================================================
@app.route("/admin/candidat/<cid>/espace")
def admin_espace_candidat(cid):
    if not require_admin():
        abort(403)

    return redirect(url_for('espace_candidat', preview_cid=cid))


register_student_preview(app, db, require_admin)

# =====================================================
# 🔁 RECONFIRMATION MANUELLE D'INSCRIPTION (depuis admin)
# =====================================================
@app.route("/admin/reconfirm/<cid>", methods=["POST"])
def admin_reconfirm(cid):
    return candidate_workflow_response("reconfirm", cid)


# =====================================================
# 🌐 GESTION DU PORTAIL – OUVERT / FERMÉ
# =====================================================

PORTAL_FILE = os.path.join(DATA_DIR, "portal.json")

def get_portal_status():
    """Lit le statut du portail (open/closed + message)"""
    if not os.path.exists(PORTAL_FILE):
        return {"status": "open", "message": "Candidatures ouvertes"}
    try:
        with open(PORTAL_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"status": "open", "message": "Candidatures ouvertes"}

def set_portal_status(status, message):
    """Met à jour le statut du portail"""
    data = {"status": status, "message": message}
    with open(PORTAL_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

# =====================================================
# 🔐 GESTION PORTAIL (Ouvrir / Fermer les inscriptions)
# =====================================================

PORTAL_FILE = os.path.join(DATA_DIR, "portal.json")

def load_portal_status():
    """Charge l'état actuel du portail (ou valeurs par défaut)."""
    if os.path.exists(PORTAL_FILE):
        with open(PORTAL_FILE, "r", encoding="utf-8") as f:
            try:
                return json.load(f)
            except json.JSONDecodeError:
                pass
    return {"status": "open", "message": "", "comment": ""}


# =====================================================
# 🌐 API – GESTION DU PORTAIL (État ouvert/fermé)
# =====================================================

@app.route("/get_portal_status")
def api_get_portal_status():
    """
    🔎 Route API pour récupérer l’état actuel du portail
    (utilisé par l’admin.js pour afficher le statut et le message).
    """
    data = load_portal_status()
    data.update(scheduled=not campaign_is_open(), opening=OPENING_LABEL, effective_open=admissions_available())
    return jsonify(data)


@app.route("/set_portal_status", methods=["POST"])
def api_set_portal_status():
    """
    💾 Route API pour modifier le statut du portail
    (open / closed) + message + commentaire.
    """
    if not require_admin():
        return jsonify(ok=False, error="Authentification administrateur requise."), 403
    data = request.get_json() or {}
    status = data.get("status", "open")
    if status not in ("open", "closed"):
        return jsonify(ok=False, error="Statut invalide."), 400
    message = data.get("message", "")
    comment = data.get("comment", "")  # 🗒️ Nouveau champ commentaire

    # Enregistre le tout dans /data/portal.json
    with open(PORTAL_FILE, "w", encoding="utf-8") as f:
        json.dump(
            {"status": status, "message": message, "comment": comment, "campaign_year": ADMISSION_YEAR},
            f,
            ensure_ascii=False,
            indent=2
        )

    print(f"✅ Portail mis à jour → {status.upper()} ({message})")
    if comment:
        print(f"🗒️ Commentaire : {comment}")

    return jsonify({"ok": True, "status": status, "message": message, "comment": comment})


# =====================================================
# ✉️📱 ADMIN – RENVOI MAILS (mail + SMS) — VERSION CORRIGÉE
# =====================================================
@app.route("/admin/resend_mail_sms/<cid>", methods=["POST"])
def admin_resend_mail_sms(cid):
    return candidate_workflow_response("resend", cid)



# =====================================================
# 🔔 RELANCES (mail + SMS) — VERSION CORRIGÉE
# =====================================================
@app.route("/admin/relance/<cid>", methods=["POST"])
def admin_relance(cid):
    return candidate_workflow_response("remind", cid)



def _send_relance_candidature_validee(cur, row):
    """Envoie la même relance que le bouton individuel pour une candidature validée."""
    row = dict(row)
    cid = row["id"]
    prenom = row.get("prenom") or ""
    email = row.get("email") or ""
    tel = row.get("tel") or ""
    bts_label = row.get("bts") or ""

    token = row.get("token_confirm")
    now_iso = datetime.now().isoformat()
    if not token:
        token = new_token()
        cur.execute(
            "UPDATE candidats SET token_confirm=?, updated_at=? WHERE id=?",
            (token, now_iso, cid)
        )
        row["token_confirm"] = token

    base_url = os.getenv("BASE_URL", "https://inscriptionsbts.onrender.com").rstrip("/")
    lien_confirmation = f"{base_url}/confirm-inscription?token={token}&sig={sign_token(token)}"

    from mail_templates import mail_html
    from utils import get_mail_context
    from sms_templates import sms_text
    from utils import send_mail, send_sms_brevo

    ctx = get_mail_context(row, lien_espace=lien_confirmation)
    ctx["bts_label"] = BTS_LABELS.get(ctx["bts_label"], ctx["bts_label"])
    ctx["lien_confirmation"] = lien_confirmation

    mail_html_content = mail_html("relance_candidature_validee", **ctx)
    mail_id = send_mail(
        email,
        "Relance – Confirmez votre inscription en BTS en alternance",
        mail_html_content
    )

    tel_fmt = str(tel).strip().replace(" ", "")
    if tel_fmt.startswith("0"):
        tel_fmt = "+33" + tel_fmt[1:]

    sms_id = send_sms_brevo(
        tel_fmt,
        sms_text(
            "relance_candidature_validee",
            prenom=prenom,
            bts_label=bts_label,
            lien_espace=lien_confirmation
        )
    )

    cur.execute(
        "INSERT INTO logs (cid, type, payload, created_at) VALUES (?, ?, ?, datetime('now','localtime'))",
        (cid, "RELANCE_ENVOYEE", f"candidature_validee / mail_id: {mail_id} / sms_id: {sms_id}")
    )
    cur.execute(
        "UPDATE candidats SET last_relance=?, updated_at=? WHERE id=?",
        (datetime.now().isoformat(), datetime.now().isoformat(), cid)
    )

    return mail_id, sms_id


# =====================================================
# 🧮 COMPTE LES CANDIDATS "Candidature validée"
# =====================================================
@app.route("/admin/count_validated_applications")
def admin_count_validated_applications():
    if not require_admin():
        return jsonify(ok=False, error="Non autorisé"), 403

    try:
        conn = db()
        count = len(campaign_rows("validee"))
        conn.close()
        return jsonify(ok=True, count=count)
    except Exception as e:
        print("Erreur count_validated_applications:", e)
        return jsonify(ok=False, error=str(e)), 500


# =====================================================
# 🔔 RELANCE TOUTES LES CANDIDATURES VALIDÉES
# =====================================================
@app.route("/admin/relance_all_validated", methods=["POST"])
def admin_relance_all_validated():
    return candidate_workflow_response("bulk-remind")


# =====================================================
# 🧮 COMPTE LES CANDIDATS "Inscription confirmée"
# =====================================================
@app.route("/admin/count_confirmed")
def admin_count_confirmed():
    if not require_admin():
        return jsonify(ok=False, error="Non autorisé"), 403
    try:
        conn = db()
        count = len(campaign_rows("confirmee"))
        conn.close()
        return jsonify(ok=True, count=count)
    except Exception as e:
        print("Erreur count_confirmed:", e)
        return jsonify(ok=False, error=str(e)), 500


# =====================================================
# 📢 ENVOI DE RECONFIRMATION À TOUS LES CANDIDATS "Inscription confirmée"
# =====================================================
@app.route("/admin/reconfirm_all", methods=["POST"])
def admin_reconfirm_all():
    return candidate_workflow_response("bulk-reconfirm")


# =====================================================
# 🔔 MONITORING AUTOMATIQUE DE L'API BREVO
# =====================================================
import threading
import time
import requests

LAST_BREVO_ALERT = 0  # timestamp de la dernière alerte envoyée


def send_alert_brevo(message):
    """Envoie une alerte par Gmail (indépendant de Brevo)"""
    global LAST_BREVO_ALERT

    # Anti-spam : pas plus d'une alerte toutes les 30 minutes
    if time.time() - LAST_BREVO_ALERT < 1800:
        print("⏳ Alerte déjà envoyée il y a moins de 30 minutes, on ignore.")
        return

    LAST_BREVO_ALERT = time.time()

    try:
        # 📌 On utilise Gmail SMTP ici, jamais Brevo
        from utils import send_mail_gmail

        html = brevo_alert_html(message, datetime.now())

        send_mail_gmail(
            "gestion@integraleacademy.com",
            "⚠️ ALERTE CRITIQUE – Échec API Brevo",
            html
        )

        print("🚨 Alerte envoyée à gestion@integraleacademy.com via Gmail (OK)")

    except Exception as e:
        print("❌ Impossible d'envoyer l'alerte Gmail :", e)


def check_brevo_health():
    """Teste la disponibilité de l'API Brevo toutes les 5 minutes"""
    while True:
        try:
            print("🔎 Vérification API Brevo...")

            api_key = os.getenv("BREVO_API_KEY", "")

            headers = {
                "api-key": api_key,
                "Content-Type": "application/json"
            }

            # petit appel simple à l'API Brevo
            r = requests.get("https://api.brevo.com/v3/account", headers=headers, timeout=10)

            if r.status_code != 200:
                msg = f"API Brevo en erreur : {r.status_code} – {r.text}"
                print("❌", msg)
                send_alert_brevo(msg)
            else:
                print("🟢 API Brevo OK")

        except Exception as e:
            msg = f"Erreur critique Brevo : {str(e)}"
            print("❌", msg)
            send_alert_brevo(msg)

        time.sleep(300)  # 5 minutes


# 🚀 Démarrage du monitoring Brevo
if os.getenv('BREVO_HEALTH_MONITOR', '1') == '1':
    monitor_thread = threading.Thread(target=check_brevo_health, daemon=True)
    monitor_thread.start()

@app.route("/brevo/status")
def brevo_status():
    """Retourne l'état actuel de Brevo"""
    import requests
    api_key = os.getenv("BREVO_API_KEY", "")

    try:
        r = requests.get(
            "https://api.brevo.com/v3/account",
            headers={"api-key": api_key, "Content-Type": "application/json"},
            timeout=5
        )
        if r.status_code == 200:
            return {"status": "ok"}
        else:
            return {"status": "error", "code": r.status_code}
    except:
        return {"status": "error", "code": "exception"}

@app.route("/admin/stats")
def admin_stats():
    response = api_kpi()
    return jsonify(ok=True, stats=response.get_json())



# =====================================================
# 📩 ENVOI MANUEL DU MAIL APS (bouton dans l’admin)
# =====================================================
@app.route("/admin/send_mail_aps/<cid>", methods=["POST"])
def admin_send_mail_aps(cid):
    return candidate_workflow_response("aps", cid)

from flask import send_from_directory

@app.route('/sw.js')
def sw():
    return send_from_directory('.', 'sw.js', mimetype='application/javascript')

@app.route('/brevo-frame.html')
def brevo_frame():
    return send_from_directory('.', 'brevo-frame.html', mimetype='text/html')


# =====================================================
# 🇬🇧 VOYAGE À LONDRES
# =====================================================
VOYAGE_DIR = os.path.join(DATA_DIR, "voyage_londres")
os.makedirs(VOYAGE_DIR, exist_ok=True)
VOYAGE_CONVENTIONS = ("À faire", "Éditée", "Signée", "Transmise OPCO")
VOYAGE_CATEGORIES = ("Accord de prise en charge OPCO", "Convention signée", "Passeport", "Billet", "Hébergement", "Autre")
VOYAGE_EXTENSIONS = {"pdf", "jpg", "jpeg", "png", "doc", "docx"}

def migrate_voyage_londres():
    """Migration idempotente, également livrée sous migrations/001_voyage_londres.sql."""
    conn = db()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS voyage_londres_inscriptions (
      id TEXT PRIMARY KEY, candidat_id TEXT NOT NULL UNIQUE,
      statut TEXT NOT NULL DEFAULT 'active' CHECK(statut IN ('active','annulee')),
      convention TEXT NOT NULL DEFAULT 'À faire', opco INTEGER NOT NULL DEFAULT 0,
      billet INTEGER NOT NULL DEFAULT 0, hebergement INTEGER NOT NULL DEFAULT 0,
      passeport INTEGER NOT NULL DEFAULT 0, numero_passeport TEXT,
      passeport_delivrance TEXT, passeport_expiration TEXT,
      immigration INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL, cancelled_at TEXT,
      FOREIGN KEY(candidat_id) REFERENCES candidats(id) ON DELETE RESTRICT);
    CREATE TABLE IF NOT EXISTS voyage_londres_documents (
      id TEXT PRIMARY KEY, inscription_id TEXT NOT NULL, categorie TEXT NOT NULL,
      nom_original TEXT NOT NULL, nom_stockage TEXT NOT NULL UNIQUE,
      mime_type TEXT NOT NULL, taille INTEGER NOT NULL, created_at TEXT NOT NULL,
      FOREIGN KEY(inscription_id) REFERENCES voyage_londres_inscriptions(id) ON DELETE CASCADE);
    CREATE INDEX IF NOT EXISTS idx_voyage_statut ON voyage_londres_inscriptions(statut);
    """)
    conn.commit(); conn.close()

migrate_voyage_londres()
register_london_mobility(app, db, lambda: VOYAGE_DIR, require_admin, log_event)

def _voyage_guard(api=True):
    if session.get("admin_ok"): return None
    return (jsonify(ok=False, error="Authentification administrateur requise"), 403) if api else redirect(url_for("login"))

def _csrf_token():
    if not session.get("voyage_csrf"): session["voyage_csrf"] = uuid.uuid4().hex
    return session["voyage_csrf"]

def _voyage_csrf():
    token = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token")
    return bool(token and token == session.get("voyage_csrf"))

def _voyage_rows(conn):
    return [dict(r) for r in conn.execute("""SELECT v.*, c.nom, c.prenom, c.email, c.tel,c.mode,c.bts,
      (SELECT COUNT(*) FROM voyage_londres_documents d WHERE d.inscription_id=v.id) document_count
      FROM voyage_londres_inscriptions v JOIN candidats c ON c.id=v.candidat_id
      ORDER BY CASE v.statut WHEN 'active' THEN 0 ELSE 1 END, c.nom COLLATE NOCASE, c.prenom COLLATE NOCASE""")]

def _canonical_voyage_convention(value):
    """Mappe les libellés historiques de convention vers les quatre statuts affichés."""
    key = re.sub(r"[^a-z0-9]+", "-", _normalize(str(value or "")).lower()).strip("-")
    aliases = {
        "a-faire": "À faire", "a-fair": "À faire", "faire": "À faire",
        "editee": "Éditée", "edite": "Éditée", "edition": "Éditée",
        "signee": "Signée", "signe": "Signée",
        "transmise-opco": "Transmise OPCO", "transmis-opco": "Transmise OPCO",
        "transmise-a-l-opco": "Transmise OPCO", "envoyee-opco": "Transmise OPCO",
    }
    return aliases.get(key, "À faire")

def _voyage_public_row(row):
    r = dict(row)
    r["has_london_sheet"] = r.get('bts') in BTS_LABELS and r.get('mode') == 'presentiel'
    r["convention"] = _canonical_voyage_convention(r.get("convention"))
    number = r.pop("numero_passeport", None) or ""
    r["passeport_masque"] = ("••••" + number[-4:]) if number else ""
    return r

@app.route("/admin/voyage-londres")
def voyage_londres():
    denied = _voyage_guard(False)
    if denied: return denied
    return render_template("voyage_londres.html", title="Gestion du voyage à Londres", csrf_token=_csrf_token())

@app.route("/admin/voyage-londres/api/inscriptions")
def voyage_londres_list():
    denied = _voyage_guard()
    if denied: return denied
    from london_workflow import annotate_participants
    from london_roster import roster
    with closing(db()) as conn:
        conn.execute('BEGIN')
        rows=[_voyage_public_row(r) for r in _voyage_rows(conn)]
        annotate_participants(conn,rows)
        group = roster(conn)
        for row in rows:
            row.update(group.pop(row['candidat_id']))
    response = jsonify(ok=True, inscriptions=rows, suggestions=list(group.values()))
    response.headers['Cache-Control'] = 'private, no-store'
    return response

@app.post("/admin/voyage-londres/api/completer")
def voyage_londres_complete():
    denied = _voyage_guard()
    if denied: return denied
    if not _voyage_csrf(): return jsonify(ok=False, error="Jeton CSRF invalide"), 400
    body = request.get_json(silent=True)
    ids = body.get('ids') if isinstance(body, dict) else None
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 500
            or not all(isinstance(cid, str) and 0 < len(cid) <= 128 for cid in ids)
            or len(set(ids)) != len(ids)):
        return jsonify(ok=False, error="Sélection d’étudiants invalide."), 400
    from london_roster import add_missing
    with closing(db()) as conn:
        count = add_missing(conn, ids)
    if count is None:
        return jsonify(ok=False, error="Les dossiers ont changé. Vérifiez la liste actualisée avant de continuer."), 409
    return jsonify(ok=True, added=count)

@app.route("/admin/voyage-londres/api/recherche")
def voyage_londres_search():
    denied = _voyage_guard()
    if denied: return denied
    q = re.sub(r"[\s\-]+", "", _normalize(request.args.get("q", "")).lower())
    if not q: return jsonify(ok=True, personnes=[])
    conn=db(); candidates=[]
    for row in conn.execute("""SELECT c.id,c.nom,c.prenom,c.email,c.mode,v.id inscription_id,v.statut
      FROM candidats c LEFT JOIN voyage_londres_inscriptions v ON v.candidat_id=c.id
      WHERE c.bts_duplicate_of IS NULL ORDER BY c.nom,c.prenom"""):
        item=dict(row)
        names = [re.sub(r"[\s\-]+", "", _normalize(item[k] or '').lower()) for k in ('nom','prenom')]
        if q in ''.join(names) or q in ''.join(reversed(names)): candidates.append(item)
        if len(candidates) == 20: break
    conn.close(); return jsonify(ok=True, personnes=candidates)

@app.route("/admin/voyage-londres/api/inscriptions", methods=["POST"])
def voyage_londres_create():
    denied=_voyage_guard()
    if denied:return denied
    if not _voyage_csrf(): return jsonify(ok=False,error="Jeton CSRF invalide"),400
    data=request.get_json(silent=True) or {}; cid=str(data.get("candidat_id", ""))
    conn=db(); person=conn.execute("SELECT id FROM candidats WHERE id=?",(cid,)).fetchone()
    if not person: conn.close(); return jsonify(ok=False,error="Personne introuvable"),404
    existing=conn.execute("SELECT * FROM voyage_londres_inscriptions WHERE candidat_id=?",(cid,)).fetchone()
    now=datetime.utcnow().isoformat()
    if existing:
        if existing["statut"] == "active": conn.close(); return jsonify(ok=False,error="Cette personne est déjà inscrite"),409
        conn.execute("UPDATE voyage_londres_inscriptions SET statut='active',cancelled_at=NULL,updated_at=? WHERE candidat_id=?",(now,cid))
    else:
        conn.execute("INSERT INTO voyage_londres_inscriptions(id,candidat_id,created_at,updated_at) VALUES(?,?,?,?)",(uuid.uuid4().hex,cid,now,now))
    conn.commit(); conn.close(); return jsonify(ok=True)

@app.route("/admin/voyage-londres/api/inscriptions/<iid>", methods=["PATCH", "DELETE"])
def voyage_londres_change(iid):
    denied=_voyage_guard()
    if denied:return denied
    if not _voyage_csrf(): return jsonify(ok=False,error="Jeton CSRF invalide"),400
    conn=db()
    conn.execute("BEGIN IMMEDIATE")
    current=conn.execute("SELECT * FROM voyage_londres_inscriptions WHERE id=?",(iid,)).fetchone()
    if not current: conn.close(); return jsonify(ok=False,error="Inscription introuvable"),404
    if request.headers.get('X-London-Version') not in (None, current['updated_at']):
        conn.close()
        return jsonify(ok=False, error="Le suivi du voyage a changé. Rechargez la fiche avant de continuer."), 409
    if request.method == "DELETE":
        if has_mobility_archive(conn, candidate_id=current['candidat_id']):
            conn.close()
            return jsonify(ok=False,error="Ce voyage contient des conventions archivées. Annulez l’inscription pour conserver les documents."),409
        docs=list(conn.execute("SELECT nom_stockage FROM voyage_londres_documents WHERE inscription_id=?",(iid,)))
        conn.execute("DELETE FROM voyage_londres_documents WHERE inscription_id=?",(iid,)); conn.execute("DELETE FROM voyage_londres_inscriptions WHERE id=?",(iid,)); conn.commit(); conn.close()
        for doc in docs:
            try: os.remove(os.path.join(VOYAGE_DIR,doc[0]))
            except FileNotFoundError: pass
        return jsonify(ok=True)
    data=request.get_json(silent=True) or {}; allowed={"convention","opco","billet","hebergement","immigration","statut"}
    updates={k:v for k,v in data.items() if k in allowed}
    if "convention" in updates and updates["convention"] not in VOYAGE_CONVENTIONS: conn.close(); return jsonify(ok=False,error="Convention invalide"),400
    for key in ("opco","billet","hebergement","immigration"):
        if key in updates and updates[key] not in (0,1,False,True): conn.close(); return jsonify(ok=False,error=f"Valeur {key} invalide"),400
    if "statut" in updates and updates["statut"] not in ("active","annulee"): conn.close(); return jsonify(ok=False,error="Statut invalide"),400
    if not updates: conn.close(); return jsonify(ok=False,error="Aucune modification valide"),400
    now=datetime.utcnow().isoformat(); updates["updated_at"]=now
    if updates.get("statut")=="annulee": updates["cancelled_at"]=now
    elif updates.get("statut")=="active": updates["cancelled_at"]=None
    conn.execute("UPDATE voyage_londres_inscriptions SET "+",".join(f"{k}=?" for k in updates)+" WHERE id=?",(*updates.values(),iid)); conn.commit(); conn.close()
    return jsonify(ok=True)

@app.route("/admin/voyage-londres/api/inscriptions/<iid>/passeport", methods=["GET", "PATCH"])
def voyage_londres_passport(iid):
    denied=_voyage_guard()
    if denied:return denied
    if request.method == "GET":
        conn=db(); row=conn.execute("SELECT passeport,numero_passeport,passeport_delivrance,passeport_expiration FROM voyage_londres_inscriptions WHERE id=?",(iid,)).fetchone(); conn.close()
        return (jsonify(ok=True,passeport=dict(row)) if row else (jsonify(ok=False,error="Inscription introuvable"),404))
    if not _voyage_csrf(): return jsonify(ok=False,error="Jeton CSRF invalide"),400
    d=request.get_json(silent=True) or {}; available=d.get("passeport") in (1,True)
    number=str(d.get("numero_passeport","")).strip().upper(); issued=d.get("passeport_delivrance") or None; expires=d.get("passeport_expiration") or None
    if available:
        if not number or not issued or not expires: return jsonify(ok=False,error="Numéro et dates obligatoires"),400
        try:
            if datetime.fromisoformat(expires).date() <= datetime.fromisoformat(issued).date(): raise ValueError()
        except ValueError: return jsonify(ok=False,error="L'expiration doit être postérieure à la délivrance"),400
    conn=db()
    conn.execute("BEGIN IMMEDIATE")
    version = request.headers.get('X-London-Version')
    if version is not None and not conn.execute("SELECT 1 FROM voyage_londres_inscriptions WHERE id=? AND updated_at=?", (iid,version)).fetchone():
        conn.close()
        return jsonify(ok=False, error="Le suivi du voyage a changé. Rechargez la fiche avant de continuer."), 409
    cur=conn.execute("UPDATE voyage_londres_inscriptions SET passeport=?,numero_passeport=?,passeport_delivrance=?,passeport_expiration=?,updated_at=? WHERE id=?",(int(available),number if available else None,issued if available else None,expires if available else None,datetime.utcnow().isoformat(),iid)); conn.commit(); conn.close()
    return (jsonify(ok=True) if cur.rowcount else (jsonify(ok=False,error="Inscription introuvable"),404))

def _valid_upload(file):
    ext=(file.filename.rsplit('.',1)[-1].lower() if '.' in file.filename else '')
    head=file.stream.read(8); file.stream.seek(0)
    signatures={"pdf":head.startswith(b"%PDF"),"jpg":head.startswith(b"\xff\xd8\xff"),"jpeg":head.startswith(b"\xff\xd8\xff"),"png":head.startswith(b"\x89PNG"),"doc":head.startswith(b"\xd0\xcf\x11\xe0"),"docx":head.startswith(b"PK")}
    return ext in VOYAGE_EXTENSIONS and signatures.get(ext,False),ext

@app.route("/admin/voyage-londres/api/inscriptions/<iid>/documents", methods=["GET","POST"])
def voyage_londres_documents(iid):
    denied=_voyage_guard()
    if denied:return denied
    conn=db()
    if not conn.execute("SELECT id FROM voyage_londres_inscriptions WHERE id=?",(iid,)).fetchone(): conn.close(); return jsonify(ok=False,error="Inscription introuvable"),404
    if request.method == "GET":
        rows=[dict(r) for r in conn.execute("SELECT id,categorie,nom_original,mime_type,taille,created_at FROM voyage_londres_documents WHERE inscription_id=? ORDER BY created_at DESC",(iid,))]; conn.close(); return jsonify(ok=True,documents=rows)
    if not _voyage_csrf(): conn.close(); return jsonify(ok=False,error="Jeton CSRF invalide"),400
    category=request.form.get("categorie","")
    if category not in VOYAGE_CATEGORIES: conn.close(); return jsonify(ok=False,error="Catégorie invalide"),400
    files=request.files.getlist("documents")
    if not files: conn.close(); return jsonify(ok=False,error="Aucun document"),400
    checked = []
    for f in files:
        ok,ext=_valid_upload(f); f.seek(0,2); size=f.tell(); f.seek(0)
        if not ok or size>15*1024*1024:
            conn.close()
            return jsonify(ok=False,error="Format invalide ou fichier supérieur à 15 Mo"),400
        checked.append((f, ext, size))
    saved = []
    try:
        os.makedirs(VOYAGE_DIR, exist_ok=True)
        for f, ext, size in checked:
            storage = uuid.uuid4().hex + "." + ext
            path = os.path.join(VOYAGE_DIR, storage)
            with open(path, 'xb') as handle:
                saved.append(path)
                f.save(handle)
            os.chmod(path, 0o600)
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute("SELECT updated_at FROM voyage_londres_inscriptions WHERE id=?", (iid,)).fetchone()
        if not current or request.headers.get('X-London-Version') not in (None, current[0]):
            return jsonify(ok=False, error="Le suivi du voyage a changé. Rechargez la fiche avant le dépôt."), 409
        for (f, ext, size), path in zip(checked, saved):
            conn.execute("INSERT INTO voyage_londres_documents VALUES(?,?,?,?,?,?,?,?)",
                         (uuid.uuid4().hex, iid, category, secure_filename(f.filename) or ('document.'+ext),
                          os.path.basename(path), f.mimetype or 'application/octet-stream', size, datetime.utcnow().isoformat()))
        conn.commit()
        saved.clear()
        return jsonify(ok=True)
    finally:
        conn.close()
        for path in saved:
            try: os.remove(path)
            except FileNotFoundError: pass

@app.route("/admin/voyage-londres/documents/<did>/telecharger")
def voyage_londres_download(did):
    denied=_voyage_guard()
    if denied:return denied
    conn=db(); doc=conn.execute("SELECT * FROM voyage_londres_documents WHERE id=?",(did,)).fetchone(); conn.close()
    if not doc: abort(404)
    from candidate_documents import open_document
    return open_document(os.path.join(VOYAGE_DIR,doc["nom_stockage"]),doc["nom_original"])

@app.route("/admin/voyage-londres/documents/<did>",methods=["DELETE"])
def voyage_londres_delete_document(did):
    denied=_voyage_guard()
    if denied:return denied
    if not _voyage_csrf(): return jsonify(ok=False,error="Jeton CSRF invalide"),400
    conn=db(); doc=conn.execute("SELECT nom_stockage FROM voyage_londres_documents WHERE id=?",(did,)).fetchone()
    if not doc: conn.close(); return jsonify(ok=False,error="Document introuvable"),404
    if has_mobility_archive(conn, document_id=did):
        conn.close()
        return jsonify(ok=False,error="Cette convention appartient à une version conservée dans la fiche candidat et ne peut pas être supprimée ici."),409
    conn.execute("DELETE FROM voyage_londres_documents WHERE id=?",(did,)); conn.commit(); conn.close()
    try: os.remove(os.path.join(VOYAGE_DIR,doc[0]))
    except FileNotFoundError: pass
    return jsonify(ok=True)

@app.route("/admin/voyage-londres/recapitulatif/<iid>")
def voyage_londres_recap(iid):
    denied=_voyage_guard(False)
    if denied:return denied
    conn=db(); row=conn.execute("""SELECT v.*,c.nom,c.prenom,c.email,c.tel FROM voyage_londres_inscriptions v JOIN candidats c ON c.id=v.candidat_id WHERE v.id=?""",(iid,)).fetchone()
    docs=[dict(r) for r in conn.execute("SELECT * FROM voyage_londres_documents WHERE inscription_id=? ORDER BY created_at",(iid,))]; conn.close()
    if not row: abort(404)
    return render_template("voyage_londres_recap.html",inscription=dict(row),documents=docs)





def ensure_campaign_schema():
    conn = db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        columns = {r[1] for r in conn.execute("PRAGMA table_info(candidats)")}
        if "rentree_annee" not in columns:
            conn.execute("ALTER TABLE candidats ADD COLUMN rentree_annee INTEGER NOT NULL DEFAULT 2026")
        if "bts_duplicate_of" not in columns:
            conn.execute("ALTER TABLE candidats ADD COLUMN bts_duplicate_of TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS bts_applicant ON candidats(rentree_annee,bts,date_naissance)")
        conn.execute("CREATE INDEX IF NOT EXISTS bts_linked_deposits ON candidats(bts_duplicate_of) WHERE bts_duplicate_of IS NOT NULL")
        conn.execute("""CREATE TRIGGER IF NOT EXISTS bts_original_removed AFTER DELETE ON candidats
            BEGIN UPDATE candidats SET bts_duplicate_of=NULL WHERE bts_duplicate_of=OLD.id; END""")
        if "cherche_idf" not in columns:
            conn.execute("ALTER TABLE candidats ADD COLUMN cherche_idf TEXT")
        if "consent" not in columns:
            conn.execute("ALTER TABLE candidats ADD COLUMN consent INTEGER")
        conn.commit()
    finally:
        conn.close()


ensure_campaign_schema()
snapshot_legacy_links(db)
register_commissions(app, db, send_mail)

from gestionstagiaires_api import register_gestionstagiaires_api
register_gestionstagiaires_api(app, db, UPLOAD_DIR)
render_title_journey, render_bachelor_journey = register_formation_intake(
    app, db, lambda *args, **kwargs: send_mail(*args, **kwargs), require_admin,
    validate_application, guided_application_fields, security_dossier_fields, attach_formation_dossier,
    save_application_draft, admissions_available, lambda: UPLOAD_DIR, log_event)

import personal_memos
personal_memos.register(app, db)
import campus_tests
campus_tests.register(app, db, init_db, lambda: DATA_DIR, require_admin)

if __name__ == "__main__":
    # Render starts this file with Werkzeug's reloader. Start in the serving
    # child as soon as it boots, so reminders do not depend on website visits.
    if os.environ.get('WERKZEUG_RUN_MAIN') == 'true':
        # Report group counts at deployment without creating or changing any trip.
        try:
            from london_roster import overview
            with closing(db()) as conn:
                conn.execute('BEGIN')
                app.logger.info('Londres 2027 · effectifs %s', json.dumps(overview(conn), ensure_ascii=False))
        except Exception:
            app.logger.warning('Londres 2027 · contrôle des effectifs indisponible')
        app.extensions['admission_commission_start']()
        app.extensions['bts_brochures_start']()
        app.extensions['teaching_start_reminders']()
        app.extensions['student_push_start']()
        app.extensions['akto_start']()
        app.extensions['opco_start']()
        app.extensions['cyclades_start']()
    app.run(host="0.0.0.0", port=5000, debug=True)
