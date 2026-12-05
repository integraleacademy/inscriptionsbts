"""Public iOS entry point and the signed-in mobile timetable."""
from contextlib import closing
import hmac
import os
import re

from flask import abort, g, jsonify, make_response, render_template, request, session

from candidate_access import get_authenticated_student
from planning_portal import get_portal_week
from trainer_access import get_authenticated_trainer


def register_apple_campus(app, db_connect):
    @app.get('/application')
    def apple_campus_info():
        store_id = os.getenv('CAMPUS_APP_STORE_ID', '')
        testflight = os.getenv('CAMPUS_TESTFLIGHT_CODE', '')
        return render_template('apple_campus.html', privacy=False,
                               store_id=store_id if re.fullmatch(r'[0-9]{6,14}', store_id) else None,
                               testflight=testflight if re.fullmatch(r'[A-Za-z0-9]{8}', testflight) else None)

    @app.get('/application/confidentialite')
    def apple_campus_privacy():
        return render_template('apple_campus.html', privacy=True)

    @app.get('/application/ios/<role>/semaine')
    def apple_campus_week(role):
        if role not in ('student', 'trainer'):
            abort(404)

        def reply(data, status=200):
            response = make_response(jsonify(data), status)
            response.headers['Cache-Control'] = 'private, no-store'
            response.headers['Referrer-Policy'] = 'no-referrer'
            response.vary.add('Cookie')
            return response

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
            try:
                week = get_portal_week(conn, role, member, request.args.get('date'))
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
                          label=week['week_label'], message=week['empty_message'], days=days))
