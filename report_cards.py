"""Private, semester-based reports built from the existing teaching gradebook."""
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
import json
from zipfile import ZipFile

from flask import abort, flash, redirect, render_template, request, send_file, url_for
from werkzeug.utils import secure_filename

from person_names import person_name
import planning_years
import teaching
from training_programs import program_name


def ensure_schema(conn):
    # The gradebook owns its migrations. Avoid taking its write lock on every export.
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'trainers' not in tables:
        from trainer_access import _schema as trainer_schema
        trainer_schema(conn)
    if not {'teaching_homework_groups', 'teaching_grades', 'planning_subject_periods'} <= tables:
        teaching.schema(conn)
    conn.execute('''CREATE TABLE IF NOT EXISTS report_card_dates(
        promotion_id TEXT NOT NULL, year_start TEXT NOT NULL, cutoff TEXT NOT NULL,
        PRIMARY KEY(promotion_id, year_start))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS report_card_comments(
        promotion_id TEXT NOT NULL, year_start TEXT NOT NULL, semester INTEGER NOT NULL,
        candidate_id TEXT NOT NULL, overall TEXT NOT NULL, subjects TEXT NOT NULL, version INTEGER NOT NULL,
        PRIMARY KEY(promotion_id, year_start, semester, candidate_id))''')
    conn.commit()


@dataclass(frozen=True)
class Term:
    number: int
    start: str
    end: str
    period_id: str
    year_start: str
    year_end: str
    cutoff: str

    @property
    def year_label(self):
        return self.year_start[:4] + '–' + self.year_end[:4]

    @property
    def last_cutoff(self):
        return (date.fromisoformat(self.year_end) - timedelta(days=1)).isoformat()


def semesters(conn, promotion):
    years = planning_years.periods(promotion)
    cutoffs = dict(conn.execute('SELECT year_start,cutoff FROM report_card_dates WHERE promotion_id=?',
                                (promotion['id'],)))
    terms = []
    offset = 2 if len(years) == 1 and promotion.get('niveau') == 2 else 0
    for i, year in enumerate(years):
        start, end = map(date.fromisoformat, (year['start_date'], year['end_date']))
        # Keep summer assessments in the preceding year, without crossing into the next.
        if i + 1 < len(years):
            end = date.fromisoformat(years[i+1]['start_date']) - timedelta(days=1)
        if start >= end:
            continue
        default = date(end.year, 1, 31)
        if start.month not in (8, 9, 10) or not (start < default < end):
            default = start + (end - start) // 2
        cutoff = cutoffs.get(year['start_date'], default.isoformat())
        if not year['start_date'] <= cutoff < end.isoformat():
            cutoff = default.isoformat()
        next_day = (date.fromisoformat(cutoff) + timedelta(days=1)).isoformat()
        for half, (begin, finish) in enumerate(((year['start_date'], cutoff), (next_day, end.isoformat()))):
            terms.append(Term(offset + i*2 + half + 1, begin, finish, year['id'],
                              year['start_date'], end.isoformat(), cutoff))
    return terms


def number(value):
    if value is None:
        return '—'
    return format(Decimal(str(value)).quantize(Decimal('.01'), rounding=ROUND_HALF_UP), 'f').replace('.', ',')


def compact(value):
    return number(value).rstrip('0').rstrip(',')


def weighted(grades):
    points = weight = Decimal(0)
    for grade in grades:
        if grade['counted']:
            coef = Decimal(str(grade['coefficient']))
            points += Decimal(str(grade['score'])) * 20 * coef / Decimal(str(grade['scale']))
            weight += coef
    return points / weight if weight else None


def mean(values):
    values = [value for value in values if value is not None]
    return sum(values) / len(values) if values else None


