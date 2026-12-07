import csv
import io
import os
import hmac
import secrets
from datetime import date, datetime
from functools import wraps
from pathlib import Path
from types import SimpleNamespace

from dotenv import load_dotenv
from flask import (
    Flask, abort, flash, make_response, redirect, render_template,
    render_template_string, request, send_from_directory, url_for,
)
from flask_login import (
    LoginManager, UserMixin, current_user, login_required,
    login_user, logout_user,
)
from flask_mysqldb import MySQL
from flask_wtf.csrf import CSRFProtect
import bcrypt
from werkzeug.utils import secure_filename

load_dotenv()
BASE_DIR = Path(__file__).resolve().parent


SIFAT_SURAT = ['biasa', 'penting', 'segera', 'rahasia']
STATUS_SURAT = ['diterima', 'didisposisikan', 'selesai']
STATUS_DISPOSISI = ['belum_diproses', 'diproses', 'selesai']
STATUS_SURAT_KELUAR = ['draft', 'terkirim', 'selesai']
ALLOWED_EXTENSIONS = {'pdf', 'png', 'jpg', 'jpeg'}


class User(UserMixin):
    """Objek pengguna untuk integrasi Flask-Login; bukan model ORM."""
    def __init__(self, row):
        self.id_user = row['id_user']
        self.nama = row['nama']
        self.username = row['username']
        self.password_hash = row['password_hash']
        self.role = row['role']
        self.created_at = row.get('created_at')

    def get_id(self):
        return str(self.id_user)

    def check_password(self, password):
        try:
            return bcrypt.checkpw(
                password.encode('utf-8'),
                self.password_hash.encode('utf-8'),
            )
        except (ValueError, TypeError, UnicodeError):
            return False


def record(row):
    """Ubah DictCursor row menjadi object yang nyaman dipakai template Jinja."""
    return SimpleNamespace(**row) if row else None


def hash_password(password):
    """Buat hash password bcrypt seperti pada file Python pertama."""
    password_bytes = password.encode('utf-8')
    if len(password_bytes) > 72:
        raise ValueError('Password maksimal 72 byte karena batas bcrypt.')
    return bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode('utf-8')


# ============================================================
#  KONFIGURASI
# ============================================================
app = Flask(__name__)
app.secret_key = os.getenv('SECRET_KEY') or secrets.token_hex(32)

upload_path = Path(os.getenv('UPLOAD_FOLDER', 'uploads'))
if not upload_path.is_absolute():
    upload_path = BASE_DIR / upload_path

app.config['MYSQL_HOST'] = os.getenv('MYSQL_HOST', '127.0.0.1')
app.config['MYSQL_PORT'] = int(os.getenv('MYSQL_PORT', '3306'))
app.config['MYSQL_USER'] = os.getenv('MYSQL_USER', 'root')
app.config['MYSQL_PASSWORD'] = os.getenv('MYSQL_PASSWORD', '')
app.config['MYSQL_DB'] = os.getenv('MYSQL_DB', 'db_surat')
app.config['MYSQL_CURSORCLASS'] = 'DictCursor'
app.config['MYSQL_CHARSET'] = 'utf8mb4'
app.config['MYSQL_AUTOCOMMIT'] = False
app.config['UPLOAD_FOLDER'] = str(upload_path)
app.config['MAX_CONTENT_LENGTH'] = int(os.getenv('MAX_CONTENT_LENGTH', 10 * 1024 * 1024))
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['SESSION_COOKIE_SECURE'] = os.getenv('SESSION_COOKIE_SECURE', '0') == '1'
app.config['REMEMBER_COOKIE_HTTPONLY'] = True

Path(app.config['UPLOAD_FOLDER']).mkdir(parents=True, exist_ok=True)

mysql = MySQL(app)
login_manager = LoginManager(app)
csrf = CSRFProtect(app)

login_manager.login_view = 'login'
login_manager.login_message = 'Silakan login terlebih dahulu.'
login_manager.login_message_category = 'warning'


# ---------- Helper akses database: semua query menggunakan SQL langsung ----------


def fetch_one(sql, params=()):
    cur = mysql.connection.cursor()
    try:
        cur.execute(sql, params)
        return cur.fetchone()
    finally:
        cur.close()


def fetch_all(sql, params=()):
    cur = mysql.connection.cursor()
    try:
        cur.execute(sql, params)
        return cur.fetchall()
    finally:
        cur.close()


def execute(sql, params=()):
    cur = mysql.connection.cursor()
    try:
        cur.execute(sql, params)
        last_id = cur.lastrowid
        mysql.connection.commit()
        return last_id
    except Exception:
        mysql.connection.rollback()
        raise
    finally:
        cur.close()


def execute_transaction(statements):
    """Jalankan beberapa perintah SQL sebagai satu transaksi atomik."""
    cur = mysql.connection.cursor()
    try:
        for sql, params in statements:
            cur.execute(sql, params)
        mysql.connection.commit()
    except Exception:
        mysql.connection.rollback()
        raise
    finally:
        cur.close()


def get_user(user_id):
    row = fetch_one(
        'SELECT id_user, nama, username, password_hash, role, created_at '
        'FROM users WHERE id_user = %s', (user_id,)
    )
    return User(row) if row else None


def get_pengirim_list():
    return [record(row) for row in fetch_all(
        'SELECT id_pengirim, nama_pengirim, alamat, email, no_telepon '
        'FROM pengirim ORDER BY nama_pengirim'
    )]


def get_penerima_list():
    return [record(row) for row in fetch_all(
        'SELECT id_penerima, nama_penerima, alamat, email, no_telepon '
        'FROM penerima ORDER BY nama_penerima'
    )]


def get_klasifikasi_list():
    return [record(row) for row in fetch_all(
        'SELECT id_klasifikasi, kode_klasifikasi, nama_klasifikasi, keterangan '
        'FROM klasifikasi_surat ORDER BY kode_klasifikasi'
    )]


def get_user_record(user_id):
    row = fetch_one(
        'SELECT id_user, nama, username, role, created_at FROM users WHERE id_user = %s',
        (user_id,),
    )
    return record(row)


def get_surat_detail(id_surat):
    row = fetch_one(
        '''SELECT sm.*,
                  p.id_pengirim AS rel_pengirim_id,
                  p.nama_pengirim AS rel_pengirim_nama,
                  p.alamat AS rel_pengirim_alamat,
                  p.email AS rel_pengirim_email,
                  p.no_telepon AS rel_pengirim_telepon,
                  ks.id_klasifikasi AS rel_klasifikasi_id,
                  ks.kode_klasifikasi AS rel_klasifikasi_kode,
                  ks.nama_klasifikasi AS rel_klasifikasi_nama,
                  ks.keterangan AS rel_klasifikasi_keterangan,
                  u.id_user AS rel_pencatat_id,
                  u.nama AS rel_pencatat_nama
           FROM surat_masuk sm
           INNER JOIN pengirim p ON p.id_pengirim = sm.id_pengirim
           LEFT JOIN klasifikasi_surat ks ON ks.id_klasifikasi = sm.id_klasifikasi
           LEFT JOIN users u ON u.id_user = sm.id_pencatat
           WHERE sm.id_surat = %s''', (id_surat,)
    )
    if not row:
        return None

    # Ambil kolom utama surat tanpa kolom alias relasi.
    surat_data = {k: v for k, v in row.items() if not k.startswith('rel_')}
    surat = record(surat_data)
    surat.pengirim = record({
        'id_pengirim': row['rel_pengirim_id'],
        'nama_pengirim': row['rel_pengirim_nama'],
        'alamat': row['rel_pengirim_alamat'],
        'email': row['rel_pengirim_email'],
        'no_telepon': row['rel_pengirim_telepon'],
    })
    surat.klasifikasi = None
    if row['rel_klasifikasi_id'] is not None:
        surat.klasifikasi = record({
            'id_klasifikasi': row['rel_klasifikasi_id'],
            'kode_klasifikasi': row['rel_klasifikasi_kode'],
            'nama_klasifikasi': row['rel_klasifikasi_nama'],
            'keterangan': row['rel_klasifikasi_keterangan'],
        })
    surat.pencatat = None
    if row['rel_pencatat_id'] is not None:
        surat.pencatat = record({
            'id_user': row['rel_pencatat_id'],
            'nama': row['rel_pencatat_nama'],
        })

    disposisi_rows = fetch_all(
        '''SELECT d.*,
                  pemberi.nama AS pemberi_nama,
                  penerima.nama AS penerima_nama
           FROM disposisi d
           INNER JOIN users pemberi ON pemberi.id_user = d.dari_user
           INNER JOIN users penerima ON penerima.id_user = d.kepada_user
           WHERE d.id_surat = %s
           ORDER BY d.tanggal_disposisi DESC, d.id_disposisi DESC''',
        (id_surat,),
    )
    surat.disposisi = []
    for drow in disposisi_rows:
        item = record({k: v for k, v in drow.items() if k not in ('pemberi_nama', 'penerima_nama')})
        item.pemberi = record({'id_user': item.dari_user, 'nama': drow['pemberi_nama']})
        item.penerima = record({'id_user': item.kepada_user, 'nama': drow['penerima_nama']})
        surat.disposisi.append(item)
    return surat


