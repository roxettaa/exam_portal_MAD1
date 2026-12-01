import os
import sqlite3
from datetime import date
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, session, flash, g
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = 'emp-secret-key'

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'exam_portal.db')

EXAM_TYPES = ['Viva', 'Practical', 'Project Demo', 'Assessment']

SCHEMA = '''
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password TEXT NOT NULL,
    role TEXT NOT NULL,
    phone TEXT,
    department TEXT,
    status TEXT NOT NULL DEFAULT 'Active'
);
CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT,
    status TEXT NOT NULL DEFAULT 'Active'
);
CREATE TABLE IF NOT EXISTS exams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id INTEGER NOT NULL REFERENCES courses(id),
    name TEXT NOT NULL,
    type TEXT NOT NULL,
    duration INTEGER NOT NULL,
    max_marks INTEGER NOT NULL,
    slot_start TEXT NOT NULL,
    slot_end TEXT NOT NULL,
    book_start TEXT NOT NULL,
    book_end TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Draft'
);
CREATE TABLE IF NOT EXISTS exam_examiners (
    exam_id INTEGER NOT NULL REFERENCES exams(id),
    examiner_id INTEGER NOT NULL REFERENCES users(id),
    PRIMARY KEY (exam_id, examiner_id)
);
CREATE TABLE IF NOT EXISTS rubrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_id INTEGER NOT NULL REFERENCES exams(id),
    name TEXT NOT NULL,
    max_marks REAL NOT NULL,
    weightage REAL NOT NULL,
    description TEXT
);
CREATE TABLE IF NOT EXISTS slots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_id INTEGER NOT NULL REFERENCES exams(id),
    examiner_id INTEGER NOT NULL REFERENCES users(id),
    date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    capacity INTEGER NOT NULL,
    available INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'Available'
);
CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES users(id),
    slot_id INTEGER NOT NULL REFERENCES slots(id),
    exam_id INTEGER NOT NULL REFERENCES exams(id),
    booking_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Booked'
);
CREATE TABLE IF NOT EXISTS marks (
    booking_id INTEGER NOT NULL REFERENCES bookings(id),
    rubric_id INTEGER NOT NULL REFERENCES rubrics(id),
    marks REAL NOT NULL,
    PRIMARY KEY (booking_id, rubric_id)
);
CREATE TABLE IF NOT EXISTS results (
    booking_id INTEGER PRIMARY KEY REFERENCES bookings(id),
    total REAL NOT NULL,
    remarks TEXT
);
'''

BOOKING_SQL = '''
SELECT b.id, b.status, b.booking_date, b.student_id, b.slot_id, b.exam_id,
       s.date, s.start_time, s.end_time,
       e.name AS exam_name, e.status AS exam_status, e.book_end, e.max_marks,
       u.name AS student_name, x.name AS examiner_name
FROM bookings b
JOIN slots s ON b.slot_id = s.id
JOIN exams e ON b.exam_id = e.id
JOIN users u ON b.student_id = u.id
JOIN users x ON s.examiner_id = x.id
'''

SLOT_SQL = '''
SELECT s.*, e.name AS exam_name, e.status AS exam_status, x.name AS examiner_name,
       (SELECT COUNT(*) FROM bookings b WHERE b.slot_id = s.id AND b.status != 'Cancelled') AS booked
FROM slots s
JOIN exams e ON s.exam_id = e.id
JOIN users x ON s.examiner_id = x.id
'''


