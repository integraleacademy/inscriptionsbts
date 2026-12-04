# =====================================================
# ✉️ TEMPLATES E-MAILS – Intégrale Academy (version finale unifiée)
# =====================================================

from person_names import first_name, last_name
from html import escape
from campaign import ADMISSION_YEAR, candidate_year
import unicodedata
from branded_email import _environment, academy_logo_url, render_branded_email, style_email_content
from school_email import render_bts_email
from training_programs import BACHELOR_DMS, BTS_LABELS as PROGRAM_LABELS, SECURITY, is_professional_title
from utils import BTS_LABELS



def _normalize_mode_text(value: str) -> str:
    raw = (value or "").strip().lower()
    return "".join(
        c for c in unicodedata.normalize("NFD", raw)
        if unicodedata.category(c) != "Mn"
    )

def admission_templates(**kwargs):
    """The source for both BTS deliveries and the administration catalogue."""
    rentree = kwargs.get("rentree_annee") or (candidate_year(kwargs) if kwargs.get("numero_dossier") else ADMISSION_YEAR)
    # === Variables de base ===
    prenom = escape(first_name(kwargs.get("prenom")))
    lien_espace = escape(kwargs.get("lien_espace", "#") or "#")

    # --- Mapping BTS (AUTO) ---
    bts_raw = (kwargs.get("bts_label", "") or "").strip().upper()
    bts_label = escape(BTS_LABELS.get(bts_raw, bts_raw))

    mode = _normalize_mode_text(kwargs.get("form_mode_label", ""))
    # === Contenu des modèles ===
    templates = {
        'accuse_reception': {'title': 'Accusé de réception de votre candidature', 'template': 'emails/bts_admission.html'},
        'candidature_validee': {'title': 'Votre candidature est validée', 'template': 'emails/bts_admission.html'},
        'inscription_confirmee': {'title': 'Inscription confirmée BTS en alternance', 'template': 'emails/bts_admission.html'},
        'relance_candidature_validee': {'title': 'Votre candidature est validée', 'template': 'emails/bts_admission.html'},
        "reconfirmation": {
            "title": "Reconfirmation d’inscription",
            "content": f"""
                <p>Bonjour {prenom},</p>
                <p>Merci de confirmer à nouveau votre inscription pour le <strong>{bts_label}</strong>.</p>
                <p style="text-align:center;margin:25px 0;">
                  <a href="{lien_espace}" class="btn">Reconfirmer mon inscription ✅</a>
                </p>
                <p>À très bientôt chez Intégrale Academy.</p>
            """
        },
        "reconfirmation_demandee": {
            "title": "Reconfirmation demandée",
            "content": f"""
                <p>Bonjour {prenom},</p>
                <p>Merci de confirmer à nouveau votre inscription pour la rentrée à venir.</p>
                <p><a href="{lien_espace}" class="btn">Reconfirmer mon inscription</a></p>
            """
        },
        "reconfirmation_validee": {
            "title": "Reconfirmation validée",
            "content": f"""
                <p>Bonjour {prenom},</p>
                <p>Votre reconfirmation d’inscription a bien été enregistrée ✅.</p>
                <p>À très bientôt pour la rentrée chez Intégrale Academy.</p>
            """
        },
"docs_non_conformes": {
    "title": "Documents non conformes ⚠️",
    "content": f"""

        <p>Bonjour {prenom},</p>

        <p style="margin-top:10px;line-height:1.6;">
            Je reviens vers vous concernant votre Pré-inscription <strong>{bts_label}</strong>.
        </p>

        <p style="margin-top:10px;line-height:1.6;">
            Certains documents que vous nous avez transmis ne sont pas conformes.
        </p>

        <p style="margin-top:10px;line-height:1.6;">
            Afin que nous puissions étudier votre dossier, nous vous remercions de bien vouloir nous transmettre dès que possible de nouveaux documents.  
            Pour transmettre de nouveaux documents, cliquez ici :
        </p>

        <p style="margin-top:8px;line-height:1.6;color:#444;">
            👉 Le <strong>motif de non-conformité</strong> vous sera indiqué automatiquement lorsque vous cliquerez sur le bouton ci-dessous.
        </p>

        <div style="text-align:center;margin:28px 0;">
            <a href="{lien_espace}"
               style="display:inline-block;background:#000;color:#fff;
                      padding:12px 22px;border-radius:8px;font-weight:600;
                      text-decoration:none;font-size:15px;">
                📤 Envoyer mes nouveaux documents
            </a>
        </div>

        <p style="margin-top:25px;">
            Merci,
        </p>

    """
},


"reprendre_plus_tard": {
    "title": "Reprendre ma pré-inscription 📝",
    "content": f"""

        <p>Bonjour {prenom},</p>

        <p style="margin-top:10px;line-height:1.6;">
            Nous vous remercions de l'intérêt porté à nos BTS en alternance.  
            Vous avez commencé votre Pré-inscription mais vous n'avez pas terminé ?  
            Pas de soucis 😉  
            Vous pourrez reprendre votre pré-inscription à tout moment en cliquant sur le bouton ci-dessous :
        </p>

        <div style="text-align:center;margin:28px 0;">
            <a href="{lien_espace}"
               style="display:inline-block;background:#000;color:#fff;
                      padding:12px 22px;border-radius:8px;font-weight:600;
                      text-decoration:none;font-size:15px;">
                🔄 Reprendre ma pré-inscription
            </a>
        </div>

        <p style="margin-top:25px;">
            À bientôt 👋,
        </p>

    """
},

        "certificat": {
            "title": "Votre certificat de scolarité",
            "content": f"""
                <p>Bonjour {prenom},</p>
                <p>Veuillez trouver en pièce jointe votre certificat de scolarité pour le <strong>{bts_label}</strong>.</p>
                <p>Conservez-le précieusement.</p>
            """
        },
        "certificat_presentiel": {
            "title": "Certificat de scolarité (présentiel)",
            "content": f"""
                <p>Bonjour {prenom},</p>
                <p>Veuillez trouver en pièce jointe votre certificat de scolarité pour le <strong>{bts_label}</strong>.</p>
                <p>À très bientôt sur le campus !</p>
            """
        },
        "bienvenue": {
    "title": "Bienvenue à Intégrale Academy 🎓",
    "content": f"""
        <p>Bonjour {prenom},</p>

        <p>
            Nous sommes ravis de vous accueillir au sein d’<strong>Intégrale Academy</strong>.
        </p>

        <p>
            Votre inscription au <strong>{bts_label}</strong> est désormais finalisée.
        </p>

        <div style="text-align:center;margin:30px 0 20px 0;">
            <a href="{lien_espace}" class="btn"
               style="display:inline-block;background:#000;color:#fff;
                      padding:12px 22px;border-radius:8px;font-weight:600;
                      text-decoration:none;font-size:15px;">
                Accéder à mon espace
            </a>
        </div>

        <p style="margin-top:25px;">
            À très bientôt,
        </p>
    """
},

        "parcoursup_import": {
            "title": "Votre candidature Parcoursup – Intégrale Academy",
            "content": f"""
                <p>Bonjour {prenom},</p>

                <p>
                  🎓 Nous avons bien reçu votre candidature Parcoursup concernant notre
                  <strong>{bts_label}</strong>,
                  {"en présentiel à Puget sur Argens (Var, 83)" if "pres" in mode or "puget" in mode else "100% en ligne à distance en visioconférence (ZOOM)"}.
                </p>

                <table width="100%" cellpadding="0" cellspacing="0" style="margin:14px 0 16px 0;background:#0f172a;border-radius:10px;">
                  <tr>
                    <td style="padding:12px 14px;color:#ffffff;font-size:14px;line-height:1.5;">
                      <strong>⚠️ ACTION REQUISE :</strong> Si vous souhaitez intégrer notre école, vous devez à présent compléter votre dossier de pré-inscription
                      <a href="{lien_espace}" style="color:#f4c45a;font-weight:700;text-decoration:underline;">en cliquant ici</a>.
                    </td>
                  </tr>
                </table>

                <div style="margin:16px 0 20px 0;padding:14px 16px;border-radius:10px;background:#fff4f4;border:1px solid #f5b4b4;">
                  <p style="margin:0;font-size:14px;line-height:1.6;color:#8b1d1d;">
                    <strong>ℹ️ Information importante :</strong>
                    si vous avez déjà complété votre dossier d’inscription, merci de ne pas tenir compte de ce message.
                  </p>
                </div>

                <div style="margin:20px 0;padding:16px 18px;border-radius:10px;background:#f6fbff;border:1px solid #dbeafe;">
                  <p style="margin:0 0 10px 0;font-size:15px;"><strong>📌 Prochaine étape obligatoire :</strong></p>
                  <p style="margin:0;font-size:14px;line-height:1.6;">
                    ✅ Ce qui se passe ensuite :
                  </p>
                  <ul style="margin:8px 0 0 18px;padding:0;line-height:1.7;font-size:14px;">
                    <li>Vous complétez votre dossier de pré-inscription.</li>
                    <li>Notre commission d’admission analyse les dossiers un mercredi sur deux.</li>
                    <li>Vous recevez une réponse par email et SMS.</li>
                    <li>En cas d’avis favorable, vous devrez confirmer votre inscription.</li>
                  </ul>
                </div>

                <p style="text-align:center;margin:26px 0 18px 0;">
                  <a href="{lien_espace}" style="display:inline-block;background:#f4c45a;color:#000;padding:12px 18px;border-radius:8px;text-decoration:none;font-weight:700;font-size:15px;">
                    👉 Compléter ma pré-inscription
                  </a>
                </p>

                <div style="margin:20px 0;padding:16px 18px;border-radius:10px;background:#fffaf0;border:1px solid #f5dd9b;">
                  <p style="margin:0 0 8px 0;font-size:15px;"><strong>🗂️ Préparez ces éléments pour aller plus vite :</strong></p>
                  <ul style="margin:8px 0 0 18px;padding:0;line-height:1.7;font-size:14px;">
                    <li>Pièce d’identité en cours de validité</li>
                    <li>Diplôme (ou justificatif de niveau 4 / baccalauréat)</li>
                    <li>CV à jour</li>
                    <li>Coordonnées complètes (email + téléphone)</li>
                  </ul>
                </div>


                <p style="margin-top:24px;">À très bientôt,</p>
            """
        },
        "parcoursup_import_rectificatif_presentiel": {
            "title": "Rectificatif — Votre candidature Parcoursup (présentiel)",
            "content": f"""
                <p>Bonjour {prenom},</p>

                <div style="margin:12px 0 16px 0;padding:12px 14px;border-radius:10px;background:#fff4e5;border:1px solid #f4c45a;color:#7a4d00;">
                  <strong>⚠️ Rectificatif :</strong> une erreur s’est glissée dans notre précédent email.
                  Votre candidature est bien enregistrée <strong>en présentiel à Puget sur Argens (Var, 83)</strong>.
                </div>

                <p>
                  🎓 Nous avons bien reçu votre candidature Parcoursup concernant notre
                  <strong>{bts_label}</strong>,
                  en présentiel à Puget sur Argens (Var, 83).
                </p>

                <table width="100%" cellpadding="0" cellspacing="0" style="margin:14px 0 16px 0;background:#0f172a;border-radius:10px;">
                  <tr>
                    <td style="padding:12px 14px;color:#ffffff;font-size:14px;line-height:1.5;">
                      <strong>⚠️ ACTION REQUISE :</strong> Si vous souhaitez intégrer notre école, vous devez à présent compléter votre dossier de pré-inscription
                      <a href="{lien_espace}" style="color:#f4c45a;font-weight:700;text-decoration:underline;">en cliquant ici</a>.
                    </td>
                  </tr>
                </table>

                <div style="margin:16px 0 20px 0;padding:14px 16px;border-radius:10px;background:#fff4f4;border:1px solid #f5b4b4;">
                  <p style="margin:0;font-size:14px;line-height:1.6;color:#8b1d1d;">
                    <strong>ℹ️ Information importante :</strong>
                    si vous avez déjà complété votre dossier d’inscription, merci de ne pas tenir compte de ce message.
                  </p>
                </div>

                <div style="margin:20px 0;padding:16px 18px;border-radius:10px;background:#f6fbff;border:1px solid #dbeafe;">
                  <p style="margin:0 0 10px 0;font-size:15px;"><strong>📌 Prochaine étape obligatoire :</strong></p>
                  <p style="margin:0;font-size:14px;line-height:1.6;">
                    ✅ Ce qui se passe ensuite :
                  </p>
                  <ul style="margin:8px 0 0 18px;padding:0;line-height:1.7;font-size:14px;">
                    <li>Vous complétez votre dossier de pré-inscription.</li>
                    <li>Notre commission d’admission analyse les dossiers un mercredi sur deux.</li>
                    <li>Vous recevez une réponse par email et SMS.</li>
                    <li>En cas d’avis favorable, vous devrez confirmer votre inscription.</li>
                  </ul>
                </div>

                <p style="text-align:center;margin:26px 0 18px 0;">
                  <a href="{lien_espace}" style="display:inline-block;background:#f4c45a;color:#000;padding:12px 18px;border-radius:8px;text-decoration:none;font-weight:700;font-size:15px;">
                    👉 Compléter ma pré-inscription
                  </a>
                </p>

                <div style="margin:20px 0;padding:16px 18px;border-radius:10px;background:#fffaf0;border:1px solid #f5dd9b;">
                  <p style="margin:0 0 8px 0;font-size:15px;"><strong>🗂️ Préparez ces éléments pour aller plus vite :</strong></p>
                  <ul style="margin:8px 0 0 18px;padding:0;line-height:1.7;font-size:14px;">
                    <li>Pièce d’identité en cours de validité</li>
                    <li>Diplôme (ou justificatif de niveau 4 / baccalauréat)</li>
                    <li>CV à jour</li>
                    <li>Coordonnées complètes (email + téléphone)</li>
                  </ul>
                </div>


                <p style="margin-top:24px;">À très bientôt,</p>
            """
        },
        "parcoursup_relance": {
            "title": "Relance – Votre dossier Parcoursup",
            "content": f"""
                <p>Bonjour {prenom},</p>
                <p>Nous n’avons pas encore reçu votre confirmation Parcoursup pour le BTS <strong>{bts_label}</strong>.</p>
                <p>Merci de finaliser votre pré-inscription dès que possible :</p>
                <p style="text-align:center;margin:25px 0;">
                  <a href="{lien_espace}" style="background:#f4c45a;color:black;padding:10px 16px;border-radius:6px;text-decoration:none;font-weight:bold;">
                    👉 Finaliser ma pré-inscription
                  </a>
                </p>
                <p>Bien cordialement,</p>
            """
        },

        # =====================================================
        # 🔔 RELANCES (mail + SMS)
        # =====================================================
        "relance_reconfirmation": {
            "title": "Relance – Reconfirmez votre inscription à Intégrale Academy",
            "content": f"""
                <p>Bonjour {prenom},</p>
                <p>Nous n’avons pas encore reçu votre <strong>reconfirmation</strong> d’inscription pour le <strong>{bts_label}</strong>.</p>
                <p>Merci de valider dès maintenant votre présence à la rentrée :</p>
                <p style="text-align:center;margin:25px 0;">
                    <a href="{lien_espace}" class="btn">🔁 Reconfirmer mon inscription</a>
                </p>
                <p>Sans validation rapide, votre dossier pourrait être suspendu.</p>
                <p>À très bientôt,</p>
            """
        },
        "relance_docs_non_conformes": {
            "title": "Relance – Documents à compléter",
            "content": f"""
                <p>Bonjour {prenom},</p>
                <p>Certains documents de votre dossier pour le <strong>{bts_label}</strong> sont encore manquants ou non conformes ⚠️.</p>
                <p>Merci de les renvoyer dès que possible afin que votre dossier puisse être validé :</p>
                <p style="text-align:center;margin:25px 0;">
                    <a href="{lien_espace}" class="btn">📎 Envoyer mes nouvelles pièces</a>
                </p>

            """
        },

       "demande_aps": {
            "title": "Formation Agent de sécurité privée – Dossier CNAPS à compléter",
            "content": f"""
                <p>Bonjour {prenom},</p>

                <p>
                Je fais suite à votre inscription en <strong>BTS Management Opérationnel de la Sécurité (MOS)</strong>.<br>
                Vous avez indiqué que vous souhaitiez intégrer la formation <strong>Agent de Prévention et de Sécurité (APS)</strong>.
                </p>

                <p>
                Cette formation se déroulera dans nos locaux <strong>Intégrale Academy à Puget-sur-Argens (VAR)</strong>,
                aux dates suivantes :
                </p>

                <p style="font-size:16px;font-weight:600;color:#000;">
                    📅 <strong>{escape(kwargs.get("aps_session") or "")}</strong>
                </p>

                <p>
                Cette formation vous permettra d'obtenir la carte professionnelle
                <strong>“Agent de surveillance humaine et de gardiennage”</strong>,
                délivrée par le <strong>CNAPS (Ministère de l’Intérieur)</strong>.
                </p>

                <div style="background:#fff8e6;padding:15px 18px;border-radius:10px;border-left:5px solid #f4c45a;margin:25px 0;">
                    <h3 style="margin-top:0;color:#c27a00;">🔐 Autorisation préalable d’entrée en formation</h3>
                    <p style="margin-bottom:10px;">
                        La formation APS est strictement réglementée par le Ministère de l'intérieur.
                        Avant votre entrée en formation, vous devez obtenir une
                        <strong>autorisation préalable d’entrée en formation</strong>.
                    </p>

                    <p>
                        Le CNAPS procède pour cela à une vérification de vos antécédents judiciaires
                        et réalise une enquête administrative.
                    </p>

                    <p style="margin-top:12px;font-weight:600;">
                        👉 Merci de compléter ce formulaire :
                    </p>

                    <p style="text-align:center;margin-top:10px;">
                        <a href="https://cnapsv5-1.onrender.com/"
                        style="background:#f4c45a;color:#000;padding:12px 20px;border-radius:8px;
                                font-weight:600;text-decoration:none;display:inline-block;">
                            📩 Compléter ma demande CNAPS
                        </a>
                    </p>
                </div>

                <div style="background:#eef6ff;padding:15px 18px;border-radius:10px;border-left:5px solid #4e8fff;margin:25px 0;">
                    <h3 style="margin-top:0;color:#1f5fbf;">💳 Financement de la formation</h3>

                    <p>
                        Nous proposons cette formation au tarif exceptionnel de
                        <strong>950 € (au lieu de 1650 €)</strong> pour les étudiants inscrits en BTS MOS.
                    </p>

                    <p style="margin-top:10px;">
                        Vous allez recevoir dans les prochains jours un 
                        <strong>mandat de prélèvement</strong> émis par notre banque <strong>QONTO</strong>.
                        Nous vous remercions de bien vouloir compléter ce mandat avec vos coordonnées bancaires. ⚠️ Votre inscription sera validée dès que le mandat de prélèvement sera validé.
                    </p>

                    <p style="margin-top:10px;">
                        ✔️ <strong>Rassurez vous :</strong> Le prélèvement sera effectué
                        <strong>uniquement le 1er jour de votre formation (pas avant)</strong>.
                    </p>
                </div>


            """
        },


        # =====================================================
        # 🤝 MAIL PÔLE ALTERNANCE – Notification interne
        # =====================================================
        "pole_alternance": {
            "title": "Nouveau candidat – accompagnement Pôle Alternance",
            "content": f"""
                <p>Bonjour Clément 👋,</p>
                <p>Un nouveau candidat a indiqué souhaiter être accompagné par le <strong>Pôle Alternance Île-de-France</strong>.</p>
                <p>Voici les documents transmis :</p>
                <ul>
                  <li>📄 <strong>CV</strong> en pièce jointe</li>
                  <li>📝 <strong>Lettre de motivation</strong> en pièce jointe</li>
                  <li>📋 <strong>Fiche PDF du candidat</strong> également jointe</li>
                </ul>
                <p style="margin-top:20px;">
                  Ce dossier est prêt à être transmis à votre contact au Pôle Alternance.
                </p>
                <p>Bonne journée,</p>
            """
        }
    }  # 👈 FIN du dictionnaire templates

    if int(rentree) >= 2027:
        templates["demande_aps"]["content"] = f"""
            <p>Bonjour {prenom},</p>
            <p>Lors de votre candidature en <strong>BTS MOS pour la rentrée {rentree}</strong>,
            vous avez indiqué souhaiter suivre la formation APS à Intégrale Academy.</p>
            <p>Notre équipe vous contactera pour confirmer le calendrier, les conditions
            d’admission et de financement ainsi que les démarches à effectuer avant la formation.</p>
            <p>Vous pouvez répondre à ce message pour faire le point sur votre situation.</p>
            <p>À très bientôt,</p>
        """

    return templates