def get_surat_list_rows(where_sql='', params=(), limit=None, offset=0):
    sql = '''SELECT sm.*, p.nama_pengirim,
                    ks.kode_klasifikasi, ks.nama_klasifikasi
             FROM surat_masuk sm
             INNER JOIN pengirim p ON p.id_pengirim = sm.id_pengirim
             LEFT JOIN klasifikasi_surat ks ON ks.id_klasifikasi = sm.id_klasifikasi'''
    if where_sql:
        sql += ' WHERE ' + where_sql
    sql += ' ORDER BY sm.tanggal_terima DESC, sm.id_surat DESC'
    values = list(params)
    if limit is not None:
        sql += ' LIMIT %s OFFSET %s'
        values.extend([limit, offset])
    rows = fetch_all(sql, tuple(values))
    result = []
    for row in rows:
        item = record({k: v for k, v in row.items() if k not in ('nama_pengirim', 'kode_klasifikasi', 'nama_klasifikasi')})
        item.pengirim = record({'nama_pengirim': row['nama_pengirim']})
        item.klasifikasi = None
        if row['kode_klasifikasi'] is not None:
            item.klasifikasi = record({
                'kode_klasifikasi': row['kode_klasifikasi'],
                'nama_klasifikasi': row['nama_klasifikasi'],
            })
        result.append(item)
    return result


def get_surat_filter(args):
    conditions = []
    params = []
    keyword = (args.get('q') or '').strip()
    status = (args.get('status') or '').strip()
    sifat = (args.get('sifat') or '').strip()
    start = (args.get('dari') or '').strip()
    end = (args.get('sampai') or '').strip()
    if keyword:
        like = f'%{keyword}%'
        conditions.append(
            '(sm.nomor_agenda LIKE %s OR sm.nomor_surat LIKE %s '
            'OR sm.perihal LIKE %s OR p.nama_pengirim LIKE %s)'
        )
        params.extend([like, like, like, like])
    if status in STATUS_SURAT:
        conditions.append('sm.status_surat = %s')
        params.append(status)
    if sifat in SIFAT_SURAT:
        conditions.append('sm.sifat_surat = %s')
        params.append(sifat)
    if start:
        try:
            conditions.append('sm.tanggal_terima >= %s')
            params.append(date.fromisoformat(start))
        except ValueError:
            pass
    if end:
        try:
            conditions.append('sm.tanggal_terima <= %s')
            params.append(date.fromisoformat(end))
        except ValueError:
            pass
    return ' AND '.join(conditions), tuple(params)


# ---------- Helper khusus surat keluar ----------


def get_surat_keluar_detail(id_surat_keluar):
    row = fetch_one(
        '''SELECT sk.*,
                  p.id_penerima AS rel_penerima_id,
                  p.nama_penerima AS rel_penerima_nama,
                  p.alamat AS rel_penerima_alamat,
                  p.email AS rel_penerima_email,
                  p.no_telepon AS rel_penerima_telepon,
                  ks.id_klasifikasi AS rel_klasifikasi_id,
                  ks.kode_klasifikasi AS rel_klasifikasi_kode,
                  ks.nama_klasifikasi AS rel_klasifikasi_nama,
                  ks.keterangan AS rel_klasifikasi_keterangan,
                  u.id_user AS rel_pencatat_id,
                  u.nama AS rel_pencatat_nama
           FROM surat_keluar sk
           INNER JOIN penerima p ON p.id_penerima = sk.id_penerima
           LEFT JOIN klasifikasi_surat ks ON ks.id_klasifikasi = sk.id_klasifikasi
           LEFT JOIN users u ON u.id_user = sk.id_pencatat
           WHERE sk.id_surat_keluar = %s''', (id_surat_keluar,)
    )
    if not row:
        return None

    surat = record({k: v for k, v in row.items() if not k.startswith('rel_')})
    surat.penerima = record({
        'id_penerima': row['rel_penerima_id'],
        'nama_penerima': row['rel_penerima_nama'],
        'alamat': row['rel_penerima_alamat'],
        'email': row['rel_penerima_email'],
        'no_telepon': row['rel_penerima_telepon'],
    })
    surat.klasifikasi = None
    if row['rel_klasifikasi_id'] is not None:
        surat.klasifikasi = record({
            'id_klasifikasi': row['rel_klasifikasi_id'],
            'kode_klasifikasi': row['rel_klasifikasi_kode'],
            'nama_klasifikasi': row['rel_klasifikasi_nama'],
            'keterangan': row['rel_klasifikasi_keterangan'],
        })
    surat.pencatat = None
    if row['rel_pencatat_id'] is not None:
        surat.pencatat = record({
            'id_user': row['rel_pencatat_id'],
            'nama': row['rel_pencatat_nama'],
        })
    return surat


def get_surat_keluar_list_rows(where_sql='', params=(), limit=None, offset=0):
    sql = '''SELECT sk.*, p.nama_penerima,
                    ks.kode_klasifikasi, ks.nama_klasifikasi
             FROM surat_keluar sk
             INNER JOIN penerima p ON p.id_penerima = sk.id_penerima
             LEFT JOIN klasifikasi_surat ks ON ks.id_klasifikasi = sk.id_klasifikasi'''
    if where_sql:
        sql += ' WHERE ' + where_sql
    sql += ' ORDER BY sk.tanggal_keluar DESC, sk.id_surat_keluar DESC'
    values = list(params)
    if limit is not None:
        sql += ' LIMIT %s OFFSET %s'
        values.extend([limit, offset])
    rows = fetch_all(sql, tuple(values))
    result = []
    for row in rows:
        item = record({k: v for k, v in row.items()
                       if k not in ('nama_penerima', 'kode_klasifikasi', 'nama_klasifikasi')})
        item.penerima = record({'nama_penerima': row['nama_penerima']})
        item.klasifikasi = None
        if row['kode_klasifikasi'] is not None:
            item.klasifikasi = record({
                'kode_klasifikasi': row['kode_klasifikasi'],
                'nama_klasifikasi': row['nama_klasifikasi'],
            })
        result.append(item)
    return result


def get_surat_keluar_filter(args):
    conditions = []
    params = []
    keyword = (args.get('q') or '').strip()
    status = (args.get('status') or '').strip()
    sifat = (args.get('sifat') or '').strip()
    start = (args.get('dari') or '').strip()
    end = (args.get('sampai') or '').strip()
    if keyword:
        like = f'%{keyword}%'
        conditions.append(
            '(sk.nomor_agenda LIKE %s OR sk.nomor_surat LIKE %s '
            'OR sk.perihal LIKE %s OR p.nama_penerima LIKE %s)'
        )
        params.extend([like, like, like, like])
    if status in STATUS_SURAT_KELUAR:
        conditions.append('sk.status_surat = %s')
        params.append(status)
    if sifat in SIFAT_SURAT:
        conditions.append('sk.sifat_surat = %s')
        params.append(sifat)
    if start:
        try:
            conditions.append('sk.tanggal_keluar >= %s')
            params.append(date.fromisoformat(start))
        except ValueError:
            pass
    if end:
        try:
            conditions.append('sk.tanggal_keluar <= %s')
            params.append(date.fromisoformat(end))
        except ValueError:
            pass
    return ' AND '.join(conditions), tuple(params)


@login_manager.user_loader
def load_user(user_id):
    try:
        return get_user(int(user_id))
    except (TypeError, ValueError):
        return None


@app.template_filter('tanggal')
def tanggal_filter(value):
    if not value:
        return '-'
    if isinstance(value, (date, datetime)):
        return value.strftime('%d-%m-%Y')
    return value


@app.template_filter('label_status')
def label_status(value):
    return (value or '').replace('_', ' ').title()


@app.context_processor
def inject_globals():
    return {
        'today': date.today(),
        'sifat_surat': SIFAT_SURAT,
        'status_surat': STATUS_SURAT,
        'status_disposisi': STATUS_DISPOSISI,
        'status_surat_keluar': STATUS_SURAT_KELUAR,
    }


def roles_required(*roles):
    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped(*args, **kwargs):
            if current_user.role not in roles:
                abort(403)
            return view_func(*args, **kwargs)
        return wrapped
    return decorator