def build_report(conn, promotion, term, today, *, subject_id=None):
    pid = promotion['id']
    roster = teaching.roster(conn, {'groups': [{'promotion_id': pid}]}, grading=True)
    subject_names, teachers = {}, defaultdict(set)
    for row in conn.execute('''SELECT s.id,s.name,t.nom,t.prenom FROM planning_subjects p
            JOIN planning_subject_periods y ON y.subject_id=p.id
            JOIN planning_subject_catalog_links l ON l.planning_subject_id=p.id
            JOIN planning_subject_catalog s ON s.id=l.subject_id
            LEFT JOIN trainers t ON t.id=p.trainer_id WHERE p.promotion_id=? AND y.period_id=?
            AND (? IS NULL OR s.id=?)''', (pid, term.period_id, subject_id, subject_id)):
        subject_names[row['id']] = row['name']
        if row['nom']:
            teachers[row['id']].add(person_name(row['nom'], row['prenom']))

    # Use the saved group of the assessment, even if the course has since moved.
    assignments = {}
    drafts = 0
    for row in conn.execute('''SELECT h.id,h.published,h.title,h.scale,h.coefficient,
            COALESCE(NULLIF(h.evaluation_date,''),h.due_date) AS day,
            hg.subject_id,s.name AS subject,t.nom,t.prenom
        FROM teaching_homework_groups hg JOIN teaching_homework h ON h.id=hg.homework_id
        LEFT JOIN planning_subject_catalog s ON s.id=hg.subject_id
        LEFT JOIN trainers t ON t.id=h.trainer_id
        WHERE hg.promotion_id=? AND COALESCE(NULLIF(h.evaluation_date,''),h.due_date) BETWEEN ? AND ?
        AND (? IS NULL OR hg.subject_id=?)
        ORDER BY day,h.title,h.id''', (pid, term.start, term.end, subject_id, subject_id)):
        if not row['published']:
            drafts += 1
            continue
        sid = row['subject_id']
        subject_names[sid] = row['subject'] or 'Matière non renseignée'
        trainer = person_name(row['nom'], row['prenom'])
        if trainer:
            teachers[sid].add(trainer)
        assignments[row['id']] = dict(row, trainer=trainer, subject=subject_names[sid])

    results = {(r['candidate_id'], r['homework_id']): dict(r) for r in conn.execute('''
        SELECT g.candidate_id,g.homework_id,g.score,g.status,g.comment FROM teaching_grades g
        JOIN teaching_homework h ON h.id=g.homework_id
        JOIN teaching_homework_groups hg ON hg.homework_id=h.id
        JOIN student_promotions sp ON sp.candidate_id=g.candidate_id AND sp.promotion_id=hg.promotion_id
        WHERE hg.promotion_id=? AND h.published=1
        AND COALESCE(NULLIF(h.evaluation_date,''),h.due_date) BETWEEN ? AND ?
        AND (? IS NULL OR hg.subject_id=?)''', (pid, term.start, term.end, subject_id, subject_id))}
    comments = {r['candidate_id']: r for r in conn.execute('''SELECT * FROM report_card_comments
        WHERE promotion_id=? AND year_start=? AND semester=?''', (pid, term.year_start, term.number))}
    subjects = [dict(id=sid, name=subject_names[sid], trainers=', '.join(sorted(teachers[sid])))
                for sid in sorted(subject_names, key=lambda s: subject_names[s].casefold())]
    students = []
    for person in roster:
        cid = person['id']
        feedback = comments.get(cid)
        notes = json.loads(feedback['subjects']) if feedback else {}
        grades, by_subject = [], defaultdict(list)
        for hid, hw in assignments.items():
            entry = results.get((cid, hid), {})
            status, score = entry.get('status', 'pending'), entry.get('score')
            counted = (status == 'graded' and score is not None and 0 <= score <= hw['scale']
                       and hw['scale'] > 0 and hw['coefficient'] > 0)
            label = (compact(score) + ' / ' + compact(hw['scale']) if counted else
                     {'absent': 'Absent', 'exempt': 'Dispensé'}.get(status, 'Non noté'))
            grade = dict(hw, status=status, score=score, label=label, counted=counted,
                         comment=entry.get('comment', ''), coef_label=compact(hw['coefficient']))
            grades.append(grade)
            by_subject[hw['subject_id']].append(grade)
        rows = []
        for subject in subjects:
            sid = subject['id']
            items = by_subject[sid]
            rows.append(dict(subject=subject, grades=items, average=weighted(items),
                             count=sum(g['counted'] for g in items), comment=notes.get(sid, '')))
        students.append(dict(id=cid, name=person_name(person['nom'], person['prenom']),
                             grades=grades, subjects=rows, average=weighted(grades),
                             count=sum(g['counted'] for g in grades),
                             eligible=any(g['counted'] or g['status'] in ('absent','exempt') for g in grades),
                             overall=feedback['overall'] if feedback and subject_id is None else '',
                             version=feedback['version'] if feedback else 0))
    for index, subject in enumerate(subjects):
        subject['average'] = mean(s['subjects'][index]['average'] for s in students)
    return dict(promotion=promotion, program=program_name(promotion['bts']), term=term, today=today,
                subjects=subjects, students=students, draft_count=drafts, assignment_count=len(assignments),
                average=mean(s['average'] for s in students), eligible=sum(s['eligible'] for s in students))