def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(error=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def query(sql, args=(), one=False):
    rows = get_db().execute(sql, args).fetchall()
    if one:
        return rows[0] if rows else None
    return rows


def run(sql, args=()):
    db = get_db()
    cur = db.execute(sql, args)
    db.commit()
    return cur.lastrowid


def init_db():
    db = sqlite3.connect(DB)
    db.executescript(SCHEMA)
    admin = db.execute("SELECT id FROM users WHERE role = 'admin'").fetchone()
    if admin is None:
        db.execute(
            "INSERT INTO users (name, email, password, role, status) VALUES (?, ?, ?, 'admin', 'Active')",
            ('Admin', 'admin@example.com', generate_password_hash('admin123')))
    db.commit()
    db.close()


init_db()


@app.context_processor
def add_today():
    return {'today': date.today().isoformat()}


def login_required(role):
    def wrapper(f):
        @wraps(f)
        def inner(*args, **kwargs):
            if session.get('role') != role:
                flash('Please login first')
                return redirect(url_for('login'))
            if role == 'examiner':
                user = query('SELECT status FROM users WHERE id = ?', (session['user_id'],), one=True)
                if user is None or user['status'] != 'Approved':
                    session.clear()
                    flash('Your account is not active')
                    return redirect(url_for('login'))
            return f(*args, **kwargs)
        return inner
    return wrapper


def search_values(q):
    return '%' + q + '%', int(q) if q.isdigit() else -1


def booking_is_open(exam):
    return exam['status'] == 'Booking Open' and exam['book_end'] >= date.today().isoformat()


def slot_creation_is_open(exam):
    return exam['status'] == 'Slot Creation' and exam['slot_end'] >= date.today().isoformat()


@app.route('/')
def home():
    role = session.get('role')
    if role == 'admin':
        return redirect(url_for('admin_dashboard'))
    if role == 'examiner':
        return redirect(url_for('examiner_dashboard'))
    if role == 'student':
        return redirect(url_for('student_dashboard'))
    return redirect(url_for('login'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email'].strip().lower()
        password = request.form['password']
        user = query('SELECT * FROM users WHERE email = ?', (email,), one=True)
        if user is None or not check_password_hash(user['password'], password):
            flash('Wrong email or password')
            return redirect(url_for('login'))
        if user['role'] == 'examiner' and user['status'] == 'Pending':
            flash('Your registration is waiting for admin approval')
            return redirect(url_for('login'))
        if user['status'] == 'Inactive':
            flash('Your account has been deactivated')
            return redirect(url_for('login'))
        session['user_id'] = user['id']
        session['role'] = user['role']
        session['name'] = user['name']
        return redirect(url_for('home'))
    return render_template('login.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form['name'].strip()
        email = request.form['email'].strip().lower()
        password = request.form['password']
        phone = request.form['phone'].strip()
        department = request.form['department'].strip()
        role = request.form['role']
        if role not in ('student', 'examiner'):
            flash('Choose a valid role')
            return redirect(url_for('register'))
        if not name or not email or len(password) < 4:
            flash('Fill all fields. Password needs at least 4 characters')
            return redirect(url_for('register'))
        if query('SELECT id FROM users WHERE email = ?', (email,), one=True):
            flash('This email is already registered')
            return redirect(url_for('register'))
        status = 'Pending' if role == 'examiner' else 'Active'
        run('INSERT INTO users (name, email, password, role, phone, department, status) VALUES (?, ?, ?, ?, ?, ?, ?)',
            (name, email, generate_password_hash(password), role, phone, department, status))
        if role == 'examiner':
            flash('Registered. You can login after the admin approves you')
        else:
            flash('Registered. You can login now')
        return redirect(url_for('login'))
    return render_template('register.html')


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))


@app.route('/admin')
@login_required('admin')
def admin_dashboard():
    counts = {
        'Courses': query('SELECT COUNT(*) FROM courses', one=True)[0],
        'Examinations': query('SELECT COUNT(*) FROM exams', one=True)[0],
        'Examiners': query("SELECT COUNT(*) FROM users WHERE role = 'examiner'", one=True)[0],
        'Students': query("SELECT COUNT(*) FROM users WHERE role = 'student'", one=True)[0],
        'Slots': query('SELECT COUNT(*) FROM slots', one=True)[0],
        'Bookings': query('SELECT COUNT(*) FROM bookings', one=True)[0],
    }
    pending = query("SELECT COUNT(*) FROM users WHERE role = 'examiner' AND status = 'Pending'", one=True)[0]
    return render_template('admin/dashboard.html', counts=counts, pending=pending)


@app.route('/admin/courses')
@login_required('admin')
def admin_courses():
    courses = query('SELECT * FROM courses ORDER BY id')
    return render_template('admin/courses.html', courses=courses)


@app.route('/admin/courses/add', methods=['GET', 'POST'], defaults={'course_id': None})
@app.route('/admin/courses/<int:course_id>/edit', methods=['GET', 'POST'])
@login_required('admin')
def course_form(course_id):
    course = None
    if course_id:
        course = query('SELECT * FROM courses WHERE id = ?', (course_id,), one=True)
        if course is None:
            flash('Course not found')
            return redirect(url_for('admin_courses'))
    if request.method == 'POST':
        code = request.form['code'].strip()
        name = request.form['name'].strip()
        description = request.form['description'].strip()
        status = request.form['status']
        if not code or not name:
            flash('Course code and name are required')
            return redirect(request.path)
        if query('SELECT id FROM courses WHERE code = ? AND id != ?', (code, course_id or 0), one=True):
            flash('Course code already exists')
            return redirect(request.path)
        if course:
            run('UPDATE courses SET code = ?, name = ?, description = ?, status = ? WHERE id = ?',
                (code, name, description, status, course_id))
            flash('Course updated')
        else:
            run('INSERT INTO courses (code, name, description, status) VALUES (?, ?, ?, ?)',
                (code, name, description, status))
            flash('Course added')
        return redirect(url_for('admin_courses'))
    return render_template('admin/course_form.html', course=course)


@app.route('/admin/courses/<int:course_id>/delete', methods=['POST'])
@login_required('admin')
def course_delete(course_id):
    if query('SELECT id FROM exams WHERE course_id = ?', (course_id,), one=True):
        flash('This course has examinations, remove them first')
    else:
        run('DELETE FROM courses WHERE id = ?', (course_id,))
        flash('Course removed')
    return redirect(url_for('admin_courses'))


@app.route('/admin/exams')
@login_required('admin')
def admin_exams():
    q = request.args.get('q', '').strip()
    like, num = search_values(q)
    exams = query('''SELECT e.*, c.name AS course_name FROM exams e
                     JOIN courses c ON e.course_id = c.id
                     WHERE e.name LIKE ? OR e.id = ? ORDER BY e.id''', (like, num))
    return render_template('admin/exams.html', exams=exams, q=q)


def read_exam_form():
    f = request.form
    try:
        data = {
            'course_id': int(f['course_id']),
            'name': f['name'].strip(),
            'type': f['type'],
            'duration': int(f['duration']),
            'max_marks': int(f['max_marks']),
            'slot_start': f['slot_start'],
            'slot_end': f['slot_end'],
            'book_start': f['book_start'],
            'book_end': f['book_end'],
        }
    except (ValueError, KeyError):
        return None, 'Please fill the form correctly'
    if not data['name'] or data['type'] not in EXAM_TYPES:
        return None, 'Please fill the form correctly'
    if data['duration'] <= 0 or data['max_marks'] <= 0:
        return None, 'Duration and maximum marks must be more than 0'
    if not (data['slot_start'] and data['slot_end'] and data['book_start'] and data['book_end']):
        return None, 'All dates are required'
    if data['slot_end'] < data['slot_start'] or data['book_end'] < data['book_start']:
        return None, 'End date cannot be before start date'
    return data, None


@app.route('/admin/exams/add', methods=['GET', 'POST'], defaults={'exam_id': None})
@app.route('/admin/exams/<int:exam_id>/edit', methods=['GET', 'POST'])
@login_required('admin')
def exam_form(exam_id):
    exam = None
    if exam_id:
        exam = query('SELECT * FROM exams WHERE id = ?', (exam_id,), one=True)
        if exam is None:
            flash('Examination not found')
            return redirect(url_for('admin_exams'))
    courses = query('SELECT * FROM courses ORDER BY name')
    if request.method == 'POST':
        data, error = read_exam_form()
        if error:
            flash(error)
            return redirect(request.path)
        if exam:
            run('''UPDATE exams SET course_id = ?, name = ?, type = ?, duration = ?, max_marks = ?,
                   slot_start = ?, slot_end = ?, book_start = ?, book_end = ? WHERE id = ?''',
                (data['course_id'], data['name'], data['type'], data['duration'], data['max_marks'],
                 data['slot_start'], data['slot_end'], data['book_start'], data['book_end'], exam_id))
            flash('Examination updated')
            return redirect(url_for('exam_detail', exam_id=exam_id))
        run('''INSERT INTO exams (course_id, name, type, duration, max_marks, slot_start, slot_end, book_start, book_end)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
            (data['course_id'], data['name'], data['type'], data['duration'], data['max_marks'],
             data['slot_start'], data['slot_end'], data['book_start'], data['book_end']))
        flash('Examination added')
        return redirect(url_for('admin_exams'))
    return render_template('admin/exam_form.html', exam=exam, courses=courses, types=EXAM_TYPES)


@app.route('/admin/exams/<int:exam_id>/delete', methods=['POST'])
@login_required('admin')
def exam_delete(exam_id):
    if query('SELECT id FROM slots WHERE exam_id = ?', (exam_id,), one=True):
        flash('This examination already has slots, it cannot be removed')
        return redirect(url_for('admin_exams'))
    run('DELETE FROM rubrics WHERE exam_id = ?', (exam_id,))
    run('DELETE FROM exam_examiners WHERE exam_id = ?', (exam_id,))
    run('DELETE FROM exams WHERE id = ?', (exam_id,))
    flash('Examination removed')
    return redirect(url_for('admin_exams'))


@app.route('/admin/exams/<int:exam_id>')
@login_required('admin')
def exam_detail(exam_id):
    exam = query('''SELECT e.*, c.name AS course_name FROM exams e
                    JOIN courses c ON e.course_id = c.id WHERE e.id = ?''', (exam_id,), one=True)
    if exam is None:
        flash('Examination not found')
        return redirect(url_for('admin_exams'))
    rubrics = query('SELECT * FROM rubrics WHERE exam_id = ?', (exam_id,))
    assigned = query('''SELECT u.* FROM users u JOIN exam_examiners ee ON ee.examiner_id = u.id
                        WHERE ee.exam_id = ?''', (exam_id,))
    others = query('''SELECT * FROM users WHERE role = 'examiner' AND status = 'Approved'
                      AND id NOT IN (SELECT examiner_id FROM exam_examiners WHERE exam_id = ?)''', (exam_id,))
    slots = query(SLOT_SQL + ' WHERE s.exam_id = ? ORDER BY s.date, s.start_time', (exam_id,))
    total = sum(r['max_marks'] for r in rubrics)
    return render_template('admin/exam_detail.html', exam=exam, rubrics=rubrics, assigned=assigned,
                           others=others, slots=slots, total=total)


@app.route('/admin/exams/<int:exam_id>/status', methods=['POST'])
@login_required('admin')
def exam_status(exam_id):
    status = request.form['status']
    if status not in ('Draft', 'Slot Creation', 'Booking Open', 'Closed', 'Completed'):
        flash('Invalid status')
    else:
        run('UPDATE exams SET status = ? WHERE id = ?', (status, exam_id))
        flash('Status changed to ' + status)
    return redirect(url_for('exam_detail', exam_id=exam_id))


@app.route('/admin/exams/<int:exam_id>/examiners/add', methods=['POST'])
@login_required('admin')
def exam_examiner_add(exam_id):
    examiner_id = request.form.get('examiner_id')
    if examiner_id:
        run('INSERT OR IGNORE INTO exam_examiners (exam_id, examiner_id) VALUES (?, ?)', (exam_id, examiner_id))
        flash('Examiner assigned')
    return redirect(url_for('exam_detail', exam_id=exam_id))


@app.route('/admin/exams/<int:exam_id>/examiners/<int:examiner_id>/remove', methods=['POST'])
@login_required('admin')
def exam_examiner_remove(exam_id, examiner_id):
    if query('SELECT id FROM slots WHERE exam_id = ? AND examiner_id = ?', (exam_id, examiner_id), one=True):
        flash('This examiner already has slots in this examination')
    else:
        run('DELETE FROM exam_examiners WHERE exam_id = ? AND examiner_id = ?', (exam_id, examiner_id))
        flash('Examiner removed from this examination')
    return redirect(url_for('exam_detail', exam_id=exam_id))


def read_rubric_form(exam, rubric_id=0):
    name = request.form['name'].strip()
    description = request.form['description'].strip()
    try:
        max_marks = float(request.form['max_marks'])
        weightage = float(request.form['weightage'])
    except ValueError:
        return None, 'Marks and weightage must be numbers'
    if not name or max_marks <= 0 or weightage < 0:
        return None, 'Please fill the form correctly'
    used = query('SELECT COALESCE(SUM(max_marks), 0) FROM rubrics WHERE exam_id = ? AND id != ?',
                 (exam['id'], rubric_id), one=True)[0]
    if used + max_marks > exam['max_marks']:
        return None, 'Total rubric marks cannot be more than ' + str(exam['max_marks'])
    return (name, max_marks, weightage, description), None


@app.route('/admin/exams/<int:exam_id>/rubrics/add', methods=['GET', 'POST'], defaults={'rubric_id': None})
@app.route('/admin/rubrics/<int:rubric_id>/edit', methods=['GET', 'POST'], defaults={'exam_id': None})
@login_required('admin')
def rubric_form(exam_id, rubric_id):
    rubric = None
    if rubric_id:
        rubric = query('SELECT * FROM rubrics WHERE id = ?', (rubric_id,), one=True)
        if rubric is None:
            return redirect(url_for('admin_exams'))
        exam_id = rubric['exam_id']
    exam = query('SELECT * FROM exams WHERE id = ?', (exam_id,), one=True)
    if exam is None:
        return redirect(url_for('admin_exams'))
    if request.method == 'POST':
        data, error = read_rubric_form(exam, rubric_id or 0)
        if error:
            flash(error)
            return redirect(request.path)
        if rubric:
            run('UPDATE rubrics SET name = ?, max_marks = ?, weightage = ?, description = ? WHERE id = ?',
                (data[0], data[1], data[2], data[3], rubric_id))
            flash('Rubric updated')
        else:
            run('INSERT INTO rubrics (exam_id, name, max_marks, weightage, description) VALUES (?, ?, ?, ?, ?)',
                (exam_id, data[0], data[1], data[2], data[3]))
            flash('Rubric added')
        return redirect(url_for('exam_detail', exam_id=exam_id))
    return render_template('admin/rubric_form.html', exam=exam, rubric=rubric)


@app.route('/admin/rubrics/<int:rubric_id>/delete', methods=['POST'])
@login_required('admin')
def rubric_delete(rubric_id):
    rubric = query('SELECT * FROM rubrics WHERE id = ?', (rubric_id,), one=True)
    if rubric is None:
        return redirect(url_for('admin_exams'))
    if query('SELECT 1 FROM marks WHERE rubric_id = ?', (rubric_id,), one=True):
        flash('Marks are already given with this rubric, it cannot be removed')
    else:
        run('DELETE FROM rubrics WHERE id = ?', (rubric_id,))
        flash('Rubric removed')
    return redirect(url_for('exam_detail', exam_id=rubric['exam_id']))


@app.route('/admin/examiners')
@login_required('admin')
def admin_examiners():
    q = request.args.get('q', '').strip()
    like, num = search_values(q)
    examiners = query('''SELECT * FROM users WHERE role = 'examiner' AND (name LIKE ? OR id = ?)
                         ORDER BY id''', (like, num))
    return render_template('admin/examiners.html', examiners=examiners, q=q)


@app.route('/admin/examiners/<int:user_id>/status', methods=['POST'])
@login_required('admin')
def examiner_status(user_id):
    status = request.form['status']
    if status in ('Approved', 'Inactive'):
        run("UPDATE users SET status = ? WHERE id = ? AND role = 'examiner'", (status, user_id))
        flash('Examiner status changed to ' + status)
    return redirect(url_for('admin_examiners'))


@app.route('/admin/students')
@login_required('admin')
def admin_students():
    q = request.args.get('q', '').strip()
    like, num = search_values(q)
    students = query('''SELECT * FROM users WHERE role = 'student' AND (name LIKE ? OR id = ?)
                        ORDER BY id''', (like, num))
    return render_template('admin/students.html', students=students, q=q)


@app.route('/admin/slots')
@login_required('admin')
def admin_slots():
    slots = query(SLOT_SQL + ' ORDER BY s.date, s.start_time')
    return render_template('admin/slots.html', slots=slots)


@app.route('/admin/slots/<int:slot_id>/examiner', methods=['GET', 'POST'])
@login_required('admin')
def slot_examiner(slot_id):
    slot = query(SLOT_SQL + ' WHERE s.id = ?', (slot_id,), one=True)
    if slot is None:
        return redirect(url_for('admin_slots'))
    examiners = query("SELECT * FROM users WHERE role = 'examiner' AND status = 'Approved' ORDER BY name")
    if request.method == 'POST':
        examiner_id = request.form['examiner_id']
        run('UPDATE slots SET examiner_id = ? WHERE id = ?', (examiner_id, slot_id))
        run('INSERT OR IGNORE INTO exam_examiners (exam_id, examiner_id) VALUES (?, ?)',
            (slot['exam_id'], examiner_id))
        flash('Examiner changed for this slot')
        return redirect(url_for('admin_slots'))
    return render_template('admin/slot_examiner.html', slot=slot, examiners=examiners)


@app.route('/admin/bookings')
@login_required('admin')
def admin_bookings():
    q = request.args.get('q', '').strip()
    like, num = search_values(q)
    bookings = query(BOOKING_SQL + ''' WHERE u.name LIKE ? OR e.name LIKE ? OR b.id = ? OR b.student_id = ?
                                       ORDER BY b.id DESC''', (like, like, num, num))
    return render_template('admin/bookings.html', bookings=bookings, q=q)


@app.route('/admin/bookings/<int:booking_id>/reschedule', methods=['GET', 'POST'])
@login_required('admin')
def booking_reschedule(booking_id):
    booking = query(BOOKING_SQL + ' WHERE b.id = ?', (booking_id,), one=True)
    if booking is None or booking['status'] != 'Booked':
        flash('Only booked bookings can be rescheduled')
        return redirect(url_for('admin_bookings'))
    slots = query(SLOT_SQL + " WHERE s.exam_id = ? AND s.status = 'Available' AND s.available > 0 AND s.id != ?",
                  (booking['exam_id'], booking['slot_id']))
    if request.method == 'POST':
        new_slot = query("SELECT * FROM slots WHERE id = ? AND exam_id = ? AND status = 'Available' AND available > 0",
                         (request.form['slot_id'], booking['exam_id']), one=True)
        if new_slot is None:
            flash('That slot cannot be used')
            return redirect(url_for('booking_reschedule', booking_id=booking_id))
        run("UPDATE slots SET available = available + 1, status = 'Available' WHERE id = ?", (booking['slot_id'],))
        run('UPDATE slots SET available = available - 1 WHERE id = ?', (new_slot['id'],))
        run("UPDATE slots SET status = 'Full' WHERE id = ? AND available = 0", (new_slot['id'],))
        run('UPDATE bookings SET slot_id = ? WHERE id = ?', (new_slot['id'], booking_id))
        flash('Booking moved to the new slot')
        return redirect(url_for('admin_bookings'))
    return render_template('admin/reschedule.html', booking=booking, slots=slots)


@app.route('/examiner')
@login_required('examiner')
def examiner_dashboard():
    me = session['user_id']
    exams = query('''SELECT e.*, c.name AS course_name FROM exams e
                     JOIN courses c ON e.course_id = c.id
                     JOIN exam_examiners ee ON ee.exam_id = e.id
                     WHERE ee.examiner_id = ? ORDER BY e.id''', (me,))
    slot_count = query('SELECT COUNT(*) FROM slots WHERE examiner_id = ?', (me,), one=True)[0]
    booked = query('''SELECT COUNT(*) FROM bookings b JOIN slots s ON b.slot_id = s.id
                      WHERE s.examiner_id = ? AND b.status != 'Cancelled' ''', (me,), one=True)[0]
    pending = query('''SELECT COUNT(*) FROM bookings b JOIN slots s ON b.slot_id = s.id
                       WHERE s.examiner_id = ? AND b.status = 'Booked' ''', (me,), one=True)[0]
    return render_template('examiner/dashboard.html', exams=exams, slot_count=slot_count,
                           booked=booked, pending=pending)


@app.route('/examiner/slots')
@login_required('examiner')
def examiner_slots():
    slots = query(SLOT_SQL + ' WHERE s.examiner_id = ? ORDER BY s.date, s.start_time', (session['user_id'],))
    return render_template('examiner/slots.html', slots=slots)


def read_slot_form():
    try:
        capacity = int(request.form['capacity'])
    except ValueError:
        return None, 'Capacity must be a number'
    slot_date = request.form['date']
    start_time = request.form['start_time']
    end_time = request.form['end_time']
    if not slot_date or not start_time or not end_time:
        return None, 'Date and times are required'
    if end_time <= start_time:
        return None, 'End time must be after start time'
    if capacity < 1:
        return None, 'Capacity must be at least 1'
    return (slot_date, start_time, end_time, capacity), None


@app.route('/examiner/slots/add', methods=['GET', 'POST'], defaults={'slot_id': None})
@app.route('/examiner/slots/<int:slot_id>/edit', methods=['GET', 'POST'])
@login_required('examiner')
def slot_form(slot_id):
    me = session['user_id']
    slot = None
    if slot_id:
        slot = query(SLOT_SQL + ' WHERE s.id = ? AND s.examiner_id = ?', (slot_id, me), one=True)
        if slot is None:
            flash('Slot not found')
            return redirect(url_for('examiner_slots'))
        if slot['exam_status'] not in ('Draft', 'Slot Creation'):
            flash('Booking has started, this slot cannot be changed')
            return redirect(url_for('examiner_slots'))
    exams = query('''SELECT e.* FROM exams e JOIN exam_examiners ee ON ee.exam_id = e.id
                     WHERE ee.examiner_id = ? AND e.status = 'Slot Creation' ''', (me,))
    if request.method == 'POST':
        data, error = read_slot_form()
        if error:
            flash(error)
            return redirect(request.path)
        if slot:
            if data[3] < slot['booked']:
                flash('Capacity cannot be less than students already booked')
                return redirect(request.path)
            available = data[3] - slot['booked']
            status = 'Full' if available == 0 else 'Available'
            run('''UPDATE slots SET date = ?, start_time = ?, end_time = ?, capacity = ?, available = ?, status = ?
                   WHERE id = ?''', (data[0], data[1], data[2], data[3], available, status, slot_id))
            flash('Slot updated')
        else:
            exam = query('''SELECT e.* FROM exams e JOIN exam_examiners ee ON ee.exam_id = e.id
                            WHERE e.id = ? AND ee.examiner_id = ?''', (request.form['exam_id'], me), one=True)
            if exam is None:
                flash('This examination is not assigned to you')
                return redirect(request.path)
            if not slot_creation_is_open(exam):
                flash('Slot creation is not open for this examination')
                return redirect(request.path)
            run('''INSERT INTO slots (exam_id, examiner_id, date, start_time, end_time, capacity, available)
                   VALUES (?, ?, ?, ?, ?, ?, ?)''', (exam['id'], me, data[0], data[1], data[2], data[3], data[3]))
            flash('Slot created')
        return redirect(url_for('examiner_slots'))
    return render_template('examiner/slot_form.html', slot=slot, exams=exams)


@app.route('/examiner/slots/<int:slot_id>/delete', methods=['POST'])
@login_required('examiner')
def slot_delete(slot_id):
    slot = query(SLOT_SQL + ' WHERE s.id = ? AND s.examiner_id = ?', (slot_id, session['user_id']), one=True)
    if slot is None:
        flash('Slot not found')
    elif slot['exam_status'] not in ('Draft', 'Slot Creation'):
        flash('Booking has started, this slot cannot be removed')
    elif slot['booked'] > 0:
        flash('Students are booked in this slot, it cannot be removed')
    else:
        run('DELETE FROM bookings WHERE slot_id = ?', (slot_id,))
        run('DELETE FROM slots WHERE id = ?', (slot_id,))
        flash('Slot removed')
    return redirect(url_for('examiner_slots'))


@app.route('/examiner/slots/<int:slot_id>/students')
@login_required('examiner')
def slot_students(slot_id):
    slot = query(SLOT_SQL + ' WHERE s.id = ? AND s.examiner_id = ?', (slot_id, session['user_id']), one=True)
    if slot is None:
        flash('Slot not found')
        return redirect(url_for('examiner_slots'))
    bookings = query(BOOKING_SQL + " WHERE b.slot_id = ? AND b.status != 'Cancelled'", (slot_id,))
    return render_template('examiner/students.html', slot=slot, bookings=bookings)


@app.route('/examiner/evaluate/<int:booking_id>', methods=['GET', 'POST'])
@login_required('examiner')
def evaluate(booking_id):
    booking = query(BOOKING_SQL + ' WHERE b.id = ? AND s.examiner_id = ?', (booking_id, session['user_id']), one=True)
    if booking is None or booking['status'] == 'Cancelled':
        flash('Booking not found')
        return redirect(url_for('examiner_slots'))
    rubrics = query('SELECT * FROM rubrics WHERE exam_id = ?', (booking['exam_id'],))
    if not rubrics:
        flash('The admin has not added rubrics for this examination yet')
        return redirect(url_for('slot_students', slot_id=booking['slot_id']))
    if request.method == 'POST':
        values = {}
        for r in rubrics:
            try:
                m = float(request.form['m' + str(r['id'])])
            except ValueError:
                flash('Marks must be numbers')
                return redirect(url_for('evaluate', booking_id=booking_id))
            if m < 0 or m > r['max_marks']:
                flash('Marks for ' + r['name'] + ' must be between 0 and ' + str(r['max_marks']))
                return redirect(url_for('evaluate', booking_id=booking_id))
            values[r['id']] = m
        run('DELETE FROM marks WHERE booking_id = ?', (booking_id,))
        for rubric_id in values:
            run('INSERT INTO marks (booking_id, rubric_id, marks) VALUES (?, ?, ?)',
                (booking_id, rubric_id, values[rubric_id]))
        run('INSERT OR REPLACE INTO results (booking_id, total, remarks) VALUES (?, ?, ?)',
            (booking_id, sum(values.values()), request.form['remarks'].strip()))
        run("UPDATE bookings SET status = 'Completed' WHERE id = ?", (booking_id,))
        if not query("SELECT id FROM bookings WHERE slot_id = ? AND status = 'Booked'", (booking['slot_id'],), one=True):
            run("UPDATE slots SET status = 'Completed' WHERE id = ?", (booking['slot_id'],))
        flash('Marks saved')
        return redirect(url_for('slot_students', slot_id=booking['slot_id']))
    given = {}
    for m in query('SELECT * FROM marks WHERE booking_id = ?', (booking_id,)):
        given[m['rubric_id']] = m['marks']
    result = query('SELECT * FROM results WHERE booking_id = ?', (booking_id,), one=True)
    return render_template('examiner/evaluate.html', booking=booking, rubrics=rubrics, given=given, result=result)


@app.route('/student')
@login_required('student')
def student_dashboard():
    me = session['user_id']
    exams = query('''SELECT e.*, c.name AS course_name FROM exams e JOIN courses c ON e.course_id = c.id
                     WHERE e.status = 'Booking Open' ORDER BY e.id''')
    slots = query(SLOT_SQL + " WHERE e.status = 'Booking Open' AND s.status = 'Available' ORDER BY s.date")
    booked = query(BOOKING_SQL + " WHERE b.student_id = ? AND b.status = 'Booked' ORDER BY s.date", (me,))
    upcoming = [b for b in booked if b['date'] >= date.today().isoformat()]
    results = query(BOOKING_SQL + ''', results r WHERE r.booking_id = b.id AND b.student_id = ?
                    AND e.status = 'Completed' ''', (me,))
    return render_template('student/dashboard.html', exams=exams, slots=slots, upcoming=upcoming, results=results)


@app.route('/student/exams')
@login_required('student')
def student_exams():
    q = request.args.get('q', '').strip()
    exam_type = request.args.get('type', '')
    course_id = request.args.get('course', '')
    sql = '''SELECT e.*, c.name AS course_name FROM exams e JOIN courses c ON e.course_id = c.id
             WHERE e.status != 'Draft' AND e.name LIKE ?'''
    args = ['%' + q + '%']
    if exam_type:
        sql += ' AND e.type = ?'
        args.append(exam_type)
    if course_id:
        sql += ' AND e.course_id = ?'
        args.append(course_id)
    exams = query(sql + ' ORDER BY e.id', args)
    courses = query('SELECT * FROM courses ORDER BY name')
    return render_template('student/exams.html', exams=exams, courses=courses, types=EXAM_TYPES,
                           q=q, exam_type=exam_type, course_id=course_id)


@app.route('/student/exams/<int:exam_id>')
@login_required('student')
def student_exam_detail(exam_id):
    exam = query('''SELECT e.*, c.name AS course_name FROM exams e JOIN courses c ON e.course_id = c.id
                    WHERE e.id = ? AND e.status != 'Draft' ''', (exam_id,), one=True)
    if exam is None:
        flash('Examination not found')
        return redirect(url_for('student_exams'))
    rubrics = query('SELECT * FROM rubrics WHERE exam_id = ?', (exam_id,))
    slots = query(SLOT_SQL + ' WHERE s.exam_id = ? ORDER BY s.date, s.start_time', (exam_id,))
    mine = query("SELECT * FROM bookings WHERE exam_id = ? AND student_id = ? AND status != 'Cancelled'",
                 (exam_id, session['user_id']), one=True)
    return render_template('student/exam_detail.html', exam=exam, rubrics=rubrics, slots=slots, mine=mine,
                           open=booking_is_open(exam))


@app.route('/student/book/<int:slot_id>', methods=['POST'])
@login_required('student')
def book_slot(slot_id):
    me = session['user_id']
    slot = query('SELECT * FROM slots WHERE id = ?', (slot_id,), one=True)
    if slot is None:
        flash('Slot not found')
        return redirect(url_for('student_exams'))
    exam = query('SELECT * FROM exams WHERE id = ?', (slot['exam_id'],), one=True)
    back = redirect(url_for('student_exam_detail', exam_id=exam['id']))
    if not booking_is_open(exam):
        flash('Booking is not open for this examination')
        return back
    if query("SELECT id FROM bookings WHERE exam_id = ? AND student_id = ? AND status != 'Cancelled'",
             (exam['id'], me), one=True):
        flash('You already have a booking for this examination')
        return back
    if slot['status'] != 'Available' or slot['available'] < 1:
        flash('This slot is full')
        return back
    run('INSERT INTO bookings (student_id, slot_id, exam_id, booking_date) VALUES (?, ?, ?, ?)',
        (me, slot_id, exam['id'], date.today().isoformat()))
    run('UPDATE slots SET available = available - 1 WHERE id = ?', (slot_id,))
    run("UPDATE slots SET status = 'Full' WHERE id = ? AND available = 0", (slot_id,))
    flash('Slot booked')
    return redirect(url_for('student_bookings'))


@app.route('/student/bookings')
@login_required('student')
def student_bookings():
    bookings = query(BOOKING_SQL + ' WHERE b.student_id = ? ORDER BY b.id DESC', (session['user_id'],))
    return render_template('student/bookings.html', bookings=bookings)


@app.route('/student/bookings/<int:booking_id>/cancel', methods=['POST'])
@login_required('student')
def cancel_booking(booking_id):
    booking = query(BOOKING_SQL + ' WHERE b.id = ? AND b.student_id = ?', (booking_id, session['user_id']), one=True)
    if booking is None or booking['status'] != 'Booked':
        flash('Booking cannot be cancelled')
    elif not (booking['exam_status'] == 'Booking Open' and booking['book_end'] >= date.today().isoformat()):
        flash('The booking deadline has passed')
    else:
        run("UPDATE bookings SET status = 'Cancelled' WHERE id = ?", (booking_id,))
        run("UPDATE slots SET available = available + 1, status = 'Available' WHERE id = ?", (booking['slot_id'],))
        flash('Booking cancelled')
    return redirect(url_for('student_bookings'))


@app.route('/student/results')
@login_required('student')
def student_results():
    results = query('''SELECT b.id, e.name AS exam_name, e.max_marks, s.date, r.total, r.remarks
                       FROM bookings b JOIN results r ON r.booking_id = b.id
                       JOIN exams e ON b.exam_id = e.id JOIN slots s ON b.slot_id = s.id
                       WHERE b.student_id = ? AND e.status = 'Completed' ORDER BY b.id DESC''',
                    (session['user_id'],))
    return render_template('student/results.html', results=results)


@app.route('/student/profile', methods=['GET', 'POST'])
@login_required('student')
def student_profile():
    me = session['user_id']
    if request.method == 'POST':
        name = request.form['name'].strip()
        phone = request.form['phone'].strip()
        department = request.form['department'].strip()
        if not name:
            flash('Name is required')
            return redirect(url_for('student_profile'))
        run('UPDATE users SET name = ?, phone = ?, department = ? WHERE id = ?', (name, phone, department, me))
        session['name'] = name
        flash('Profile updated')
        return redirect(url_for('student_profile'))
    user = query('SELECT * FROM users WHERE id = ?', (me,), one=True)
    return render_template('student/profile.html', user=user)


if __name__ == '__main__':
    app.run(debug=True)