def parse_date(value, field_name, required=False):
    value = (value or '').strip()
    if not value:
        if required:
            raise ValueError(f'{field_name} wajib diisi.')
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f'Format {field_name} tidak valid.')


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def save_uploaded_file(file_storage):
    if not file_storage or not file_storage.filename:
        return None
    original = secure_filename(file_storage.filename)
    if not original or not allowed_file(original):
        raise ValueError('Format lampiran harus PDF, PNG, JPG, atau JPEG.')
    ext = original.rsplit('.', 1)[1].lower()
    stored = f'{secrets.token_hex(16)}.{ext}'
    file_storage.save(Path(app.config['UPLOAD_FOLDER']) / stored)
    return stored


def remove_uploaded_file(filename):
    if filename:
        path = Path(app.config['UPLOAD_FOLDER']) / filename
        try:
            path.unlink(missing_ok=True)
        except OSError:
            app.logger.warning('Gagal menghapus file lampiran %s', filename)


def require_row(sql, params, message='Data tidak ditemukan.'):
    row = fetch_one(sql, params)
    if not row:
        abort(404, description=message)
    return row


# ---------- Autentikasi ----------


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        row = fetch_one(
            'SELECT id_user, nama, username, password_hash, role, created_at '
            'FROM users WHERE username = %s', (username,)
        )
        user = User(row) if row else None
        if user and user.check_password(password):
            login_user(user, remember=bool(request.form.get('remember')))
            flash(f'Selamat datang, {user.nama}.', 'success')
            next_url = request.args.get('next')
            if next_url and next_url.startswith('/') and not next_url.startswith('//'):
                return redirect(next_url)
            return redirect(url_for('dashboard'))
        flash('Username atau password tidak sesuai.', 'danger')
    return render_template('login.html')


@app.post('/logout')
@login_required
def logout():
    logout_user()
    flash('Anda telah keluar dari aplikasi.', 'success')
    return redirect(url_for('login'))


# ---------- Seeder admin pertama melalui URL ----------


@app.route('/seed-admin', methods=['GET', 'POST'])
def seed_admin():
    """Buat admin pertama melalui browser, hanya sekali, dengan password bcrypt."""
    admin_exists = fetch_one(
        "SELECT id_user FROM users WHERE role = 'admin' LIMIT 1"
    )
    if admin_exists:
        abort(404, description='Seeder admin sudah ditutup karena akun admin telah tersedia.')

    if request.method == 'POST':
        nama = (request.form.get('nama') or '').strip()
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''

        if not nama or not username:
            flash('Nama dan username wajib diisi.', 'danger')
        elif len(password) < 8:
            flash('Password minimal 8 karakter.', 'danger')
        elif len(password.encode('utf-8')) > 72:
            flash('Password maksimal 72 byte karena menggunakan bcrypt.', 'danger')
        elif fetch_one(
            'SELECT id_user FROM users WHERE username = %s', (username,)
        ):
            flash('Username sudah digunakan. Silakan pilih username lain.', 'danger')
        else:
            try:
                execute(
                    '''INSERT INTO users (nama, username, password_hash, role)
                       VALUES (%s, %s, %s, %s)''',
                    (nama, username, hash_password(password), 'admin'),
                )
                flash('Admin pertama berhasil dibuat. Silakan login.', 'success')
                return redirect(url_for('login'))
            except Exception:
                mysql.connection.rollback()
                app.logger.exception('Gagal membuat admin pertama melalui seeder')
                flash('Admin gagal dibuat. Periksa koneksi dan struktur database.', 'danger')

    html = '''
    <!doctype html>
    <html lang="id">
    <head>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>Seeder Admin - Agenda Surat</title>
        <style>
            * { box-sizing: border-box; }
            body { margin: 0; min-height: 100vh; display: grid; place-items: center;
                   padding: 24px; font-family: Arial, sans-serif; background: #f3f6fb; color: #1f2937; }
            .card { width: 100%; max-width: 440px; padding: 30px; background: #fff;
                    border: 1px solid #e5e7eb; border-radius: 16px; box-shadow: 0 12px 35px rgba(15,23,42,.08); }
            h1 { margin: 0 0 8px; font-size: 24px; }
            p { color: #64748b; line-height: 1.5; }
            label { display: block; margin: 16px 0 6px; font-size: 14px; font-weight: 600; }
            input { width: 100%; padding: 11px 12px; border: 1px solid #cbd5e1;
                    border-radius: 8px; font-size: 15px; }
            button { width: 100%; margin-top: 22px; padding: 12px; border: 0;
                     border-radius: 8px; background: #2457d6; color: white;
                     font-size: 15px; font-weight: 700; cursor: pointer; }
            .message { margin: 12px 0; padding: 10px 12px; border-radius: 8px; background: #fff1f2; color: #9f1239; }
            .note { margin-top: 18px; font-size: 12px; }
        </style>
    </head>
    <body>
      <main class="card">
        <h1>Buat Admin Pertama</h1>
        <p>Seeder ini hanya aktif sebelum akun admin pertama dibuat. Password disimpan menggunakan bcrypt.</p>
        {% with messages = get_flashed_messages(with_categories=true) %}
          {% for category, message in messages %}
            <div class="message">{{ message }}</div>
          {% endfor %}
        {% endwith %}
        <form method="post" action="{{ url_for('seed_admin') }}">
          <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
          <label for="nama">Nama admin</label>
          <input id="nama" name="nama" type="text" maxlength="100" required autocomplete="name">
          <label for="username">Username</label>
          <input id="username" name="username" type="text" maxlength="100" required autocomplete="username">
          <label for="password">Password (minimal 8 karakter)</label>
          <input id="password" name="password" type="password" minlength="8" required autocomplete="new-password">
          <button type="submit">Buat Akun Admin</button>
        </form>
        <p class="note">Setelah admin berhasil dibuat, route seeder ini otomatis dinonaktifkan.</p>
      </main>
    </body>
    </html>
    '''
    return render_template_string(html)


# ---------- Dashboard ----------


@app.route('/')
@login_required
def dashboard():
    counts = fetch_one(
        '''SELECT COUNT(*) AS total,
                  SUM(status_surat = 'diterima') AS diterima,
                  SUM(status_surat = 'didisposisikan') AS didisposisikan,
                  SUM(status_surat = 'selesai') AS selesai
           FROM surat_masuk'''
    ) or {}
    total = counts.get('total') or 0
    diterima = counts.get('diterima') or 0
    didisposisikan = counts.get('didisposisikan') or 0
    selesai = counts.get('selesai') or 0
    active_counts = fetch_one(
        '''SELECT COUNT(*) AS total,
                  SUM(kepada_user = %s AND status_disposisi <> 'selesai') AS milik_saya
           FROM disposisi WHERE status_disposisi <> 'selesai' ''',
        (current_user.id_user,),
    ) or {}
    disposisi_aktif = active_counts.get('total') or 0
    disposisi_saya = active_counts.get('milik_saya') or 0
    bulan_ini = date.today().replace(day=1)
    row = fetch_one('SELECT COUNT(*) AS total FROM surat_masuk WHERE tanggal_terima >= %s', (bulan_ini,))
    masuk_bulan_ini = row['total'] if row else 0
    terbaru = get_surat_list_rows(limit=8)

    # Statistik surat keluar
    keluar_counts = fetch_one(
        '''SELECT COUNT(*) AS total,
                  SUM(status_surat = 'draft') AS draft,
                  SUM(status_surat = 'terkirim') AS terkirim,
                  SUM(status_surat = 'selesai') AS selesai
           FROM surat_keluar'''
    ) or {}
    keluar_total = keluar_counts.get('total') or 0
    keluar_draft = keluar_counts.get('draft') or 0
    keluar_terkirim = keluar_counts.get('terkirim') or 0
    keluar_selesai = keluar_counts.get('selesai') or 0
    row = fetch_one('SELECT COUNT(*) AS total FROM surat_keluar WHERE tanggal_keluar >= %s', (bulan_ini,))
    keluar_bulan_ini = row['total'] if row else 0
    terbaru_keluar = get_surat_keluar_list_rows(limit=8)

    bulan_labels = []
    bulan_values = []
    bulan_values_keluar = []
    today = date.today()
    for offset in range(5, -1, -1):
        month_index = today.month - offset
        year = today.year
        while month_index <= 0:
            month_index += 12
            year -= 1
        first = date(year, month_index, 1)
        next_month = date(year + 1, 1, 1) if month_index == 12 else date(year, month_index + 1, 1)
        count_row = fetch_one(
            'SELECT COUNT(*) AS total FROM surat_masuk WHERE tanggal_terima >= %s AND tanggal_terima < %s',
            (first, next_month),
        )
        count_row_keluar = fetch_one(
            'SELECT COUNT(*) AS total FROM surat_keluar WHERE tanggal_keluar >= %s AND tanggal_keluar < %s',
            (first, next_month),
        )
        bulan_labels.append(first.strftime('%b %Y'))
        bulan_values.append(count_row['total'] if count_row else 0)
        bulan_values_keluar.append(count_row_keluar['total'] if count_row_keluar else 0)

    return render_template(
        'dashboard.html', total=total, diterima=diterima,
        didisposisikan=didisposisikan, selesai=selesai,
        disposisi_aktif=disposisi_aktif, disposisi_saya=disposisi_saya,
        masuk_bulan_ini=masuk_bulan_ini, terbaru=terbaru,
        keluar_total=keluar_total, keluar_draft=keluar_draft,
        keluar_terkirim=keluar_terkirim, keluar_selesai=keluar_selesai,
        keluar_bulan_ini=keluar_bulan_ini, terbaru_keluar=terbaru_keluar,
        bulan_labels=bulan_labels, bulan_values=bulan_values,
        bulan_values_keluar=bulan_values_keluar,
    )


