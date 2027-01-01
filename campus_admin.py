"""Enrollment directory, contextual student records and administration search."""
import campus_rules
import school_history
from attendance_metrics import totals as attendance_totals
import grade_averages
from person_names import person_name
from training_programs import program_name
from contextlib import closing
from datetime import datetime, timezone
import json
import secrets
import unicodedata
from urllib.parse import parse_qs, urlencode, urlsplit

from flask import abort, current_app, flash, jsonify, redirect, render_template, request, session, url_for
from cyclades_data import directory_indicators
from candidate_messages import _equal, _recipient
from candidate_statuses import employers_by_student
from promotions import assign_candidate_promotion, list_promotions
from teaching import schema as teaching_schema
from opco_contracts import directory_contracts, tables

ENROLLED = ('confirmee', 'reconfirmee')
ENROLLMENT_FILTERS = ('q', 'bts', 'mode', 'promotion', 'contract', 'rentree', 'carte_etudiante_manquante')


def enrollment_return_url(value):
    """Restore only a local enrollment directory and its supported filters."""
    if not value:
        return None
    try:
        target = urlsplit(value)
    except ValueError:
        return None
    if target.scheme or target.netloc or target.path != url_for('admin_enrollments'):
        return None
    query = parse_qs(target.query)
    return url_for('admin_enrollments', **{name: query[name][0] for name in ENROLLMENT_FILTERS if name in query})


