"""Admission notices for courses with their own calendar and prerequisites."""
from html import escape, unescape

from branded_email import BACHELOR_COVER, SECURITY_COVER, TITLE_COVER, render_branded_email
from training_programs import BACHELOR_DMS, SECURITY, program_name
from security_admission import ADVISER, validation_notice

NOTICES = {
    'reprendre_plus_tard': ('Reprendre ma pré-inscription', 'Votre dossier est enregistré. Vous pouvez reprendre votre candidature lorsque vous le souhaitez.', 'Reprendre ma pré-inscription'),
    'candidature_validee': ('Votre candidature est validée', 'Votre candidature a été retenue. Vous pouvez maintenant confirmer votre inscription.', 'Confirmer mon inscription'),
    'relance_candidature_validee': ('Confirmation attendue', 'Nous attendons votre confirmation pour poursuivre votre inscription.', 'Confirmer mon inscription'),
    'inscription_confirmee': ('Votre inscription est confirmée', 'Votre inscription a bien été enregistrée.', 'Ouvrir mon espace candidat'),
    'reconfirmation': ('Reconfirmation de votre inscription', 'Merci de nous confirmer que vous souhaitez toujours suivre cette formation.', 'Reconfirmer mon inscription'),
    'relance_reconfirmation': ('Reconfirmation attendue', 'Merci de reconfirmer votre inscription pour cette formation.', 'Reconfirmer mon inscription'),
    'reconfirmation_validee': ('Votre inscription est reconfirmée', 'Nous avons bien pris en compte votre reconfirmation.', 'Ouvrir mon espace candidat'),
    'docs_non_conformes': ('Pièces à compléter', 'Des pièces de votre dossier doivent être remplacées. Retrouvez les précisions dans votre dossier.', 'Remplacer mes pièces'),
    'relance_docs_non_conformes': ('Pièces toujours attendues', 'Nous attendons les pièces demandées pour poursuivre le traitement de votre dossier.', 'Remplacer mes pièces'),
    'certificat': ('Votre certificat de scolarité', 'Votre certificat de scolarité est joint à ce message.', ''),
    'certificat_presentiel': ('Votre certificat de scolarité', 'Votre certificat de scolarité est joint à ce message.', ''),
}


def formation_cover(program):
    return {SECURITY: SECURITY_COVER, BACHELOR_DMS: BACHELOR_COVER}.get(program, TITLE_COVER)


def notice(template, program, first, space, confirmation, *, sms=False, details_html=''):
    if program == SECURITY and template in ('candidature_validee', 'relance_candidature_validee'):
        return validation_notice(first, reminder=template == 'relance_candidature_validee', sms=sms)
    if template == 'reconfirmation_demandee':
        template = 'reconfirmation'
    subject, message, action = NOTICES[template]
    link = confirmation if template in ('candidature_validee','relance_candidature_validee') else space
    title = program_name(unescape(program))
    if sms:
        return f'Intégrale Academy · {title}\nBonjour {first}, {message}' + (f' {link}' if link and action else '')
    content = f'<p>Bonjour {escape(unescape(first or ""))},</p><p>{message}</p>'
    return render_branded_email(subject, content + details_html, eyebrow='Admissions', accent_title=title,
                                sender=ADVISER, cover=formation_cover(program),
                                action_url=unescape(link) if link and action else None, action_label=action)