# ---------- Agenda surat masuk ----------


@app.route('/surat')
@login_required
def daftar_surat():
    page = max(request.args.get('page', 1, type=int), 1)
    per_page = 12
    where_sql, params = get_surat_filter(request.args)
    join_sql = ' FROM surat_masuk sm INNER JOIN pengirim p ON p.id_pengirim = sm.id_pengirim'
    count_sql = 'SELECT COUNT(*) AS total' + join_sql
    if where_sql:
        count_sql += ' WHERE ' + where_sql
    count_row = fetch_one(count_sql, params)
    total_rows = count_row['total'] if count_row else 0
    pages = (total_rows + per_page - 1) // per_page
    if pages and page > pages:
        page = pages
    items = get_surat_list_rows(where_sql, params, per_page, (page - 1) * per_page)
    pagination = SimpleNamespace(
        items=items, page=page, per_page=per_page, total=total_rows,
        pages=pages, has_prev=page > 1, has_next=page < pages,
        prev_num=page - 1, next_num=page + 1,
    )
    return render_template('surat_list.html', pagination=pagination)


@app.route('/surat/tambah', methods=['GET', 'POST'])
@roles_required('admin', 'staf')
def tambah_surat():
    pengirim_list = get_pengirim_list()
    klasifikasi_list = get_klasifikasi_list()
    if request.method == 'POST':
        uploaded = None
        try:
            tanggal_terima = parse_date(request.form.get('tanggal_terima'), 'Tanggal terima', True)
            tanggal_surat = parse_date(request.form.get('tanggal_surat'), 'Tanggal surat')
            nomor_surat = (request.form.get('nomor_surat') or '').strip()
            perihal = (request.form.get('perihal') or '').strip()
            id_pengirim = int(request.form.get('id_pengirim') or 0)
            id_klasifikasi = request.form.get('id_klasifikasi') or None
            sifat = request.form.get('sifat_surat', 'biasa')
            status = request.form.get('status_surat', 'diterima')
            lampiran = int(request.form.get('jumlah_lampiran') or 0)
            if not nomor_surat or not perihal:
                raise ValueError('Nomor surat dan perihal wajib diisi.')
            if not fetch_one('SELECT id_pengirim FROM pengirim WHERE id_pengirim = %s', (id_pengirim,)):
                raise ValueError('Pilih data pengirim yang valid.')
            if sifat not in SIFAT_SURAT or status not in STATUS_SURAT:
                raise ValueError('Pilihan sifat atau status surat tidak valid.')
            if lampiran < 0 or lampiran > 999:
                raise ValueError('Jumlah lampiran harus antara 0 sampai 999.')
            if id_klasifikasi and not fetch_one(
                'SELECT id_klasifikasi FROM klasifikasi_surat WHERE id_klasifikasi = %s',
                (int(id_klasifikasi),),
            ):
                raise ValueError('Klasifikasi surat tidak valid.')
            nomor_agenda = (request.form.get('nomor_agenda') or '').strip()
            if not nomor_agenda:
                nomor_agenda = 'SM-' + datetime.now().strftime('%Y%m%d-%H%M%S-') + secrets.token_hex(2).upper()
            if fetch_one('SELECT id_surat FROM surat_masuk WHERE nomor_agenda = %s', (nomor_agenda,)):
                raise ValueError('Nomor agenda sudah digunakan.')
            uploaded = save_uploaded_file(request.files.get('file_surat'))
            new_id = execute(
                '''INSERT INTO surat_masuk
                   (nomor_agenda, tanggal_terima, tanggal_surat, nomor_surat,
                    id_pengirim, id_klasifikasi, perihal, sifat_surat,
                    jumlah_lampiran, file_surat, status_surat, keterangan, id_pencatat)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)''',
                (nomor_agenda, tanggal_terima, tanggal_surat, nomor_surat,
                 id_pengirim, int(id_klasifikasi) if id_klasifikasi else None,
                 perihal, sifat, lampiran, uploaded, status,
                 (request.form.get('keterangan') or '').strip() or None,
                 current_user.id_user),
            )
            flash('Surat masuk berhasil ditambahkan.', 'success')
            return redirect(url_for('detail_surat', id_surat=new_id))
        except (ValueError, TypeError) as exc:
            mysql.connection.rollback()
            if uploaded:
                remove_uploaded_file(uploaded)
            flash(str(exc), 'danger')
        except Exception:
            mysql.connection.rollback()
            if uploaded:
                remove_uploaded_file(uploaded)
            app.logger.exception('Gagal menambahkan surat masuk')
            flash('Surat gagal disimpan. Periksa koneksi database dan data yang dimasukkan.', 'danger')
    return render_template('surat_form.html', surat=None, pengirim_list=pengirim_list, klasifikasi_list=klasifikasi_list)


@app.route('/surat/<int:id_surat>')
@login_required
def detail_surat(id_surat):
    surat = get_surat_detail(id_surat)
    if not surat:
        abort(404)
    return render_template('surat_detail.html', surat=surat)


@app.route('/surat/<int:id_surat>/edit', methods=['GET', 'POST'])
@roles_required('admin', 'staf')
def edit_surat(id_surat):
    surat = get_surat_detail(id_surat)
    if not surat:
        abort(404)
    pengirim_list = get_pengirim_list()
    klasifikasi_list = get_klasifikasi_list()
    if request.method == 'POST':
        uploaded = None
        try:
            tanggal_terima = parse_date(request.form.get('tanggal_terima'), 'Tanggal terima', True)
            tanggal_surat = parse_date(request.form.get('tanggal_surat'), 'Tanggal surat')
            nomor_agenda = (request.form.get('nomor_agenda') or '').strip()
            nomor_surat = (request.form.get('nomor_surat') or '').strip()
            perihal = (request.form.get('perihal') or '').strip()
            id_pengirim = int(request.form.get('id_pengirim') or 0)
            id_klasifikasi = request.form.get('id_klasifikasi') or None
            sifat = request.form.get('sifat_surat', 'biasa')
            status = request.form.get('status_surat', 'diterima')
            lampiran = int(request.form.get('jumlah_lampiran') or 0)
            if not nomor_agenda or not nomor_surat or not perihal:
                raise ValueError('Nomor agenda, nomor surat, dan perihal wajib diisi.')
            duplicate = fetch_one(
                'SELECT id_surat FROM surat_masuk WHERE nomor_agenda = %s AND id_surat <> %s',
                (nomor_agenda, id_surat),
            )
            if duplicate:
                raise ValueError('Nomor agenda sudah digunakan surat lain.')
            if not fetch_one('SELECT id_pengirim FROM pengirim WHERE id_pengirim = %s', (id_pengirim,)):
                raise ValueError('Pilih data pengirim yang valid.')
            if sifat not in SIFAT_SURAT or status not in STATUS_SURAT:
                raise ValueError('Pilihan sifat atau status surat tidak valid.')
            if lampiran < 0 or lampiran > 999:
                raise ValueError('Jumlah lampiran harus antara 0 sampai 999.')
            if id_klasifikasi and not fetch_one(
                'SELECT id_klasifikasi FROM klasifikasi_surat WHERE id_klasifikasi = %s',
                (int(id_klasifikasi),),
            ):
                raise ValueError('Klasifikasi surat tidak valid.')
            uploaded = save_uploaded_file(request.files.get('file_surat'))
            old_file = surat.file_surat
            sql = '''UPDATE surat_masuk SET
                     nomor_agenda=%s, tanggal_terima=%s, tanggal_surat=%s,
                     nomor_surat=%s, id_pengirim=%s, id_klasifikasi=%s,
                     perihal=%s, sifat_surat=%s, jumlah_lampiran=%s,
                     status_surat=%s, keterangan=%s'''
            values = [nomor_agenda, tanggal_terima, tanggal_surat, nomor_surat,
                      id_pengirim, int(id_klasifikasi) if id_klasifikasi else None,
                      perihal, sifat, lampiran, status,
                      (request.form.get('keterangan') or '').strip() or None]
            if uploaded:
                sql += ', file_surat=%s'
                values.append(uploaded)
            sql += ' WHERE id_surat=%s'
            values.append(id_surat)
            execute(sql, tuple(values))
            if uploaded:
                remove_uploaded_file(old_file)
            flash('Data surat berhasil diperbarui.', 'success')
            return redirect(url_for('detail_surat', id_surat=id_surat))
        except (ValueError, TypeError) as exc:
            mysql.connection.rollback()
            if uploaded:
                remove_uploaded_file(uploaded)
            flash(str(exc), 'danger')
        except Exception:
            mysql.connection.rollback()
            if uploaded:
                remove_uploaded_file(uploaded)
            app.logger.exception('Gagal mengubah surat masuk')
            flash('Perubahan surat gagal disimpan.', 'danger')
        surat = get_surat_detail(id_surat)
    return render_template('surat_form.html', surat=surat, pengirim_list=pengirim_list, klasifikasi_list=klasifikasi_list)