def key(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', str(value or '').casefold()) if not unicodedata.combining(c))


def csrf():
    if not session.get('_campus_csrf'):
        session['_campus_csrf'] = secrets.token_urlsafe(32)
    return session['_campus_csrf']


def enrolled_rows(conn):
    # Account tables are created on demand. A legacy account may predate login tracking.
    login_columns = 'NULL AS last_login_at, 0 AS history_incomplete'
    login_joins = ''
    if {'student_accounts', 'student_account_members', 'student_login_activity'} <= tables(conn):
        login_columns = 'l.last_login_at, a.id IS NOT NULL AND l.account_id IS NULL AS history_incomplete'
        login_joins = '''LEFT JOIN student_account_members m ON m.candidate_id=c.id
                         LEFT JOIN student_accounts a ON a.id=m.account_id
                         LEFT JOIN student_login_activity l ON l.account_id=a.id'''
    rows = [dict(r) for r in conn.execute(f'''SELECT c.id,c.nom,c.prenom,c.bts,c.mode,c.email,c.tel,c.statut,
        c.rentree_annee,c.numero_dossier,c.label_carte_etudiante,c.fichiers_photo,c.date_naissance,
        p.id AS promotion_id,p.nom AS promotion_name,p.active AS promotion_active,{login_columns}
        FROM candidats c LEFT JOIN student_promotions s ON s.candidate_id=c.id
        LEFT JOIN promotions p ON p.id=s.promotion_id {login_joins}
        WHERE c.statut IN (?,?) ORDER BY c.nom,c.prenom''', ENROLLED)]
    for row in rows:
        try:
            row['copy_email'] = _recipient(row, 'email')
        except ValueError:
            row['copy_email'] = ''
        try:
            photos = json.loads(row.pop('fichiers_photo') or '[]')
        except (TypeError, ValueError):
            photos = []
        row['photo_url'] = url_for('admin_candidate_photo', cid=row['id']) if isinstance(photos, list) and any(isinstance(p, str) and p for p in photos) else ''
    return rows


def sheet_context(conn, cid):
    teaching_schema(conn)
    conn.commit()
    events = [dict(r) for r in conn.execute('SELECT * FROM student_attendance WHERE candidate_id=? AND deleted=0 AND date>=? ORDER BY date DESC,start_min DESC', (cid,campus_rules.TRACKING_START))]
    submissions = []
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='absence_requests'").fetchone():
        submissions = [dict(r) for r in conn.execute("""SELECT r.id,r.status,r.submitted_at
            FROM absence_requests r LEFT JOIN student_attendance a ON a.id=r.attendance_id AND a.candidate_id=r.candidate_id
            WHERE r.candidate_id=? AND ((a.date>=? AND a.deleted=0) OR r.attendance_id GLOB ?)
            ORDER BY r.submitted_at DESC""", (cid,campus_rules.TRACKING_START,school_history.HISTORY_PREFIX+'*'))]
    grades = [dict(r) for r in conn.execute('''SELECT h.id,h.title,h.evaluation_date,h.due_date,h.scale,h.coefficient,h.published,
        g.score,g.status,g.comment,
        hg.subject_id,s.name AS subject_name,p.bts
        FROM teaching_homework h LEFT JOIN teaching_grades g ON g.homework_id=h.id AND g.candidate_id=?
        LEFT JOIN student_promotions sp ON sp.candidate_id=?
        LEFT JOIN promotions p ON p.id=sp.promotion_id
        LEFT JOIN teaching_homework_groups hg ON hg.homework_id=h.id AND hg.promotion_id=sp.promotion_id
        LEFT JOIN planning_subject_catalog s ON s.id=hg.subject_id
        WHERE g.candidate_id IS NOT NULL OR hg.subject_id IS NOT NULL
        ORDER BY h.evaluation_date DESC,h.created_at DESC''', (cid, cid))]
    history = school_history.history_for(conn,cid)
    archived = bool(history and history['action']=='archive')
    all_events = list(events)
    if history:
        history['events'].sort(key=lambda e:e[1], reverse=True)
        if not archived:
            all_events.extend(school_history.student_attendance(history)['events'])
        for note in history['grades']:
            grades.append(dict(note, history=True, comment='', evaluation_date=note['day'], due_date=note['day'],
                               subject_name=note['subject'], bts=history['class_code'][:-1], published=False))
        grades.sort(key=lambda g:g['evaluation_date'] or g['due_date'] or '',reverse=True)
    published = [g for g in grades if (g['published'] or (g.get('history') and not archived)) and g['subject_id'] is not None]
    average = grade_averages.cumulative(conn, published[0]['bts'], published) if published else None
    trip = None
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='voyage_londres_inscriptions'").fetchone():
        trip = conn.execute('SELECT * FROM voyage_londres_inscriptions WHERE candidat_id=?', (cid,)).fetchone()
    metrics = attendance_totals(all_events)
    return dict(school_history=history, attendance_events=events, absence_submissions=submissions, student_grades=grades,
                attendance_metrics=metrics,
                student_average=average, london_trip=dict(trip) if trip else None,
                absence_minutes=metrics['absence']['minutes'], lateness_count=metrics['late']['count'])


FUNCTIONS = [
    ('Candidatures', '/admin', 'Dossiers, admissions, documents'),
    ('Inscriptions', '/admin/inscriptions', 'Étudiants inscrits, contrat, affectation à une promotion'),
    ('Modèles de mails', '/admin/modeles-de-mails', 'Aperçus des e-mails de candidature, Parcoursup et scolarité'),
    ('Messagerie', '/admin/messagerie', 'Envoyer des mails et SMS aux étudiants, formateurs, entreprises'),
    ('Promotions', '/admin/promotions', 'Classes, groupes et années'),
    ('Plannings', '/admin/planning', 'Cours, Zoom, salles, calendrier'),
    ('Matières', '/admin/matieres', 'Référentiels et programmes'),
    ('Notes et bulletins', '/admin/bulletins', 'Relevés de notes, résultats par semestre et appréciations'),
    ('Salles', '/admin/salles', 'Salles de cours'),
    ('Formateurs', '/admin/formateurs', 'Enseignants et accès'),
    ('Entreprises', '/admin/entreprises', 'Employeurs et alternants'),
    ('Historique NetYParéo', '/admin/historique-scolaire', 'Notes, absences, retards et départs anticipés'),
    ('Assiduité', '/admin/assiduite', 'Absences, retards, présence'),
    ('Justificatifs', '/admin/assiduite/justificatifs', 'Demandes à traiter'),
    ('Voyage à Londres', '/admin/voyage-londres', 'Passeport, convention, transport, hébergement'),
    ('Paramètres', '/admin/parametres', 'Connexions OPCO, OpenAI, configuration'),
]


def register_campus_admin(app, db_connect, require_admin):
    def guard(write=False):
        if not require_admin(): abort(403)
        if write and not _equal(request.headers.get('X-CSRF-Token') or request.form.get('csrf_token'), session.get('_campus_csrf')):
            abort(400, 'La page a expiré. Rechargez-la.')

    from report_cards import register_reports
    register_reports(app, db_connect, guard)
    school_history.register_history(app, db_connect, guard)

    @app.context_processor
    def campus_context():
        return dict(campus_csrf=csrf)

    @app.get('/admin/inscriptions')
    @app.get('/admin/inscriptions/donnees', endpoint='admin_enrollments_data')
    def admin_enrollments():
        if not require_admin(): return redirect('/login')
        data_request = request.endpoint == 'admin_enrollments_data'
        # Old links/bookmarks may still open the data URL in a browser. Keep
        # fetch requests as JSON, but send page navigation to the directory.
        if data_request and (request.headers.get('Sec-Fetch-Mode') == 'navigate' or
                             request.accept_mimetypes['text/html'] > request.accept_mimetypes['application/json']):
            query = urlencode(list(request.args.items(multi=True)))
            return redirect(url_for('admin_enrollments') + ('?' + query if query else ''))
        filters = {name:request.args.get(name,'').strip() for name in ENROLLMENT_FILTERS}
        with closing(db_connect()) as conn:
            promotions = list_promotions(conn, bts=filters['bts'], active_only=True)
            # Changing the formation can submit the promotion from the previous selection.
            if filters['bts'] and filters['promotion'] not in ('', 'none') and conn.execute(
                    'SELECT 1 FROM promotions WHERE id=? AND bts<>?',
                    (filters['promotion'], filters['bts'])).fetchone():
                filters['promotion'] = ''
                if not data_request:
                    return redirect(url_for('admin_enrollments', **{k: v for k, v in filters.items() if v}))
            rows = enrolled_rows(conn)
            configured = directory_contracts(current_app, conn, rows, include_linked_contracts=True)
            contracts = {r['id']: r.pop('linked_contracts') for r in rows}
            employers = employers_by_student(conn, contracts)
            for row in rows:
                row['employer'] = employers.get(row['id'])
            exam_year = directory_indicators(conn, rows)
        for name, value in filters.items():
            if not value or name == 'contract': continue
            if name == 'q': rows = [r for r in rows if all(word in key(' '.join(str(r.get(k) or '') for k in ('nom','prenom','email','numero_dossier'))) for word in key(value).split())]
            elif name == 'promotion': rows = [r for r in rows if (not r['promotion_id'] if value=='none' else r['promotion_id']==value)]
            elif name == 'rentree': rows = [r for r in rows if str(r['rentree_annee'] or 2026)==value]
            elif name == 'carte_etudiante_manquante': rows = [r for r in rows if r['label_carte_etudiante'] not in (1,'1',True,'true','True','on','yes')]
            else: rows = [r for r in rows if r.get(name)==value]
        # Discover within the other filters, including when a contract filter has
        # no matches yet. Otherwise unchecked students could never enter the list.
        discovery = [r['id'] for r in rows if r['contract_needs_check']]
        if filters['contract']:
            rows = [r for r in rows if r['contract'] == filters['contract']]
        stats = dict(total=len(rows), with_contract=sum(r['contract']=='yes' for r in rows),
                     without_contract=sum(r['contract']=='no' for r in rows),
                     unverified=sum(r['contract']=='linked' for r in rows),
                     unassigned=sum(not r['promotion_id'] for r in rows),
                     remote=sum(r['mode']=='distanciel' for r in rows))
        context = dict(rows=rows, promotions=promotions, filters=filters, stats=stats, exam_year=exam_year,
                       enrollments_return_url=url_for('admin_enrollments', **{name:value for name,value in filters.items() if value}),
                       discovery=discovery, opco_configured=configured, title='Inscriptions · Intégrale Academy')
        if data_request:
            return jsonify(ok=True, stats_html=render_template('_enrollment_stats.html', **context),
                           rows_html=render_template('_enrollment_rows.html', **context), discovery=discovery)
        return render_template('enrollments.html', **context)

    @app.post('/admin/inscriptions/affecter')
    def admin_enrollments_assign():
        guard(True)
        data = request.get_json(silent=True) or {}
        if not isinstance(data,dict): abort(400)
        ids, pid = data.get('ids'), data.get('promotion_id')
        if not isinstance(ids,list) or not ids or len(ids)>500 or not all(isinstance(i,str) for i in ids) or not isinstance(pid,str) or not pid:
            return jsonify(ok=False,error='Sélectionnez des étudiants et une promotion.'),400
        try:
            with closing(db_connect()) as conn:
                list_promotions(conn)
                conn.commit()
                conn.execute('BEGIN IMMEDIATE')
                for cid in set(ids):
                    row = conn.execute('SELECT statut FROM candidats WHERE id=?',(cid,)).fetchone()
                    if not row or row['statut'] not in ENROLLED:
                        raise ValueError('Un dossier sélectionné n’est plus une inscription confirmée. Actualisez la page.')
                    assign_candidate_promotion(conn,cid,pid)
                conn.commit()
        except (ValueError,LookupError) as error:
            return jsonify(ok=False,error=str(error)),400
        return jsonify(ok=True,count=len(set(ids)))

    @app.get('/admin/recherche')
    def admin_global_search():
        guard()
        query=key(request.args.get('q','')[:160]).strip()
        results=[]
        if query:
            with closing(db_connect()) as conn:
                for r in conn.execute('SELECT id,nom,prenom,bts,mode,rentree_annee,email,numero_dossier FROM candidats WHERE bts_duplicate_of IS NULL ORDER BY nom,prenom'):
                    if all(w in key(' '.join(str(r[k] or '') for k in ('nom','prenom','bts','email','numero_dossier'))) for w in query.split()):
                        results.append(dict(label=person_name(r['nom'],r['prenom']), detail=f"{program_name(r['bts'])} · {r['rentree_annee'] or 2026}", mode=r['mode'], url='/admin/candidat/'+r['id'],kind='Étudiant'))
                        if len(results)>=15: break
                # Separate limits keep a common name from hiding other types.
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if 'trainers' in tables:
                    matches = 0
                    for r in conn.execute('SELECT id,nom,prenom,email,active FROM trainers ORDER BY nom,prenom'):
                        if all(w in key(' '.join(str(r[k] or '') for k in ('nom','prenom','email'))) for w in query.split()):
                            results.append(dict(label=person_name(r['nom'],r['prenom']), detail=(r['email'] or 'E-mail à renseigner') + (' · Désactivé' if not r['active'] else ''), url='/admin/formateurs/'+r['id'], kind='Formateur'))
                            matches += 1
                            if matches >= 15: break
                if 'companies' in tables:
                    matches = 0
                    for r in conn.execute('SELECT id,name,contact,email,phone,siret,active FROM companies ORDER BY name'):
                        if all(w in key(' '.join(str(r[k] or '') for k in ('name','contact','email','phone','siret'))) for w in query.split()):
                            results.append(dict(label=r['name'], detail=' · '.join(v for v in (r['contact'],r['siret'],'Désactivée' if not r['active'] else '') if v), url='/admin/entreprises/'+r['id'], kind='Entreprise'))
                            matches += 1
                            if matches >= 15: break
                if 'promotions' in tables:
                    matches = 0
                    for r in conn.execute('SELECT id,nom,bts,rentree_annee FROM promotions ORDER BY nom'):
                        if all(w in key(f"{r['nom']} {r['bts']} {r['rentree_annee']}") for w in query.split()):
                            results.append(dict(label=r['nom'], detail=f"{program_name(r['bts'])} · {r['rentree_annee']}", url='/admin/planning?'+urlencode({'promotion_id':r['id']}), kind='Promotion'))
                            matches += 1
                            if matches >= 10: break
        for label,url,detail in FUNCTIONS:
            if not query or all(w in key(label+' '+detail) for w in query.split()):
                results.append(dict(label=label,url=url,detail=detail,kind='Fonction'))
        response=jsonify(results=results)
        response.headers['Cache-Control']='private, no-store'
        return response

    @app.post('/admin/candidat/<cid>/londres')
    def admin_candidate_london(cid):
        guard(True)
        with closing(db_connect()) as conn:
            student=conn.execute('SELECT mode FROM candidats WHERE id=?',(cid,)).fetchone()
            if not student: abort(404)
            if student['mode']!='presentiel': abort(400,'Le voyage est réservé au présentiel.')
            now=datetime.now(timezone.utc).isoformat()
            conn.execute('BEGIN IMMEDIATE')
            old=conn.execute('SELECT * FROM voyage_londres_inscriptions WHERE candidat_id=?',(cid,)).fetchone()
            if old and old['updated_at'] != request.form.get('version'):
                abort(409,'Le suivi a changé. Rechargez la fiche.')
            convention=request.form.get('convention','À faire')
            if convention not in ('À faire','Éditée','Signée','Transmise OPCO'): abort(400)
            values=[int(request.form.get(k)=='on') for k in ('opco','billet','hebergement','immigration')]
            if old:
                conn.execute('UPDATE voyage_londres_inscriptions SET convention=?,opco=?,billet=?,hebergement=?,immigration=?,updated_at=? WHERE candidat_id=?',(convention,*values,now,cid))
            else:
                conn.execute('INSERT INTO voyage_londres_inscriptions(id,candidat_id,convention,opco,billet,hebergement,immigration,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)',(secrets.token_hex(16),cid,convention,*values,now,now))
            conn.commit()
        flash('Suivi du voyage enregistré.','success')
        return redirect('/admin/candidat/'+cid+'#londres',code=303)

    @app.after_request
    def private_campus(response):
        if request.path.startswith(('/admin/inscriptions', '/admin/recherche', '/admin/candidat/')):
            response.headers['Cache-Control'] = 'private, no-store'
        return response