def _selected(items, key, value):
    for item in items:
        if item[key] == value:
            return item
    abort(404, 'Cette sélection ne correspond plus à la promotion.')


def _save_comments(conn, pid, term, student):
    if request.form.get('version') != str(student['version']):
        abort(409, 'Les appréciations ont changé. Rechargez le relevé avant de les modifier.')

    def field(name, limit):
        raw = request.form.get(name)
        if raw is None or len(raw) > limit or any(ord(c) < 32 and c not in '\r\n\t' for c in raw):
            abort(400, 'Vérifiez les appréciations et leur longueur.')
        return raw.strip()

    subject_ids = {row['subject']['id'] for row in student['subjects']}
    if subject_ids != {key[8:] for key in request.form if key.startswith('matiere_')}:
        abort(409, 'Les matières ont changé. Rechargez le relevé avant de modifier les appréciations.')
    subjects = {sid: field('matiere_' + sid, 500) for sid in subject_ids}
    conn.execute('''INSERT INTO report_card_comments
        (promotion_id,year_start,semester,candidate_id,overall,subjects,version) VALUES(?,?,?,?,?,?,1)
        ON CONFLICT(promotion_id,year_start,semester,candidate_id) DO UPDATE SET
        overall=excluded.overall,subjects=excluded.subjects,version=version+1''',
        (pid, term.year_start, term.number, student['id'], field('generale', 1200), json.dumps(subjects)))


def _save_cutoff(conn, pid, term):
    try:
        cutoff = date.fromisoformat(request.form.get('date_fin', '')).isoformat()
    except ValueError:
        abort(400, 'Choisissez une date valide.')
    if not term.year_start <= cutoff < term.year_end:
        abort(400, 'La date doit laisser au moins un jour à chaque semestre.')
    conn.execute('''INSERT INTO report_card_dates VALUES(?,?,?) ON CONFLICT(promotion_id,year_start)
                    DO UPDATE SET cutoff=excluded.cutoff''', (pid, term.year_start, cutoff))


