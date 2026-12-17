"""Private training area. Reuse the portal views with a separate database and session."""
from contextlib import closing
from datetime import datetime
import hmac
from io import BytesIO
import json
import os
from pathlib import Path
import re
import secrets
from tempfile import TemporaryDirectory
from threading import RLock
import time
from zoneinfo import ZoneInfo

from flask import abort, g, jsonify, redirect, render_template, request, session, url_for

ROOT = '/admin/tests'
NOW = datetime(2027, 1, 21, 10, 0, tzinfo=ZoneInfo('Europe/Paris'))
LOCK = RLock()
ORAL_REMINDER = 'Pense à préparer ton oral de vendredi. Les consignes sont dans « Mes devoirs ».'

# Only local school operations. Never proxy login, public documents, uploads,
# AI, messaging, signers, external appointments or background jobs.
READ = frozenset({
    'personal_memos', 'student_dashboard', 'espace_candidat', 'student_results', 'student_documents',
    'student_calendar_document', 'student_company', 'student_absences',
    'student_absence_detail', 'student_absence_guide', 'student_absence_bulk',
    'student_news', 'student_planning', 'student_planning_month', 'student_planning_pdf',
    'trainer_dashboard', 'trainer_planning', 'trainer_planning_month', 'trainer_planning_pdf',
    'trainer_availability', 'trainer_availability_state', 'trainer_availability_courses',
    'trainer_reports', 'teaching_index', 'teaching_course', 'teaching_state',
    'gradebook_index', 'gradebook_state', 'company_dashboard', 'company_planning_pdf',
    'company_attendance_csv', 'student_card_document', 'student_card_image', 'student_certificate',
    'admin_reports', 'admin_grade_export',
})
WRITE = frozenset({'personal_memos', 'teaching_save', 'gradebook_save', 'gradebook_grades', 'trainer_reports',
                   'trainer_concern', 'student_news', 'trainer_availability_preview',
                   'trainer_availability_commit', 'admin_reports', 'resolve_teaching_concern'})