@app.post('/surat/<int:id_surat>/hapus')
@roles_required('admin')
def hapus_surat(id_surat):
    row = fetch_one('SELECT file_surat FROM surat_masuk WHERE id_surat = %s', (id_surat,))
    if not row:
        abort(404)
    execute('DELETE FROM surat_masuk WHERE id_surat = %s', (id_surat,))
    remove_uploaded_file(row['file_surat'])
    flash('Surat dan riwayat disposisinya berhasil dihapus.', 'success')
    return redirect(url_for('daftar_surat'))


@app.route('/surat/<int:id_surat>/lampiran')
@login_required
def lampiran_surat(id_surat):
    row = fetch_one('SELECT file_surat FROM surat_masuk WHERE id_surat = %s', (id_surat,))
    if not row or not row['file_surat']:
        abort(404)
    return send_from_directory(
        app.config['UPLOAD_FOLDER'], row['file_surat'],
        as_attachment=False, download_name=row['file_surat'],
    )


# ---------- Disposisi ----------


@app.route('/surat/<int:id_surat>/disposisi/tambah', methods=['GET', 'POST'])
@roles_required('admin', 'pimpinan')
def tambah_disposisi(id_surat):
    surat = get_surat_detail(id_surat)
    if not surat:
        abort(404)
    penerima_list = [record(r) for r in fetch_all(
        'SELECT id_user, nama, username, role FROM users WHERE id_user <> %s ORDER BY nama',
        (current_user.id_user,),
    )]
    if request.method == 'POST':
        try:
            kepada_user = int(request.form.get('kepada_user') or 0)
            penerima = fetch_one('SELECT id_user FROM users WHERE id_user = %s', (kepada_user,))
            instruksi = (request.form.get('instruksi') or '').strip()
            tanggal_disposisi = parse_date(request.form.get('tanggal_disposisi'), 'Tanggal disposisi', True)
            batas_waktu = parse_date(request.form.get('batas_waktu'), 'Batas waktu')
            if not penerima:
                raise ValueError('Pilih penerima disposisi yang valid.')
            if not instruksi:
                raise ValueError('Instruksi disposisi wajib diisi.')
            execute_transaction([
                ('''INSERT INTO disposisi
                    (id_surat, dari_user, kepada_user, tanggal_disposisi,
                     instruksi, batas_waktu, status_disposisi, catatan)
                    VALUES (%s, %s, %s, %s, %s, %s, 'belum_diproses', %s)''',
                 (id_surat, current_user.id_user, kepada_user, tanggal_disposisi,
                  instruksi, batas_waktu,
                  (request.form.get('catatan') or '').strip() or None)),
                ("UPDATE surat_masuk SET status_surat = 'didisposisikan' WHERE id_surat = %s", (id_surat,)),
            ])
            flash('Disposisi berhasil dikirim.', 'success')
            return redirect(url_for('detail_surat', id_surat=id_surat))
        except (ValueError, TypeError) as exc:
            mysql.connection.rollback()
            flash(str(exc), 'danger')
        except Exception:
            mysql.connection.rollback()
            app.logger.exception('Gagal membuat disposisi')
            flash('Disposisi gagal disimpan. Periksa koneksi database.', 'danger')
    return render_template('disposisi_form.html', surat=surat, penerima_list=penerima_list)


@app.post('/disposisi/<int:id_disposisi>/status')
@login_required
def update_status_disposisi(id_disposisi):
    disposisi = fetch_one('SELECT * FROM disposisi WHERE id_disposisi = %s', (id_disposisi,))
    if not disposisi:
        abort(404)
    if current_user.role not in ('admin', 'pimpinan') and disposisi['kepada_user'] != current_user.id_user:
        abort(403)
    status = request.form.get('status_disposisi')
    if status not in STATUS_DISPOSISI:
        flash('Status disposisi tidak valid.', 'danger')
    else:
        catatan = (request.form.get('catatan') or '').strip() or None
        if status == 'selesai':
            other_open = fetch_one(
                '''SELECT COUNT(*) AS total FROM disposisi
                   WHERE id_surat = %s AND id_disposisi <> %s
                     AND status_disposisi <> 'selesai' ''',
                (disposisi['id_surat'], id_disposisi),
            )
            new_surat_status = 'selesai' if (other_open['total'] or 0) == 0 else 'didisposisikan'
        else:
            new_surat_status = 'didisposisikan'
        execute_transaction([
            ('UPDATE disposisi SET status_disposisi=%s, catatan=%s WHERE id_disposisi=%s',
             (status, catatan, id_disposisi)),
            ('UPDATE surat_masuk SET status_surat=%s WHERE id_surat=%s',
             (new_surat_status, disposisi['id_surat'])),
        ])
        flash('Status disposisi berhasil diperbarui.', 'success')
    return redirect(url_for('detail_surat', id_surat=disposisi['id_surat']))


# ---------- Agenda surat keluar ----------


@app.route('/surat-keluar')
@login_required
def daftar_surat_keluar():
    page = max(request.args.get('page', 1, type=int), 1)
    per_page = 12
    where_sql, params = get_surat_keluar_filter(request.args)
    join_sql = ' FROM surat_keluar sk INNER JOIN penerima p ON p.id_penerima = sk.id_penerima'
    count_sql = 'SELECT COUNT(*) AS total' + join_sql
    if where_sql:
        count_sql += ' WHERE ' + where_sql
    count_row = fetch_one(count_sql, params)
    total_rows = count_row['total'] if count_row else 0
    pages = (total_rows + per_page - 1) // per_page
    if pages and page > pages:
        page = pages
    items = get_surat_keluar_list_rows(where_sql, params, per_page, (page - 1) * per_page)
    pagination = SimpleNamespace(
        items=items, page=page, per_page=per_page, total=total_rows,
        pages=pages, has_prev=page > 1, has_next=page < pages,
        prev_num=page - 1, next_num=page + 1,
    )
    return render_template('surat_keluar_list.html', pagination=pagination)


@app.route('/surat-keluar/tambah', methods=['GET', 'POST'])
@roles_required('admin', 'staf')
def tambah_surat_keluar():
    penerima_list = get_penerima_list()
    klasifikasi_list = get_klasifikasi_list()
    if request.method == 'POST':
        uploaded = None
        try:
            tanggal_keluar = parse_date(request.form.get('tanggal_keluar'), 'Tanggal keluar', True)
            tanggal_surat = parse_date(request.form.get('tanggal_surat'), 'Tanggal surat')
            nomor_surat = (request.form.get('nomor_surat') or '').strip()
            perihal = (request.form.get('perihal') or '').strip()
            id_penerima = int(request.form.get('id_penerima') or 0)
            id_klasifikasi = request.form.get('id_klasifikasi') or None
            sifat = request.form.get('sifat_surat', 'biasa')
            status = request.form.get('status_surat', 'draft')
            lampiran = int(request.form.get('jumlah_lampiran') or 0)
            if not nomor_surat or not perihal:
                raise ValueError('Nomor surat dan perihal wajib diisi.')
            if not fetch_one('SELECT id_penerima FROM penerima WHERE id_penerima = %s', (id_penerima,)):
                raise ValueError('Pilih data penerima yang valid.')
            if sifat not in SIFAT_SURAT or status not in STATUS_SURAT_KELUAR:
                raise ValueError('Pilihan sifat atau status surat tidak valid.')
            if lampiran < 0 or lampiran > 999:
                raise ValueError('Jumlah lampiran harus antara 0 sampai 999.')
            if id_klasifikasi and not fetch_one(
                'SELECT id_klasifikasi FROM klasifikasi_surat WHERE id_klasifikasi = %s',
                (int(id_klasifikasi),),
            ):
                raise ValueError('Klasifikasi surat tidak valid.')
            nomor_agenda = (request.form.get('nomor_agenda') or '').strip()
            if not nomor_agenda:
                nomor_agenda = 'SK-' + datetime.now().strftime('%Y%m%d-%H%M%S-') + secrets.token_hex(2).upper()
            if fetch_one('SELECT id_surat_keluar FROM surat_keluar WHERE nomor_agenda = %s', (nomor_agenda,)):
                raise ValueError('Nomor agenda sudah digunakan.')
            uploaded = save_uploaded_file(request.files.get('file_surat'))
            new_id = execute(
                '''INSERT INTO surat_keluar
                   (nomor_agenda, tanggal_keluar, tanggal_surat, nomor_surat,
                    id_penerima, id_klasifikasi, perihal, sifat_surat,
                    jumlah_lampiran, file_surat, status_surat, keterangan, id_pencatat)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)''',
                (nomor_agenda, tanggal_keluar, tanggal_surat, nomor_surat,
                 id_penerima, int(id_klasifikasi) if id_klasifikasi else None,
                 perihal, sifat, lampiran, uploaded, status,
                 (request.form.get('keterangan') or '').strip() or None,
                 current_user.id_user),
            )
            flash('Surat keluar berhasil ditambahkan.', 'success')
            return redirect(url_for('detail_surat_keluar', id_surat_keluar=new_id))
        except (ValueError, TypeError) as exc:
            mysql.connection.rollback()
            if uploaded:
                remove_uploaded_file(uploaded)
            flash(str(exc), 'danger')
        except Exception:
            mysql.connection.rollback()
            if uploaded:
                remove_uploaded_file(uploaded)
            app.logger.exception('Gagal menambahkan surat keluar')
            flash('Surat gagal disimpan. Periksa koneksi database dan data yang dimasukkan.', 'danger')
    return render_template('surat_keluar_form.html', surat=None,
                           penerima_list=penerima_list, klasifikasi_list=klasifikasi_list)