def _download(report, student, document):
    from report_cards_pdf import render_pdf
    term = report['term']
    suffix = f"{term.year_start[:4]}-{term.year_end[:4]}_S{term.number}"
    data = BytesIO()
    if document == 'promotion.zip':
        if student or not report['eligible']:
            abort(400, 'Aucun lot de bulletins à générer pour cette sélection.')
        with ZipFile(data, 'w') as archive:
            for index, person in enumerate(report['students'], 1):
                if person['eligible']:
                    name = secure_filename(person['name'])[:80]
                    archive.writestr(f'{index:03d}_Bulletin_{name}_{suffix}.pdf', render_pdf(report, person))
        filename = f"Bulletins_{secure_filename(report['promotion']['nom'])[:70]}_{suffix}.zip"
        mimetype = 'application/zip'
    else:
        if not student:
            abort(400)
        detail = document == 'releve.pdf'
        name = secure_filename(student['name'])[:80]
        filename = f"{'Releve' if detail else 'Bulletin'}_{name}_{suffix}.pdf"
        data.write(render_pdf(report, student, detail=detail))
        mimetype = 'application/pdf'
    data.seek(0)
    return send_file(data, mimetype=mimetype, as_attachment=True, download_name=filename)


def register_reports(app, db_connect, guard):
    @app.after_request
    def private_school_reports(response):
        if request.path.startswith('/admin/bulletins'):
            response.headers['Cache-Control'] = 'private, no-store'
            response.headers['Referrer-Policy'] = 'no-referrer'
            response.headers['X-Content-Type-Options'] = 'nosniff'
            response.vary.add('Cookie')
        return response

    @app.route('/admin/bulletins', methods=['GET', 'POST'])
    @app.get('/admin/bulletins/<any("releve.pdf","bulletin.pdf","promotion.zip"):document>',
             endpoint='admin_grade_export')
    def admin_reports(document=None):
        write = request.method == 'POST'
        guard(write)
        today = teaching.now_paris().date().isoformat()
        pid = request.args.get('promotion')
        cid = request.args.get('etudiant')
        semester = request.args.get('semestre')
        if (document or write) and (not pid or not semester):
            abort(400)
        with closing(db_connect()) as conn:
            ensure_schema(conn)
            conn.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            promotions = [dict(p) for p in conn.execute('''SELECT p.* FROM promotions p WHERE p.active=1
                ORDER BY CASE WHEN ? BETWEEN date_debut AND date_fin THEN 0 ELSE 1 END,
                (SELECT COUNT(*) FROM student_promotions sp WHERE sp.promotion_id=p.id) DESC,
                p.rentree_annee DESC,p.nom''', (today,))]
            if cid and not pid:
                placement = conn.execute('SELECT promotion_id FROM student_promotions WHERE candidate_id=?',
                                         (cid,)).fetchone()
                if not placement:
                    abort(404)
                pid = placement[0]
            promotion = _selected(promotions, 'id', pid) if pid else next(iter(promotions), None)
            terms = semesters(conn, promotion) if promotion else []
            if semester:
                term = next((t for t in terms if str(t.number) == semester), None)
                if not term:
                    abort(400, 'Ce semestre ne fait pas partie de la promotion.')
            else:
                term = next((t for t in terms if today <= t.end), terms[-1] if terms else None)
            report = build_report(conn, promotion, term, today) if term else None
            student = _selected(report['students'], 'id', cid) if cid and report else None
            if write:
                if request.form.get('debut') != term.start or request.form.get('fin') != term.end:
                    abort(409, 'Les dates du semestre ont changé. Rechargez la page.')
                if request.form.get('action') == 'dates':
                    _save_cutoff(conn, pid, term)
                    message = 'Dates des deux semestres enregistrées pour la promotion.'
                elif request.form.get('action') == 'appreciations' and student:
                    _save_comments(conn, pid, term, student)
                    message = 'Appréciations enregistrées pour ' + student['name'] + '.'
                else:
                    abort(400)
                conn.commit()
                flash(message, 'success')
                return redirect(url_for('admin_reports', promotion=pid, semestre=term.number, etudiant=cid), code=303)
        # Release the SQLite snapshot before rendering or compressing any document.
        if document:
            return _download(report, student, document)
        return render_template('admin_reports.html', title='Notes et bulletins · Intégrale Academy',
                               promotions=promotions, promotion=promotion, terms=terms, term=term,
                               report=report, student=student, grade_number=number, today=today)