def populate(conn):
    from candidate_access import _schema as accounts
    from trainer_access import _schema as trainers
    from student_workspace import ensure_workspace_schema
    import teaching
    import report_cards

    conn.execute('ALTER TABLE logs ADD COLUMN cid TEXT')
    accounts(conn)
    trainers(conn)
    teaching.schema(conn)
    ensure_workspace_schema(conn)
    report_cards.ensure_schema(conn)
    stamp = NOW.isoformat()
    conn.execute("""INSERT INTO promotions VALUES('mos','BTS MOS · Groupe test','MOS',1,2026,
                    '2026-09-01','2028-07-01',1,0,?,?)""", (stamp, stamp))
    conn.execute("""INSERT INTO trainers(id,nom,prenom,email,password_hash,created_at,updated_at)
                    VALUES('lucie','BERNARD','Lucie','lucie@example.invalid','disabled',?,?)""", (stamp, stamp))
    conn.execute("INSERT INTO trainer_promotions VALUES('lucie','mos')")
    for cid, name, first in [('camille','LEROY','Camille'), ('noe','MARTIN','Noé')]:
        conn.execute("""INSERT INTO candidats(id,nom,prenom,email,date_naissance,bts,mode,numero_dossier,
            rentree_annee,statut,created_at,slug_public,commentaires)
            VALUES(?,?,?,?,'2006-02-12','MOS','presentiel',?,2026,'confirmee',?,?,?)""",
                     (cid, name, first, cid+'@example.invalid', 'TEST-'+cid.upper(), stamp, cid, ORAL_REMINDER))
        conn.execute("INSERT INTO student_promotions VALUES(?,'mos',?)", (cid, stamp))
    conn.execute("INSERT INTO student_accounts VALUES('camille','disabled',0,1,0,0)")
    conn.execute("INSERT INTO student_account_members VALUES('camille','camille')")
    conn.execute("""INSERT INTO companies(id,name,contact,email,password_hash,created_at,updated_at,city)
        VALUES('horizon','Horizon Sécurité','Alex Lemaire','horizon@example.invalid','disabled',?,?,'Paris')""",
                 (stamp, stamp))
    conn.execute("""INSERT INTO company_students VALUES
                 ('camille','horizon','2026-09-01','2028-06-30','Alex Lemaire',?)""", (stamp,))
    for sid, subject, color in [('gestion','Management opérationnel','#225187'),
                                 ('culture','Culture générale et expression','#127569')]:
        conn.execute("INSERT INTO planning_subjects VALUES(?,'mos',?,'lucie',?,80)", (sid, subject, color))

    for day, sid, title, status in [
        (5,'gestion','Organisation d’un poste de sécurité','present'),
        (7,'culture','Analyse d’un article de presse','absent'),
        (12,'gestion','Planification des équipes','present'),
        (14,'culture','Argumentation et synthèse','late'),
        (18,'gestion','Gestion des incidents','absent'),
        (19,'culture','Préparation de l’oral','present'),
        (21,'gestion','Briefing de prise de poste', None),
        (22,'culture','Présentation orale', None),
        (26,'gestion','Exercice de mise en situation', None),
    ]:
        date = f'2027-01-{day:02d}'
        lesson = f'cours-{day}'
        conn.execute("""INSERT INTO planning_courses
            (id,promotion_id,subject_id,trainer_id,date,start_min,end_min,title,created_at,updated_at)
            VALUES(?,'mos',?,'lucie',?,540,660,?,?,?)""", (lesson, sid, date, title, stamp, stamp))
        conn.execute("INSERT INTO planning_course_groups VALUES(?,'mos',?)", (lesson, sid))
        if not status:
            continue
        conn.execute("INSERT INTO teaching_rollcalls VALUES(?,1,?,?,'lucie')", (lesson,date,date))
        if day != 19:
            conn.execute("""INSERT INTO teaching_journals VALUES(?,?,'[]',1,?,'lucie')""",
                         (lesson,title + '. Étude de cas en binôme et restitution devant le groupe.',date))
        event = None
        delay = 15 if status == 'late' else 0
        if status != 'present':
            event = 'suivi-'+str(day)
            conn.execute("""INSERT INTO student_attendance
              (id,candidate_id,date,start_min,end_min,kind,justification,created_at,updated_at)
              VALUES(?,'camille',?,540,?,?,?,?,?)""",
                         (event,date,540+delay if delay else 660,'late' if delay else 'absence',
                          'justified' if day==7 else 'pending',date,date))
        conn.execute("INSERT INTO teaching_attendance VALUES(?,'camille',?,?,?,?)",
                     (lesson,status,delay,event,1 if event else None))
        conn.execute("INSERT INTO teaching_attendance VALUES(?,'noe','present',0,NULL,NULL)", (lesson,))

    for day, sid, title, mark, note in [
        (5,'gestion','Consignes de sécurité',15,'Les consignes sont claires et précises.'),
        (12,'gestion','Planning d’équipe',13,'Pense à vérifier les temps de pause.'),
        (14,'culture','Synthèse de documents',16,'Bonne hiérarchisation des idées.'),
        (19,'culture','Expression écrite',14,'La conclusion mérite d’être développée.'),
        (22,'culture','Oral de cinq minutes',None,''),
    ]:
        hid, date = 'devoir-'+str(day), f'2027-01-{day:02d}'
        conn.execute("""INSERT INTO teaching_homework(id,course_id,title,instructions,due_date,scale,
            coefficient,published,created_at,updated_at,trainer_id,evaluation_date,scope_migrated)
            VALUES(?,'',?,?,?,20,1,1,?,?,'lucie',?,1)""",
                     (hid,title,'Présente un cas rencontré en entreprise et propose deux solutions.',date,stamp,stamp,date))
        conn.execute("INSERT INTO teaching_homework_groups VALUES(?,'mos',?)", (hid,sid))
        if mark is not None:
            conn.execute("INSERT INTO teaching_grades VALUES(?,'camille',?,'graded',?,?)", (hid,mark,note,stamp))
            conn.execute("INSERT INTO teaching_grades VALUES(?,'noe',?,'graded','Bon travail.',?)", (hid,mark-2,stamp))
    group = dict(conn.execute("SELECT * FROM promotions WHERE id='mos'").fetchone())
    term = report_cards.semesters(conn,group)[0]
    comments = {'gestion':'Camille organise son équipe avec méthode.', 'culture':'Progrès réguliers à l’écrit.'}
    conn.execute("""INSERT INTO report_card_comments VALUES('mos',?,1,'camille',?,?,1)""",
                 (term.year_start,'Bon semestre. Camille peut encore gagner en assurance à l’oral.',json.dumps(comments)))


def sample_pdf(response):
    # Mark every page, even when printed outside the portal.
    from pypdf import PdfReader, PdfWriter
    from reportlab.pdfgen.canvas import Canvas
    response.direct_passthrough = False
    writer = PdfWriter()
    for page in PdfReader(BytesIO(response.get_data())).pages:
        width, height = float(page.mediabox.width), float(page.mediabox.height)
        overlay = BytesIO()
        stamp = Canvas(overlay, pagesize=(width, height))
        stamp.translate(width/2, height/2)
        stamp.rotate(32)
        stamp.setFillColorRGB(.33, .13, 0, alpha=.19)
        stamp.setFont('Helvetica-Bold', min(width,height)/17)
        stamp.drawCentredString(0, 0, 'TEST - DOCUMENT FICTIF')
        stamp.save()
        page.merge_page(PdfReader(overlay).pages[0])
        writer.add_page(page)
    result = BytesIO()
    writer.write(result)
    response.set_data(result.getvalue())


