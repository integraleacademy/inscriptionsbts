"""Read-only previews of the messages produced by the admissions platform."""
from datetime import datetime
from functools import partial

from flask import abort, render_template, request

from branded_email import brand_existing_email, brevo_alert_html
from campaign import ADMISSION_YEAR
from candidate_access import student_reset_email
from candidate_cnaps import collection_email
from candidate_messages import access_mail
from company_portal import company_access_email
from cyclades import cyclades_access_email
from email_archive import preview_html
from formation_intake import formation_receipt_email
from formation_messages import NOTICES, notice
from mail_templates import admission_templates, mail_html
from school_email import BTS_LAYOUT, render_school_email
from trainer_access import trainer_access_email
from trainer_notifications import render_availability_notification
from training_programs import BTS_LABELS, SECURITY

DEMO_LINK = 'https://exemple.invalid/apercu'
DEMO_EMAIL = 'camille.martin@example.invalid'
DEMO_PROGRAM = 'TP ASSISTANT RESSOURCES HUMAINES'


def catalogue(mode, year, course='MOS'):
    """Build the index without rendering every e-mail or looking up any person."""
    groups = {}
    entries = {}

    def add(group, key, title, render):
        entry = dict(key=key, title=title, group=group, render=render)
        entries[key] = entry
        groups.setdefault(group, []).append(entry)

    sample = dict(prenom='Camille', form_prenom='Camille', form_nom='Martin', form_email=DEMO_EMAIL,
                  form_tel='01 99 00 00 01', bts_label=BTS_LABELS[course],
                  numero_dossier=f'{year}BTS-EXEMPLE', lien_espace=DEMO_LINK, lien_confirmation=DEMO_LINK,
                  form_mode_label=mode, rentree_annee=year, program_code=course, aps_session='Session d’exemple')
    for key, model in admission_templates(**sample).items():
        group = 'Candidatures BTS'
        if key.startswith('parcoursup'):
            group = 'Parcoursup'
        elif key in ('certificat', 'certificat_presentiel', 'bienvenue'):
            group = 'Scolarité BTS'
        elif key == 'pole_alternance':
            group = 'Notifications internes'
        details = '<h3>Pièces à remplacer</h3><ul><li>CV</li></ul><p>Merci de joindre une version lisible.</p>' if key == 'docs_non_conformes' else ''
        context = dict(sample, program_code='MOS', bts_label=BTS_LABELS['MOS']) if key == 'demande_aps' else sample
        title = 'Relance · Candidature validée à confirmer' if key == 'relance_candidature_validee' else model['title']
        add(group, key, title, partial(mail_html, key, details_html=details, **context))
        entries[key]['admissions'] = key != 'pole_alternance'

    def composer(bts=True, **options):
        return render_school_email(options.pop('subject', 'Informations sur votre formation'),
                                   options.pop('body', 'Bonjour,\n\nRetrouvez les informations de votre prochaine semaine de cours.'),
                                   layout=BTS_LAYOUT if bts else options.pop('layout', 'crm'), **options)[0]

    add('Scolarité BTS', 'message-bts', 'Message libre · individuel ou groupé', composer)
    for status, slug, group in [('preinscription', 'espace-candidat', 'Candidatures BTS'),
                                ('confirmee', 'espace-etudiant', 'Scolarité BTS')]:
        access = access_mail(dict(statut=status, email=DEMO_EMAIL, slug_public='exemple'))
        add(group, slug, access['subject'], partial(composer, subject=access['subject'], body=access['body'],
            action_url=DEMO_LINK, action_label=access['action_label'], security_note=access['security_note']))
    add('Scolarité BTS', 'mot-de-passe-etudiant', 'Réinitialisation du mot de passe étudiant', partial(student_reset_email, DEMO_LINK))
    add('Scolarité BTS', 'acces-cyclades', 'Accès à Cyclades', lambda: cyclades_access_email(
        {'prenom': 'Camille'}, 'IDENTIFIANT-EXEMPLE', 'MOT-DE-PASSE-FICTIF', year)[1])

    for program, slug, group in [(SECURITY, 'securite', 'Parcours sécurité'), (DEMO_PROGRAM, 'tp', 'Titres professionnels')]:
        row = dict(id='exemple', slug_public='exemple', numero_dossier='EXEMPLE', bts=program, prenom='Camille', nom='Martin')
        add(group, slug + '-reception', 'Réception de la candidature', lambda row=row: formation_receipt_email(row, False)[1])
        for key, (title, _, _) in NOTICES.items():
            if program == SECURITY and key == 'reprendre_plus_tard':
                continue
            label = title + (' · présentiel' if key == 'certificat_presentiel' else '')
            add(group, slug + '-' + key, label, partial(notice, key, program, 'Camille', DEMO_LINK, DEMO_LINK))
        add('Notifications internes', slug + '-equipe', 'Nouvelle candidature · ' + group.lower(),
            lambda row=row: formation_receipt_email(row, True)[1])
    add('Parcours sécurité', 'collecte-cnaps', 'Demande de pièces CNAPS',
        lambda: collection_email(dict(bts=SECURITY, prenom='Camille'))[1])
    add('Formateurs et entreprises', 'formateur-activation', 'Activation de l’espace formateur', partial(trainer_access_email, 'activation', DEMO_LINK))
    add('Formateurs et entreprises', 'formateur-reset', 'Réinitialisation du mot de passe formateur', partial(trainer_access_email, 'reset', DEMO_LINK))
    for key, title, ttl in [('activation', 'Activation', 72 * 3600), ('reset', 'Réinitialisation du mot de passe', 1800)]:
        add('Formateurs et entreprises', 'entreprise-' + key, title + ' · Espace entreprise', partial(company_access_email, DEMO_LINK, ttl))
    for layout, title in [('crm', 'Signature CRM'), ('letter', 'Courrier personnel')]:
        add('Formateurs et entreprises', 'message-' + layout, 'Message libre · ' + title, partial(composer, False, layout=layout))
    add('Formateurs et entreprises', 'diffusion-entreprises', 'Diffusion groupée aux entreprises', partial(
        composer, False, eyebrow='RELATIONS ENTREPRISES', subject='Candidatures en alternance',
        body='Bonjour,\n\nJe vous transmets un exemple de candidature en alternance.'))
    for action, title in [('unavailable', 'Indisponibilités déclarées'), ('available', 'Disponibilités rétablies')]:
        snapshot = dict(trainer_id='exemple', nom='Martin', prenom='Camille', email=DEMO_EMAIL, action=action,
                        dates=[f'{year}-09-06'], courses=[], reason='Exemple', created_at=f'{year}-09-01T10:00:00+02:00')
        add('Notifications internes', 'planning-' + action, title + ' · Formateur',
            lambda snapshot=snapshot: render_availability_notification(snapshot)[1])
    add('Notifications internes', 'pieces-recues', 'Nouvelles pièces déposées', lambda: brand_existing_email(
        '[ADMIN] Nouvelles pièces déposées (EXEMPLE)', render_template('mail_new_docs_admin.html',
        numero='EXEMPLE', nom='Martin', prenom='Camille', fichiers=['CV-exemple.pdf'])))
    add('Notifications internes', 'alerte-brevo', 'Alerte du service de messagerie', lambda: brand_existing_email(
        '⚠️ ALERTE CRITIQUE – Échec API Brevo', brevo_alert_html('Exemple d’alerte du service.', datetime(year, 9, 1, 10))))
    order = ('Candidatures BTS', 'Parcoursup', 'Scolarité BTS', 'Parcours sécurité', 'Titres professionnels',
             'Formateurs et entreprises', 'Notifications internes')
    return entries, {group: groups[group] for group in order}


def register_mail_catalogue(app, require_admin):
    @app.get('/admin/modeles-de-mails')
    def admin_mail_catalogue():
        if not require_admin():
            abort(403)
        mode = request.args.get('modalite', 'presentiel')
        years = (ADMISSION_YEAR, ADMISSION_YEAR - 1)
        year = request.args.get('rentree', ADMISSION_YEAR, type=int)
        course = request.args.get('formation', 'MOS')
        if course not in BTS_LABELS or mode not in ('presentiel', 'distanciel') or year not in years:
            abort(400)
        entries, groups = catalogue(mode, year, course)
        model = entries.get(request.args.get('modele', 'accuse_reception'))
        if model is None:
            abort(404)
        return render_template('mail_catalogue.html', title='Modèles de mails · Intégrale Academy',
                               groups=groups, model=model, mode=mode, year=year, years=years, course=course, courses=BTS_LABELS,
                               preview=preview_html(model['render']()))