@app.route('/surat-keluar/<int:id_surat_keluar>')
@login_required
def detail_surat_keluar(id_surat_keluar):
    surat = get_surat_keluar_detail(id_surat_keluar)
    if not surat:
        abort(404)
    return render_template('surat_keluar_detail.html', surat=surat)


@app.route('/surat-keluar/<int:id_surat_keluar>/edit', methods=['GET', 'POST'])
@roles_required('admin', 'staf')
def edit_surat_keluar(id_surat_keluar):
    surat = get_surat_keluar_detail(id_surat_keluar)
    if not surat:
        abort(404)
    penerima_list = get_penerima_list()
    klasifikasi_list = get_klasifikasi_list()
    if request.method == 'POST':
        uploaded = None
        try:
            tanggal_keluar = parse_date(request.form.get('tanggal_keluar'), 'Tanggal keluar', True)
            tanggal_surat = parse_date(request.form.get('tanggal_surat'), 'Tanggal surat')
            nomor_agenda = (request.form.get('nomor_agenda') or '').strip()
            nomor_surat = (request.form.get('nomor_surat') or '').strip()
            perihal = (request.form.get('perihal') or '').strip()
            id_penerima = int(request.form.get('id_penerima') or 0)
            id_klasifikasi = request.form.get('id_klasifikasi') or None
            sifat = request.form.get('sifat_surat', 'biasa')
            status = request.form.get('status_surat', 'draft')
            lampiran = int(request.form.get('jumlah_lampiran') or 0)
            if not nomor_agenda or not nomor_surat or not perihal:
                raise ValueError('Nomor agenda, nomor surat, dan perihal wajib diisi.')
            duplicate = fetch_one(
                'SELECT id_surat_keluar FROM surat_keluar WHERE nomor_agenda = %s AND id_surat_keluar <> %s',
                (nomor_agenda, id_surat_keluar),
            )
            if duplicate:
                raise ValueError('Nomor agenda sudah digunakan surat lain.')
            if not fetch_one('SELECT id_penerima FROM penerima WHERE id_penerima = %s', (id_penerima,)):
                raise ValueError('Pilih data penerima yang valid.')
            if sifat not in SIFAT_SURAT or status not in STATUS_SURAT_KELUAR:
                raise ValueError('Pilihan sifat atau status surat tidak valid.')
            if lampiran < 0 or lampiran > 999:
                raise ValueError('Jumlah lampiran harus antara 0 sampai 999.')
            if id_klasifikasi and not fetch_one(
                'SELECT id_klasifikasi FROM klasifikasi_surat WHERE id_klasifikasi = %s',
                (int(id_klasifikasi),),
            ):
                raise ValueError('Klasifikasi surat tidak valid.')
            uploaded = save_uploaded_file(request.files.get('file_surat'))
            old_file = surat.file_surat
            sql = '''UPDATE surat_keluar SET
                     nomor_agenda=%s, tanggal_keluar=%s, tanggal_surat=%s,
                     nomor_surat=%s, id_penerima=%s, id_klasifikasi=%s,
                     perihal=%s, sifat_surat=%s, jumlah_lampiran=%s,
                     status_surat=%s, keterangan=%s'''
            values = [nomor_agenda, tanggal_keluar, tanggal_surat, nomor_surat,
                      id_penerima, int(id_klasifikasi) if id_klasifikasi else None,
                      perihal, sifat, lampiran, status,
                      (request.form.get('keterangan') or '').strip() or None]
            if uploaded:
                sql += ', file_surat=%s'
                values.append(uploaded)
            sql += ' WHERE id_surat_keluar=%s'
            values.append(id_surat_keluar)
            execute(sql, tuple(values))
            if uploaded:
                remove_uploaded_file(old_file)
            flash('Data surat keluar berhasil diperbarui.', 'success')
            return redirect(url_for('detail_surat_keluar', id_surat_keluar=id_surat_keluar))
        except (ValueError, TypeError) as exc:
            mysql.connection.rollback()
            if uploaded:
                remove_uploaded_file(uploaded)
            flash(str(exc), 'danger')
        except Exception:
            mysql.connection.rollback()
            if uploaded:
                remove_uploaded_file(uploaded)
            app.logger.exception('Gagal mengubah surat keluar')
            flash('Perubahan surat gagal disimpan.', 'danger')
        surat = get_surat_keluar_detail(id_surat_keluar)
    return render_template('surat_keluar_form.html', surat=surat,
                           penerima_list=penerima_list, klasifikasi_list=klasifikasi_list)


@app.post('/surat-keluar/<int:id_surat_keluar>/hapus')
@roles_required('admin')
def hapus_surat_keluar(id_surat_keluar):
    row = fetch_one('SELECT file_surat FROM surat_keluar WHERE id_surat_keluar = %s', (id_surat_keluar,))
    if not row:
        abort(404)
    execute('DELETE FROM surat_keluar WHERE id_surat_keluar = %s', (id_surat_keluar,))
    remove_uploaded_file(row['file_surat'])
    flash('Surat keluar berhasil dihapus.', 'success')
    return redirect(url_for('daftar_surat_keluar'))


@app.route('/surat-keluar/<int:id_surat_keluar>/lampiran')
@login_required
def lampiran_surat_keluar(id_surat_keluar):
    row = fetch_one('SELECT file_surat FROM surat_keluar WHERE id_surat_keluar = %s', (id_surat_keluar,))
    if not row or not row['file_surat']:
        abort(404)
    return send_from_directory(
        app.config['UPLOAD_FOLDER'], row['file_surat'],
        as_attachment=False, download_name=row['file_surat'],
    )


# ---------- Master pengirim ----------


@app.route('/pengirim', methods=['GET', 'POST'])
@roles_required('admin', 'staf')
def data_pengirim():
    if request.method == 'POST':
        nama = (request.form.get('nama_pengirim') or '').strip()
        if not nama:
            flash('Nama pengirim wajib diisi.', 'danger')
        else:
            execute(
                'INSERT INTO pengirim (nama_pengirim, alamat, email, no_telepon) VALUES (%s, %s, %s, %s)',
                (nama, (request.form.get('alamat') or '').strip() or None,
                 (request.form.get('email') or '').strip() or None,
                 (request.form.get('no_telepon') or '').strip() or None),
            )
            flash('Data pengirim berhasil ditambahkan.', 'success')
            return redirect(url_for('data_pengirim'))
    keyword = (request.args.get('q') or '').strip()
    if keyword:
        pengirim_rows = fetch_all(
            'SELECT * FROM pengirim WHERE nama_pengirim LIKE %s ORDER BY nama_pengirim',
            (f'%{keyword}%',),
        )
    else:
        pengirim_rows = fetch_all('SELECT * FROM pengirim ORDER BY nama_pengirim')
    return render_template(
        'pengirim.html', pengirim_list=[record(r) for r in pengirim_rows], keyword=keyword,
    )