def _admission_details(values, *, historical=False):
    mode_text = values.get('form_mode_label') or ''
    mode = _normalize_mode_text(mode_text)
    onsite = 'pres' in mode or 'puget' in mode
    distance = 'dist' in mode or 'ligne' in mode
    mode_label = ('En présentiel à Puget-sur-Argens (Var – 83)' if onsite else
                  '100% en ligne à distance en visioconférence ZOOM' if distance else mode_text)
    raw_course = (values.get('bts_label') or '').strip()
    if historical:
        course = BTS_LABELS.get(raw_course.upper(), raw_course.upper())
    else:
        course = PROGRAM_LABELS.get(values.get('program_code') or raw_course, raw_course)
    return dict(first=first_name(values.get('prenom')), form_first=first_name(values.get('form_prenom')),
                last=last_name(values.get('form_nom')), email=values.get('form_email') or '',
                phone=values.get('form_tel') or '', number=values.get('numero_dossier') or '',
                course=course, mode_label=mode_label, distance=distance,
                introduction_mode='en présentiel (Puget sur Argens, Var)' if onsite else '100% en ligne à distance en visioconférence ZOOM',
                year=values.get('rentree_annee') or (candidate_year(values) if values.get('numero_dossier') else ADMISSION_YEAR),
                portal_url=(None if historical else values.get('lien_candidat')) or values.get('lien_espace') or '#',
                confirmation_url=values.get('lien_confirmation') or '#')


