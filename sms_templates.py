# =====================================================
# 📱 Modèles SMS – Intégrale Academy (version complète)
# =====================================================

def sms_text(template, prenom="", bts_label="", lien_espace="", lien_confirmation="", *, program_code=None, rentree_annee=None):
    """
    Retourne le message formaté selon le type de SMS demandé.
    Tous les messages utilisent Unicode (accents et emojis OK).
    """
    from formation_messages import NOTICES, notice
    from training_programs import BACHELOR_DMS, SECURITY, is_professional_title
    if (program_code in (BACHELOR_DMS, SECURITY) or is_professional_title(program_code)) and (template in NOTICES or template == 'reconfirmation_demandee'):
        return notice(template, program_code, prenom, lien_espace, lien_confirmation, sms=True)

    templates = {
        # 📨 Accusé de réception
"accuse_reception": (
    f"🎓 Intégrale Academy – {bts_label}\n"
    f"Bonjour {prenom}, "
    "Nous avons bien reçu ta candidature pour le BTS en alternance. "
    "Nous allons étudier ton dossier et nous te donnerons une réponse prochainement. "
    "📩 Tu recevras notre réponse officielle par mail et par SMS (pense à vérifier tes courriers indésirables). "
    f"🔗 Tu peux suivre les étapes de ta candidature depuis ton Espace Candidat : {lien_espace} "
    "Si tu as des questions, tu peux m'envoyer un message sur WhatsApp : http://wa.me/33744304527 "
    "- Clément VAILLANT · Directeur Intégrale Academy"
),





"candidature_validee": (
    f"🎓 Intégrale Academy – {bts_label}\n"
    f"Bonjour {prenom},\n"
    "Je reviens vers toi concernant notre BTS en alternance ! Nous avons étudié ta candidature et notre commission a donné un AVIS FAVORABLE 🎉 à ta demande d'admission.\n"
    "Pour intégrer notre école, tu dois maintenant confirmer ton inscription ✅.\n"
    f"Tu peux confirmer ton inscription directement en cliquant ici ou via le mail que je viens de t'envoyer : {lien_confirmation}\n"
    "📩 Pense à vérifier tes courriers indésirables.\n"
    "Si tu as des questions, tu peux m'écrire sur WhatsApp ici : http://wa.me/33744304527\n"
    "- Clément VAILLANT · Directeur Intégrale Academy"
),




        # 🎓 Inscription confirmée
    "inscription_confirmee": (
    f"🎓 Intégrale Academy – {bts_label}\n"
    f"Bonjour {prenom},\n"
    "Ton inscription à Intégrale Academy est confirmée ! 🎉\n"
    "📩 Tu recevras prochainement par courrier ta carte étudiante et ton certificat de scolarité.\n"
    f"🔗 Tu peux suivre les étapes de ta candidature depuis ton Espace Candidat : {lien_espace}\n"
    "💬 Si tu as des questions, tu peux m'envoyer un message sur WhatsApp : http://wa.me/33744304527\n"
    "— Clément VAILLANT · Directeur Intégrale Academy"
),


        # 📅 Reconfirmation demandée
        "reconfirmation_demandee": (
            f"📅 Intégrale Academy – Votre BTS {bts_label}\n"
            f"Bonjour {prenom},\n"
            "Merci de confirmer votre présence à la prochaine rentrée.\n"
            "Consultez le mail reçu et cliquez sur le lien pour valider votre reconfirmation.\n"
            "— Intégrale Academy · Service admissions BTS"
        ),

        # ✅ Reconfirmation validée
        "reconfirmation_validee": (
            f"🎓 Intégrale Academy – Votre BTS {bts_label}\n"
            f"Bonjour {prenom},\n"
            "Votre confirmation de présence à la rentrée a bien été prise en compte.\n"
            "À très bientôt pour la rentrée chez Intégrale Academy !\n"
            "— Intégrale Academy · Service admissions BTS"
        ),

        # ⚠️ Documents non conformes
        "docs_non_conformes": (
            f"⚠️ Intégrale Academy – Votre BTS {bts_label}\n"
            f"Bonjour {prenom},\n"
            "Certains documents doivent être renvoyés.\n"
            "Consultez le mail reçu pour les détails et renvoyez les pièces demandées.\n"
            "— Intégrale Academy · Service admissions BTS"
        ),

        # 💌 Reprendre plus tard
        "reprendre_plus_tard": (
            f"💾 Intégrale Academy – Votre BTS {bts_label}\n"
            f"Bonjour {prenom},\n"
            "Vous pouvez reprendre votre candidature à tout moment.\n"
            f"🔗 Cliquez ici pour la continuer : {lien_espace}\n"
            "— Intégrale Academy · Service admissions BTS"
        ),

        # 📜 Certificat de scolarité
        "certificat": (
            f"📜 Intégrale Academy – Votre BTS {bts_label}\n"
            f"Bonjour {prenom},\n"
            "Votre certificat de scolarité est disponible. Vous le trouverez en pièce jointe dans le mail reçu.\n"
            "— Intégrale Academy · Service admissions BTS"
        ),

        # 🏫 Certificat présentiel
        "certificat_presentiel": (
            f"🏫 Intégrale Academy – Votre BTS {bts_label}\n"
            f"Bonjour {prenom},\n"
            "Votre certificat de scolarité (présentiel) vous a été envoyé par mail.\n"
            "À très bientôt sur le campus Intégrale Academy !\n"
            "— Intégrale Academy · Service admissions BTS"
        ),

        # =====================================================
        # 🔔 RELANCES – SMS dédiés
        # =====================================================
        "relance_candidature_validee": (
            f"🔔 Intégrale Academy – Votre BTS {bts_label}\n"
            f"Bonjour {prenom},\n"
            "Votre candidature est validée ✅ mais nous n’avons pas encore reçu votre confirmation.\n"
            f"Confirmez votre inscription ici 👉 {lien_espace}\n"
            "— Intégrale Academy"
        ),

        "relance_reconfirmation": (
            f"🔁 Intégrale Academy – BTS {bts_label}\n"
            f"Bonjour {prenom},\n"
            "Merci de confirmer votre présence à la prochaine rentrée.\n"
            f"Faites-le maintenant ici 👉 {lien_espace}\n"
            "— Intégrale Academy"
        ),

        "relance_docs_non_conformes": (
            f"⚠️ Intégrale Academy – BTS {bts_label}\n"
            f"Bonjour {prenom},\n"
            "Votre dossier est incomplet. Merci d’envoyer vos documents manquants dès que possible.\n"
            f"📎 Déposez-les ici : {lien_espace}\n"
            "— Intégrale Academy"
        ),


        # =====================================================
        # 🟢 SMS PARCOURSUP – Import + Relance
        # =====================================================
        "parcoursup_import": (
            f"🎓 Intégrale Academy – {bts_label}\n"
            f"Bonjour {prenom},\n"
            "Nous avons bien reçu votre candidature Parcoursup.\n"
            f"Merci de compléter votre candidature ici 👉 {lien_espace}\n"
            "— Intégrale Academy · Service Parcoursup"
        ),

        "parcoursup_relance": (
            f"📩 Intégrale Academy – {bts_label}\n"
            f"Bonjour {prenom},\n"
            "Nous n’avons pas encore reçu votre confirmation Parcoursup.\n"
            f"Finalisez dès que possible ici 👉 {lien_espace}\n"
            "— Intégrale Academy · Service Parcoursup"
        ),
    }

    return templates.get(template, "")
















