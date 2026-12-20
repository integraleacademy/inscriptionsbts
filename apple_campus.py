"""Public Apple entry point and session-scoped, read-only screens for the app."""
from contextlib import closing
import hmac
import os
import re

from flask import abort, g, jsonify, make_response, render_template, request, session

from campus_store import published_store_id
from campus_visit import register_campus_visit
from candidate_access import get_authenticated_student
from planning import _has_table
from planning_portal import get_portal_today, get_portal_week
from trainer_access import get_authenticated_trainer
from training_programs import program_name


def reply(data, status=200):
    response = make_response(jsonify(data), status)
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.vary.add('Cookie')
    return response


def mobile_snapshot(conn):
    # Login opens the portal first, which initializes the calendar. Do not run
    # school-year migrations or compete with the attendance worker during refresh.
    conn.execute('PRAGMA query_only=ON')
    conn.execute('BEGIN')
    return _has_table(conn, 'planning_course_groups')


def register_apple_campus(app, db_connect):
    def specimen_signer():
        # A demonstration can only request the fixed, watermarked Wallet sample.
        from student_wallet import current_signer
        with closing(db_connect()) as conn:
            conn.execute('PRAGMA query_only=ON')
            return current_signer(conn, app.secret_key)

    register_campus_visit(app, specimen_signer)

    @app.context_processor
    def student_download():
        if not request.path.startswith('/espace/') or getattr(g, 'student_preview', None):
            return {}
        native = 'IntegraleCampus/' in request.user_agent.string
        return dict(campus_native=native, campus_store_id=None if native else published_store_id())

    @app.get('/application')
    def apple_campus_info():
        testflight = os.getenv('CAMPUS_TESTFLIGHT_CODE', '')
        return render_template('apple_campus.html', privacy=False,
                               store_id=published_store_id(),
                               testflight=testflight if re.fullmatch(r'[A-Za-z0-9]{8}', testflight) else None)

    @app.get('/application/confidentialite')
    def apple_campus_privacy():
        return render_template('apple_campus.html', privacy=True)

    @app.get('/application/ios/student/accueil')
    def apple_student_home():
        # A device cannot pick a different dossier or promotion.
        if request.args:
            return reply({'error': 'Paramètre inattendu.'}, 400)
        if getattr(g, 'student_preview', None) or session.get('_trainer_preview'):
            return reply({'error': 'Connecte-toi avec ton compte étudiant.'}, 401)
        person = get_authenticated_student(app, db_connect)
        if not person:
            return reply({'error': 'Connecte-toi à ton espace étudiant.'}, 401)

        from admission_journey import admission_journey
        from student_hub import overview
        from student_workspace import student_events

        cid = person['candidate_id']
        with closing(db_connect()) as conn:
            if not mobile_snapshot(conn):
                return reply({'error': 'Planning temporairement indisponible.'}, 503)
            record = conn.execute("""SELECT id,prenom,bts,statut,rentree_annee,created_at,
                                     date_confirmee,date_reconfirmee,commentaires
                                     FROM candidats WHERE id=?""", (cid,)).fetchone()
            if not record or not admission_journey(conn, dict(record))['enrolled']:
                return reply({'error': 'Retrouve le suivi de ta candidature dans ton espace.'}, 403)
            schedule = get_portal_today(conn, 'student', cid, initialize=False)
            events = student_events(conn, person) if _has_table(conn, 'absence_request_events') else []
            info = overview(conn, dict(record), [e for e in events if e['candidate_id'] == cid])
        upcoming = [c for c in schedule['courses'] if c['live_state'] in ('ongoing', 'upcoming')]
        upcoming.extend(schedule['next_courses'])
        lesson = None
        if upcoming:
            course = upcoming[0]
            lesson = dict(subject=course['subject_name'], title=course['title'],
                          day=course['date_label'], start=course['start'], end=course['end'],
                          live=course['live_state'] == 'ongoing', room=course['room_name'],
                          trainer=course['trainer_name'], zoom=course.get('zoom_url') or '')
        # Only send action labels. Messages and documents stay inside the portal.
        return reply(dict(firstName=record['prenom'] or '', program=program_name(record['bts']),
                          day=schedule['today_label'], status=schedule['day_label'],
                          nextLesson=lesson, tasks=info['tasks'], unread=info['unread']))

    @app.get('/application/ios/<role>/semaine')
    def apple_campus_week(role):
        if role not in ('student', 'trainer'):
            abort(404)

        if set(request.args) - {'date'} or len(request.args.getlist('date')) > 1:
            return reply({'error': 'Date invalide.'}, 400)
        if getattr(g, 'student_preview', None) or session.get('_trainer_preview'):
            return reply({'error': 'Connectez-vous avec votre compte personnel.'}, 401)
        if role == 'student':
            person = get_authenticated_student(app, db_connect)
            member = person and person['candidate_id']
        else:
            person = get_authenticated_trainer(app, db_connect)
            member = person and person['id']
        if not member:
            return reply({'error': 'Connectez-vous à votre espace.'}, 401)
        with closing(db_connect()) as conn:
            if not mobile_snapshot(conn):
                return reply({'error': 'Planning temporairement indisponible.'}, 503)
            try:
                week = get_portal_week(conn, role, member, request.args.get('date'), initialize=False)
            except ValueError:
                return reply({'error': 'Date invalide.'}, 400)
        secret = app.secret_key
        owner = hmac.new(secret.encode() if isinstance(secret, str) else secret,
                         f'ios-calendar:{role}:{member}:{person["version"]}'.encode(), 'sha256').hexdigest()
        days = []
        for day in week['days']:
            courses = [dict(id=str(c['id']), start=c['start'], end=c['end'], subject=c['subject_name'],
                            title=c['title'], room=c['room_name'], trainer=c['trainer_name'])
                       for c in day['courses']]
            days.append(dict(date=day['date'], label=day['label'], status=day['day_label'], courses=courses))
        return reply(dict(owner=owner, start=week['week_start'], today=week['today'],
                          label=week['week_label'], message='' if week['courses'] else week['empty_message'], days=days))