@app.route('/pengirim/<int:id_pengirim>/edit', methods=['GET', 'POST'])
@roles_required('admin', 'staf')
def edit_pengirim(id_pengirim):
    row = fetch_one('SELECT * FROM pengirim WHERE id_pengirim = %s', (id_pengirim,))
    if not row:
        abort(404)
    item = record(row)
    if request.method == 'POST':
        nama = (request.form.get('nama_pengirim') or '').strip()
        if not nama:
            flash('Nama pengirim wajib diisi.', 'danger')
        else:
            execute(
                '''UPDATE pengirim SET nama_pengirim=%s, alamat=%s, email=%s, no_telepon=%s
                   WHERE id_pengirim=%s''',
                (nama, (request.form.get('alamat') or '').strip() or None,
                 (request.form.get('email') or '').strip() or None,
                 (request.form.get('no_telepon') or '').strip() or None, id_pengirim),
            )
            flash('Data pengirim diperbarui.', 'success')
            return redirect(url_for('data_pengirim'))
        item = record({
            'id_pengirim': id_pengirim, 'nama_pengirim': nama,
            'alamat': request.form.get('alamat'), 'email': request.form.get('email'),
            'no_telepon': request.form.get('no_telepon'),
        })
    return render_template('pengirim_edit.html', item=item)


@app.post('/pengirim/<int:id_pengirim>/hapus')
@roles_required('admin')
def hapus_pengirim(id_pengirim):
    used = fetch_one('SELECT id_surat FROM surat_masuk WHERE id_pengirim = %s LIMIT 1', (id_pengirim,))
    if used:
        flash('Pengirim tidak dapat dihapus karena sudah digunakan pada data surat.', 'warning')
    else:
        execute('DELETE FROM pengirim WHERE id_pengirim = %s', (id_pengirim,))
        flash('Data pengirim dihapus.', 'success')
    return redirect(url_for('data_pengirim'))


# ---------- Master penerima ----------


@app.route('/penerima', methods=['GET', 'POST'])
@roles_required('admin', 'staf')
def data_penerima():
    if request.method == 'POST':
        nama = (request.form.get('nama_penerima') or '').strip()
        if not nama:
            flash('Nama penerima wajib diisi.', 'danger')
        else:
            execute(
                'INSERT INTO penerima (nama_penerima, alamat, email, no_telepon) VALUES (%s, %s, %s, %s)',
                (nama, (request.form.get('alamat') or '').strip() or None,
                 (request.form.get('email') or '').strip() or None,
                 (request.form.get('no_telepon') or '').strip() or None),
            )
            flash('Data penerima berhasil ditambahkan.', 'success')
            return redirect(url_for('data_penerima'))
    keyword = (request.args.get('q') or '').strip()
    if keyword:
        penerima_rows = fetch_all(
            'SELECT * FROM penerima WHERE nama_penerima LIKE %s ORDER BY nama_penerima',
            (f'%{keyword}%',),
        )
    else:
        penerima_rows = fetch_all('SELECT * FROM penerima ORDER BY nama_penerima')
    return render_template(
        'penerima.html', penerima_list=[record(r) for r in penerima_rows], keyword=keyword,
    )


@app.route('/penerima/<int:id_penerima>/edit', methods=['GET', 'POST'])
@roles_required('admin', 'staf')
def edit_penerima(id_penerima):
    row = fetch_one('SELECT * FROM penerima WHERE id_penerima = %s', (id_penerima,))
    if not row:
        abort(404)
    item = record(row)
    if request.method == 'POST':
        nama = (request.form.get('nama_penerima') or '').strip()
        if not nama:
            flash('Nama penerima wajib diisi.', 'danger')
        else:
            execute(
                '''UPDATE penerima SET nama_penerima=%s, alamat=%s, email=%s, no_telepon=%s
                   WHERE id_penerima=%s''',
                (nama, (request.form.get('alamat') or '').strip() or None,
                 (request.form.get('email') or '').strip() or None,
                 (request.form.get('no_telepon') or '').strip() or None, id_penerima),
            )
            flash('Data penerima diperbarui.', 'success')
            return redirect(url_for('data_penerima'))
        item = record({
            'id_penerima': id_penerima, 'nama_penerima': nama,
            'alamat': request.form.get('alamat'), 'email': request.form.get('email'),
            'no_telepon': request.form.get('no_telepon'),
        })
    return render_template('penerima_edit.html', item=item)


@app.post('/penerima/<int:id_penerima>/hapus')
@roles_required('admin')
def hapus_penerima(id_penerima):
    used = fetch_one('SELECT id_surat_keluar FROM surat_keluar WHERE id_penerima = %s LIMIT 1', (id_penerima,))
    if used:
        flash('Penerima tidak dapat dihapus karena sudah digunakan pada data surat keluar.', 'warning')
    else:
        execute('DELETE FROM penerima WHERE id_penerima = %s', (id_penerima,))
        flash('Data penerima dihapus.', 'success')
    return redirect(url_for('data_penerima'))


# ---------- Master klasifikasi ----------


@app.route('/klasifikasi', methods=['GET', 'POST'])
@roles_required('admin', 'staf')
def data_klasifikasi():
    if request.method == 'POST':
        kode = (request.form.get('kode_klasifikasi') or '').strip().upper()
        nama = (request.form.get('nama_klasifikasi') or '').strip()
        if not kode or not nama:
            flash('Kode dan nama klasifikasi wajib diisi.', 'danger')
        elif fetch_one('SELECT id_klasifikasi FROM klasifikasi_surat WHERE kode_klasifikasi = %s', (kode,)):
            flash('Kode klasifikasi sudah digunakan.', 'danger')
        else:
            execute(
                'INSERT INTO klasifikasi_surat (kode_klasifikasi, nama_klasifikasi, keterangan) VALUES (%s, %s, %s)',
                (kode, nama, (request.form.get('keterangan') or '').strip() or None),
            )
            flash('Klasifikasi berhasil ditambahkan.', 'success')
            return redirect(url_for('data_klasifikasi'))
    klasifikasi_list = get_klasifikasi_list()
    return render_template('klasifikasi.html', klasifikasi_list=klasifikasi_list)


@app.route('/klasifikasi/<int:id_klasifikasi>/edit', methods=['GET', 'POST'])
@roles_required('admin', 'staf')
def edit_klasifikasi(id_klasifikasi):
    row = fetch_one('SELECT * FROM klasifikasi_surat WHERE id_klasifikasi = %s', (id_klasifikasi,))
    if not row:
        abort(404)
    item = record(row)
    if request.method == 'POST':
        kode = (request.form.get('kode_klasifikasi') or '').strip().upper()
        nama = (request.form.get('nama_klasifikasi') or '').strip()
        duplicate = fetch_one(
            'SELECT id_klasifikasi FROM klasifikasi_surat WHERE kode_klasifikasi=%s AND id_klasifikasi<>%s',
            (kode, id_klasifikasi),
        ) if kode else None
        if not kode or not nama:
            flash('Kode dan nama klasifikasi wajib diisi.', 'danger')
        elif duplicate:
            flash('Kode klasifikasi sudah digunakan.', 'danger')
        else:
            execute(
                '''UPDATE klasifikasi_surat SET kode_klasifikasi=%s, nama_klasifikasi=%s, keterangan=%s
                   WHERE id_klasifikasi=%s''',
                (kode, nama, (request.form.get('keterangan') or '').strip() or None, id_klasifikasi),
            )
            flash('Klasifikasi diperbarui.', 'success')
            return redirect(url_for('data_klasifikasi'))
        item = record({
            'id_klasifikasi': id_klasifikasi, 'kode_klasifikasi': kode,
            'nama_klasifikasi': nama, 'keterangan': request.form.get('keterangan'),
        })
    return render_template('klasifikasi_edit.html', item=item)


@app.post('/klasifikasi/<int:id_klasifikasi>/hapus')
@roles_required('admin')
def hapus_klasifikasi(id_klasifikasi):
    used = fetch_one('SELECT id_surat FROM surat_masuk WHERE id_klasifikasi = %s LIMIT 1', (id_klasifikasi,))
    if used:
        flash('Klasifikasi tidak dapat dihapus karena sedang digunakan surat.', 'warning')
    else:
        execute('DELETE FROM klasifikasi_surat WHERE id_klasifikasi = %s', (id_klasifikasi,))
        flash('Klasifikasi dihapus.', 'success')
    return redirect(url_for('data_klasifikasi'))


# ---------- Manajemen pengguna ----------


@app.route('/pengguna')
@roles_required('admin')
def data_pengguna():
    users = [record(r) for r in fetch_all(
        'SELECT id_user, nama, username, role, created_at FROM users ORDER BY nama'
    )]
    return render_template('users.html', users=users)


@app.route('/pengguna/tambah', methods=['GET', 'POST'])
@roles_required('admin')
def tambah_pengguna():
    if request.method == 'POST':
        nama = (request.form.get('nama') or '').strip()
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        role = request.form.get('role') or 'staf'
        if not nama or not username or len(password) < 8:
            flash('Nama, username, dan password minimal 8 karakter wajib diisi.', 'danger')
        elif len(password.encode('utf-8')) > 72:
            flash('Password maksimal 72 byte karena menggunakan bcrypt.', 'danger')
        elif role not in ('admin', 'pimpinan', 'staf'):
            flash('Role tidak valid.', 'danger')
        elif fetch_one('SELECT id_user FROM users WHERE username = %s', (username,)):
            flash('Username sudah digunakan.', 'danger')
        else:
            password_hash = hash_password(password)
            execute(
                'INSERT INTO users (nama, username, password_hash, role) VALUES (%s, %s, %s, %s)',
                (nama, username, password_hash, role),
            )
            flash('Pengguna baru berhasil dibuat.', 'success')
            return redirect(url_for('data_pengguna'))
    return render_template('user_form.html', user=None)