def _archived_receipt(title, values):
    content = _environment.get_template('emails/archive/receipt.html').render(**_admission_details(values, historical=True))
    return _environment.get_template('email_base.html').render(
        email_title=title, email_content=style_email_content(content, archived=True),
        preview_text=title, official_logo_url=academy_logo_url())


def mail_html(template_name, *, details_html='', archived_receipt=False, **kwargs):
    from formation_messages import NOTICES, notice
    program = kwargs.get('program_code')
    if (program in (BACHELOR_DMS, SECURITY) or is_professional_title(program)) and (template_name in NOTICES or template_name == 'reconfirmation_demandee'):
        space = (kwargs.get('lien_candidat') if template_name in ('reconfirmation_validee', 'inscription_confirmee') else None) or kwargs.get('lien_espace')
        return notice(template_name, program, first_name(kwargs.get('prenom')), space,
                      kwargs.get('lien_confirmation'), details_html=details_html)
    tpl = admission_templates(**kwargs).get(template_name)
    if not tpl:
        return f'<p>Modèle inconnu : {escape(template_name)}</p>'
    if archived_receipt and template_name == 'accuse_reception':
        return _archived_receipt(tpl['title'], kwargs)
    if 'template' in tpl:
        data = _admission_details(kwargs)
        return render_bts_email(tpl['title'], details_html, template=tpl['template'],
                                stage=template_name, accent_title=data['course'], closing='Je vous souhaite une excellente journée,', **data)
    content = tpl['content'] + details_html
    if template_name == 'pole_alternance':
        return render_branded_email(tpl['title'], content, eyebrow='Pôle Alternance')
    section = 'BTS · Parcoursup' if template_name.startswith('parcoursup') else 'BTS · Admissions'
    course = PROGRAM_LABELS.get(program or kwargs.get('bts_label'), kwargs.get('bts_label') or '')
    return render_bts_email(tpl['title'], content, eyebrow=section, accent_title=course)


# ==========================================================
# 🧩 Fonction de compatibilité pour l'ancien système
# ==========================================================
def get_mail_context(row, lien_espace="#"):
    return {
        "rentree_annee": candidate_year(row),
        "program_code": row.get("bts"),
        "prenom": row.get("prenom", ""),
        "bts_label": row.get("bts", ""),
        "lien_espace": lien_espace,
        "lien_confirmation": row.get("lien_confirmation", "#"),
        "numero_dossier": row.get("numero_dossier", ""),
        "form_nom": row.get("nom", row.get("form_nom", "")),
        "form_prenom": row.get("prenom", row.get("form_prenom", "")),
        "form_email": row.get("email", row.get("form_email", "")),
        "form_tel": row.get("tel", row.get("form_tel", "")),
        "form_mode_label": row.get("mode", row.get("form_mode_label", "")),
    }