def register(app, db, init_db, directory, require_admin):
    def prepare(reset=False):
        target = Path(directory()) / 'campus-tests-v1.sqlite'
        if reset or not target.exists():
            # No production snapshot. Only the normal empty schema and invented rows.
            with TemporaryDirectory(dir=target.parent) as temp, app.app_context():
                g.campus_test_db = Path(temp) / 'seed.sqlite'
                init_db()
                with closing(db()) as conn, conn:
                    populate(conn)
                os.replace(g.campus_test_db, target)
        # Earlier fixtures included an automatically-issued example. Clear only
        # that synthetic snapshot, never a document published by a tester.
        import sqlite3
        with closing(sqlite3.connect(target)) as test, test:
            version = test.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                test.execute("""DELETE FROM report_publications WHERE promotion_id='mos'
                    AND candidate_id='camille' AND semester=1 AND NOT EXISTS (
                    SELECT 1 FROM report_publication_log WHERE promotion_id='mos'
                    AND candidate_id='camille' AND semester=1)""")
            if version < 2:
                # Rename the homework link only in the original sample message.
                test.execute("""UPDATE candidats SET commentaires=? WHERE id IN ('camille','noe')
                    AND commentaires='Pense à préparer ton oral de vendredi. Les consignes sont dans Devoirs et notes.'""",
                    (ORAL_REMINDER,))
            if version < 3:
                # The initial schema predates the fictitious subjects. Link them
                # even if the first page opened after a reset is Mes résultats.
                from planning import ensure_planning_schema
                test.row_factory = sqlite3.Row
                ensure_planning_schema(test)
                test.execute("PRAGMA user_version=3")
        return target

    def guard():
        if not require_admin():
            abort(403)
        if not app.secret_key or app.secret_key in ('change-me',b'change-me'):
            abort(503)
        return session.setdefault('_school_test_token',secrets.token_urlsafe(32))

    @app.after_request
    def private_tests(response):
        if request.path == ROOT or request.path.startswith(ROOT+'/'):
            response.headers.update({'Cache-Control':'private, no-store', 'Referrer-Policy':'no-referrer',
                                     'X-Robots-Tag':'noindex, nofollow'})
            response.vary.add('Cookie')
        return response

    @app.route(ROOT, methods=['GET','POST'])
    def admin_tests():
        if not require_admin() and request.method == 'GET':
            return redirect(url_for('login', next=ROOT))
        token = guard()
        with LOCK:
            if request.method == 'POST':
                if not hmac.compare_digest(token.encode(),request.form.get('token','').encode()):
                    abort(403)
                prepare(reset=True)
                session.pop('_school_test_token',None)
                return redirect(ROOT,303)
            prepare()
        return render_template('admin_tests.html', title='Profils de test', test_token=token)

    @app.route(ROOT+'/<path:page>',methods=['GET','POST'])
    def school_test_portal(page):
        token = guard()
        if page.split('/')[0] not in ('espace','formateur','entreprise') and page.split('/')[:2] != ['admin','bulletins']:
            abort(404)
        # Match the original Flask rule in a fresh context. No real session or
        # identity crosses this boundary and no simulated login cookie is saved.
        env = dict(request.environ, PATH_INFO='/'+page, SCRIPT_NAME=ROOT, HTTP_COOKIE='')
        if request.method == 'POST':
            if request.mimetype not in ('application/json','application/x-www-form-urlencoded'):
                abort(415)
            # Let the outer after_request hooks read the same JSON independently.
            env['wsgi.input'] = BytesIO(request.get_data(cache=True))
        with LOCK, app.app_context(), app.request_context(env):
            endpoint = request.endpoint
            if (endpoint not in (WRITE if request.method=='POST' else READ)
                    or request.path.endswith(('/proposer', '.zip')) or '/consultation/' in request.path):
                return jsonify(ok=False,message='Action indisponible dans les profils de test.'),403
            g.campus_test_db = prepare()
            g.campus_test_time = NOW
            session.update(_trainer_csrf=token, _candidate_access_csrf=token, _company_csrf=token)
            auth = dict(version=1,expires_at=time.time()+3600)
            if request.path.startswith('/admin/bulletins'):
                session.update(admin_ok=True, _campus_csrf=token)
            elif request.path.startswith('/espace/'):
                session['_student_auth'] = dict(auth,account_id='camille',candidate_id='camille')
            elif request.path.startswith('/formateur'):
                session['_trainer_auth'] = dict(auth,trainer_id='lucie')
            else:
                session['_company_auth'] = dict(auth,company_id='horizon')
            response = app.make_response(app.dispatch_request())
            if response.mimetype == 'application/pdf' and response.status_code == 200 and endpoint != 'student_card_document':
                sample_pdf(response)
            if response.mimetype == 'text/html':
                # url_for already respects SCRIPT_NAME. Scope older root-relative
                # portal links as well, keeping shared public assets cacheable.
                html = response.get_data(as_text=True).replace(ROOT+'/static/','/static/')
                html = re.sub(r'((?:href|action)="/)(?=(?:formateur|espace|entreprise)(?:[/?#"]|$))',
                              lambda m: m[1]+ROOT[1:]+'/',html)
                response.set_data(html)
            return response