@app.route('/pengguna/<int:id_user>/edit', methods=['GET', 'POST'])
@roles_required('admin')
def edit_pengguna(id_user):
    row = fetch_one('SELECT id_user, nama, username, role FROM users WHERE id_user = %s', (id_user,))
    if not row:
        abort(404)
    user = record(row)
    if request.method == 'POST':
        nama = (request.form.get('nama') or '').strip()
        username = (request.form.get('username') or '').strip()
        role = request.form.get('role') or 'staf'
        password = request.form.get('password') or ''
        duplicate = fetch_one(
            'SELECT id_user FROM users WHERE username=%s AND id_user<>%s', (username, id_user)
        ) if username else None
        if not nama or not username:
            flash('Nama dan username wajib diisi.', 'danger')
        elif duplicate:
            flash('Username sudah digunakan.', 'danger')
        elif role not in ('admin', 'pimpinan', 'staf'):
            flash('Role tidak valid.', 'danger')
        elif id_user == current_user.id_user and role != 'admin':
            flash('Anda tidak dapat menurunkan role akun admin yang sedang digunakan.', 'warning')
        elif password and len(password) < 8:
            flash('Password baru minimal 8 karakter.', 'danger')
        elif password and len(password.encode('utf-8')) > 72:
            flash('Password baru maksimal 72 byte karena menggunakan bcrypt.', 'danger')
        else:
            if password:
                execute(
                    'UPDATE users SET nama=%s, username=%s, role=%s, password_hash=%s WHERE id_user=%s',
                    (nama, username, role, hash_password(password), id_user),
                )
            else:
                execute(
                    'UPDATE users SET nama=%s, username=%s, role=%s WHERE id_user=%s',
                    (nama, username, role, id_user),
                )
            flash('Data pengguna diperbarui.', 'success')
            return redirect(url_for('data_pengguna'))
        user = record({'id_user': id_user, 'nama': nama, 'username': username, 'role': role})
    return render_template('user_form.html', user=user)


@app.post('/pengguna/<int:id_user>/hapus')
@roles_required('admin')
def hapus_pengguna(id_user):
    user = get_user_record(id_user)
    if not user:
        abort(404)
    if user.id_user == current_user.id_user:
        flash('Akun yang sedang digunakan tidak dapat dihapus.', 'warning')
    else:
        has_surat = fetch_one('SELECT id_surat FROM surat_masuk WHERE id_pencatat=%s LIMIT 1', (id_user,))
        has_surat_keluar = fetch_one(
            'SELECT id_surat_keluar FROM surat_keluar WHERE id_pencatat=%s LIMIT 1', (id_user,)
        )
        has_disposisi = fetch_one(
            'SELECT id_disposisi FROM disposisi WHERE dari_user=%s OR kepada_user=%s LIMIT 1',
            (id_user, id_user),
        )
        if has_surat or has_surat_keluar or has_disposisi:
            flash('Pengguna tidak dapat dihapus karena memiliki riwayat pencatatan atau disposisi.', 'warning')
        else:
            execute('DELETE FROM users WHERE id_user=%s', (id_user,))
            flash('Pengguna dihapus.', 'success')
    return redirect(url_for('data_pengguna'))


# ---------- Laporan ----------


@app.route('/laporan')
@login_required
def laporan():
    where_sql, params = get_surat_filter(request.args)
    rows = get_surat_list_rows(where_sql, params)
    ringkasan = {
        'total': len(rows),
        'diterima': sum(1 for x in rows if x.status_surat == 'diterima'),
        'didisposisikan': sum(1 for x in rows if x.status_surat == 'didisposisikan'),
        'selesai': sum(1 for x in rows if x.status_surat == 'selesai'),
    }
    return render_template('laporan.html', rows=rows, ringkasan=ringkasan)


@app.route('/laporan/export.csv')
@login_required
def export_laporan():
    where_sql, params = get_surat_filter(request.args)
    rows = get_surat_list_rows(where_sql, params)
    output = io.StringIO()
    writer = csv.writer(output, delimiter=';')
    writer.writerow([
        'Nomor Agenda', 'Tanggal Terima', 'Tanggal Surat', 'Nomor Surat',
        'Pengirim', 'Klasifikasi', 'Perihal', 'Sifat', 'Lampiran', 'Status',
    ])

    def csv_safe(value):
        value = '' if value is None else str(value)
        if value.startswith(('=', '+', '-', '@', '\t', '\r')):
            value = "'" + value
        return value

    for surat in rows:
        writer.writerow([csv_safe(value) for value in [
            surat.nomor_agenda, surat.tanggal_terima, surat.tanggal_surat or '',
            surat.nomor_surat, surat.pengirim.nama_pengirim,
            surat.klasifikasi.nama_klasifikasi if surat.klasifikasi else '',
            surat.perihal, surat.sifat_surat, surat.jumlah_lampiran, surat.status_surat,
        ]])
    response = make_response('\ufeff' + output.getvalue())
    response.headers['Content-Type'] = 'text/csv; charset=utf-8'
    response.headers['Content-Disposition'] = (
        f'attachment; filename=laporan-agenda-surat-{date.today().isoformat()}.csv'
    )
    return response


@app.route('/laporan/surat-keluar')
@login_required
def laporan_surat_keluar():
    where_sql, params = get_surat_keluar_filter(request.args)
    rows = get_surat_keluar_list_rows(where_sql, params)
    ringkasan = {
        'total': len(rows),
        'draft': sum(1 for x in rows if x.status_surat == 'draft'),
        'terkirim': sum(1 for x in rows if x.status_surat == 'terkirim'),
        'selesai': sum(1 for x in rows if x.status_surat == 'selesai'),
    }
    return render_template('laporan_surat_keluar.html', rows=rows, ringkasan=ringkasan)


@app.route('/laporan/surat-keluar/export.csv')
@login_required
def export_laporan_surat_keluar():
    where_sql, params = get_surat_keluar_filter(request.args)
    rows = get_surat_keluar_list_rows(where_sql, params)
    output = io.StringIO()
    writer = csv.writer(output, delimiter=';')
    writer.writerow([
        'Nomor Agenda', 'Tanggal Keluar', 'Tanggal Surat', 'Nomor Surat',
        'Penerima', 'Klasifikasi', 'Perihal', 'Sifat', 'Lampiran', 'Status',
    ])

    def csv_safe(value):
        value = '' if value is None else str(value)
        if value.startswith(('=', '+', '-', '@', '\t', '\r')):
            value = "'" + value
        return value

    for surat in rows:
        writer.writerow([csv_safe(v) for v in [
            surat.nomor_agenda, surat.tanggal_keluar, surat.tanggal_surat or '',
            surat.nomor_surat, surat.penerima.nama_penerima,
            surat.klasifikasi.nama_klasifikasi if surat.klasifikasi else '',
            surat.perihal, surat.sifat_surat, surat.jumlah_lampiran, surat.status_surat,
        ]])
    response = make_response('\ufeff' + output.getvalue())
    response.headers['Content-Type'] = 'text/csv; charset=utf-8'
    response.headers['Content-Disposition'] = (
        f'attachment; filename=laporan-surat-keluar-{date.today().isoformat()}.csv'
    )
    return response


# ---------- Diagnostik database melalui route ----------


@app.route('/check-db')
@roles_required('admin')
def check_db_route():
    required_tables = {
        'users', 'pengirim', 'penerima', 'klasifikasi_surat',
        'surat_masuk', 'surat_keluar', 'disposisi',
    }
    rows = fetch_all('SHOW TABLES')
    found = {next(iter(row.values())) for row in rows}
    missing = sorted(required_tables - found)
    if missing:
        return 'Tabel belum tersedia: ' + ', '.join(missing), 500
    return 'Koneksi MySQL berhasil. Semua tabel aplikasi tersedia.'


@app.errorhandler(403)
def forbidden(_error):
    return render_template(
        'error.html', code=403,
        message='Anda tidak memiliki hak akses untuk halaman ini.',
    ), 403


@app.errorhandler(404)
def not_found(_error):
    return render_template(
        'error.html', code=404,
        message='Data atau halaman yang Anda cari tidak ditemukan.',
    ), 404


@app.errorhandler(413)
def too_large(_error):
    flash('Ukuran file terlalu besar. Maksimal 10 MB.', 'danger')
    return redirect(url_for('daftar_surat'))


if __name__ == '__main__':
    app.run(debug=True)