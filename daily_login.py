"""Seven weekly login scenes, selected by the calendar day in Paris."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from flask import request

PARIS = ZoneInfo('Europe/Paris')
DAYS = ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')
TONES = ('olive', 'ochre', 'forest', 'clay', 'graphite', 'moss', 'sepia')
SCENES = {
    'student': (
        ('Deux étudiants de BTS préparent un projet devant le tableau de leur salle de cours.', 'Chaque semaine, un nouveau départ.'),
        ('Un étudiant vérifie des pièces comptables à son bureau.', 'Tes idées prennent forme.'),
        ('Deux étudiants travaillent sur un dossier de commerce international.', 'Avancer ensemble.'),
        ('Un étudiant présente le plan d’un site à sa promotion.', 'Prendre la parole, partager ses idées.'),
        ('Un étudiant participe à un cours en visioconférence sur son ordinateur.', 'Ton campus, où que tu sois.'),
        ('Une étudiante travaille ses cours sur sa tablette avec un stylet.', 'Un peu de curiosité, beaucoup de possibilités.'),
        ('Un groupe d’étudiants découvre Londres au bord de la Tamise.', 'Découvrir Londres avec ta promotion.'),
    ),
    'company': ((
        'Une tutrice et un alternant font le point sur le planning de leur entreprise.',
        'Faire grandir les talents, ensemble.',
    ),) * 7,
    'trainer': (
        ('Une formatrice anime un atelier avec deux étudiants en sécurité.', 'Transmettre et donner envie.'),
        ('Une formatrice explique un tableau à un apprenti en comptabilité.', 'Préparer les réussites de demain.'),
        ('Une formatrice et deux étudiants discutent d’un dossier autour d’une table.', 'Un accompagnement qui fait la différence.'),
        ('Une participante échange avec le groupe pendant un cours en visioconférence.', 'Garder le lien, à chaque cours.'),
        ('Une formatrice et deux apprentis préparent un exercice sur un plan de site.', 'Partager les idées, enrichir les parcours.'),
        ('Un intervenant présente un graphique à ses étudiants.', 'Faire progresser chaque étudiant.'),
        ('Une conseillère échange avec un apprenant lors d’un entretien individuel.', 'Accompagner chaque parcours.'),
    ),
}


def login_scene(role, now=None):
    if role not in SCENES:
        raise ValueError('Unknown login role')
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    day = current.astimezone(PARIS).weekday()
    alt, caption = SCENES[role][day]
    return dict(role=role, day=DAYS[day], tone=TONES[(day + {'student': 0, 'trainer': 3, 'company': 4}[role]) % 7],
                image=('admissions/daily/company-space-illustration.webp' if role == 'company' else f'admissions/daily/{role}-{DAYS[day]}.webp'), alt=alt, caption=caption)


def register_daily_login(app):
    @app.context_processor
    def daily_login_context():
        role = {'candidate_login': 'student', 'trainer_login': 'trainer',
                'company_login': 'company', 'company_forgot_password': 'company',
                'company_password': 'company'}.get(request.endpoint)
        return {'daily_login': login_scene(role) if role else None}
