import os
import re
from datetime import timedelta
from pathlib import Path

import click
from flask import Flask, render_template, request
from flask_login import LoginManager, current_user
from flask_wtf.csrf import CSRFProtect
from werkzeug.exceptions import HTTPException
from werkzeug.security import generate_password_hash

from .db import audit, close_db, get_db, init_schema
from .users import DEMO_USERNAMES, User

ROOT = Path(__file__).resolve().parents[2]
login_manager = LoginManager()
csrf = CSRFProtect()

ENVIRONMENTS = ('development', 'testing', 'production')


def env_bool(name):
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip().lower()
    if value in ('1', 'true', 'yes'):
        return True
    if value in ('0', 'false', 'no'):
        return False
    raise RuntimeError(f'{name} must be true or false.')


def load_env_config(app):
    # Env vars override instance/config.py
    env_name = os.environ.get('GALLERY_ENV', app.config.get('GALLERY_ENV', 'development'))
    env_name = env_name.strip().lower()
    if env_name not in ENVIRONMENTS:
        raise RuntimeError('GALLERY_ENV must be development, testing or production.')
    app.config['GALLERY_ENV'] = env_name

    if os.environ.get('GALLERY_SECRET_KEY'):
        app.config['SECRET_KEY'] = os.environ['GALLERY_SECRET_KEY']
    if os.environ.get('GALLERY_DATABASE'):
        app.config['DATABASE'] = os.environ['GALLERY_DATABASE']
    secure = env_bool('GALLERY_COOKIE_SECURE')
    if secure is not None:
        app.config['SESSION_COOKIE_SECURE'] = secure


def check_production_config(app):
    # Production must use HTTPS-only cookies and no debug mode.
    if app.config['GALLERY_ENV'] != 'production':
        return
    if app.config['SESSION_COOKIE_SECURE'] is not True:
        raise RuntimeError('Production requires GALLERY_COOKIE_SECURE=true (HTTPS).')
    if app.config['DEBUG'] or app.config.get('TESTING'):
        raise RuntimeError('Production must not run in debug or testing mode.')


def create_app(test_config=None):
    instance = ROOT / 'instance'
    instance.mkdir(exist_ok=True)
    app = Flask(
        __name__,
        instance_path=str(instance),
        instance_relative_config=True,
        template_folder=str(ROOT / 'src/frontend/templates'),
        static_folder=str(ROOT / 'src/frontend/static'),
    )
    app.config.update(
        SECRET_KEY='',
        DATABASE=str(instance / 'week6.db'),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=False, 
        PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
        MAX_CONTENT_LENGTH=16 * 1024,  # Reject huge requests (DoS).
        DEBUG=False,
    )
    app.config.from_pyfile('config.py', silent=True)
    load_env_config(app)
    if test_config is not None:
        app.config.update(test_config)
    check_production_config(app)
    # Refuse to start with a missing or weak secret key (it signs session cookies).
    if not isinstance(app.config['SECRET_KEY'], str) or len(app.config['SECRET_KEY']) < 32:
        raise RuntimeError('Run tools/setup_local.py to generate a local secret key.')
    assert not app.config['DEBUG'] or app.config.get('TESTING'), 'Debug mode leaks internals'

    app.teardown_appcontext(close_db)
    login_manager.init_app(app)
    login_manager.login_view = 'web.login'
    csrf.init_app(app)  # CSRF token required on every POST.

    # Default deny: every page needs login except the few listed here.
    @app.before_request
    def default_deny_unauthenticated():
        if request.endpoint in ('web.index', 'web.login', 'static', None):
            return None
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        return None

    @login_manager.user_loader
    def load_user(session_id):
        # Strictly parse the "id:version" value; reject anything odd.
        user_id, _, version = str(session_id).partition(':')
        if not user_id.isascii() or not user_id.isdigit() or not version.isascii() or not version.isdigit():
            return None
        if len(user_id) > 9 or len(version) > 9:
            return None
        row = get_db().execute('SELECT * FROM users WHERE id = ?', (int(user_id),)).fetchone()
        # Old version = session was revoked (logout or role change).
        if row is None or row['session_version'] != int(version):
            return None
        # Disabled account = existing sessions stop working right away.
        if not row['is_active']:
            return None
        assert row['id'] == int(user_id)
        return User(row)

    @app.after_request
    def harden_headers(response):
        # Browser protections: no sniffing, no framing, no inline scripts (XSS).
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; script-src 'none'; style-src 'self'; "
            "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
        )
        if current_user.is_authenticated:
            # Don't cache private pages on shared computers.
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.errorhandler(403)
    def forbidden(error):
        # Log denied access, but show the user only a generic message.
        try:
            audit('ACCESS_DENIED', current_user.id if current_user.is_authenticated else None,
                  target=request.path, outcome='rejected')
        except Exception:
            app.logger.exception('Could not audit an access denial')
        return render_template('error.html', title='Access denied', message='Access denied.'), 403

    @app.errorhandler(404)
    def not_found(error):
        return render_template('error.html', title='Not found', message='Page not found.'), 404

    @app.errorhandler(500)
    def server_error(error):
        # Undo half-done writes and hide the stack trace from the user.
        try:
            get_db().rollback()
        except Exception:
            pass
        return render_template('error.html', title='Error', message='A server error occurred.'), 500

    from .routes import web
    app.register_blueprint(web)

    @app.cli.command('init-db')
    def init_db_command():
        init_schema()
        click.echo('Database initialized (existing data preserved).')

    @app.cli.command('seed')
    def seed_command():
        if app.config['GALLERY_ENV'] == 'production':
            raise click.ClickException('seed is disabled when GALLERY_ENV=production.')
        db = get_db()
        db.executescript((ROOT / 'database/seed.sql').read_text(encoding='utf-8'))
        with db:
            for role in ('guest', 'employee', 'admin'):
                username = role + '11'
                if db.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone():
                    continue
                # Demo passwords are random and stored outside the code.
                password = app.config.get('SEED_' + role.upper() + '_PASSWORD', '')
                if not (12 <= len(password) <= 128):
                    raise click.ClickException('Run tools/setup_local.py before seeding.')
                person_id = {'guest': 1, 'employee': 2, 'admin': None}[role]
                if person_id and db.execute('SELECT id FROM users WHERE person_id = ?', (person_id,)).fetchone():
                    person_id = None
                # scrypt: slow, salted hash. Plain passwords are never stored.
                db.execute(
                    'INSERT INTO users (username, password_hash, role, person_id) VALUES (?, ?, ?, ?)',
                    (username, generate_password_hash(password, method='scrypt'), role, person_id),
                )
            for name, person_id in [('guest11', 1), ('employee11', 2)]:
                if not db.execute('SELECT id FROM users WHERE person_id = ?', (person_id,)).fetchone():
                    db.execute('UPDATE users SET person_id = ? WHERE username = ? AND person_id IS NULL',
                               (person_id, name))
        click.echo('Demo accounts and rooms are ready.')

    @app.cli.command('create-admin')
    @click.argument('username')
    def create_admin_command(username):
        # Real admin for release. Password is typed (hidden)
        username = username.strip().lower()
        if not re.fullmatch(r'[a-z0-9_]{1,40}', username) or username in DEMO_USERNAMES:
            raise click.ClickException('Invalid username (demo names are not allowed).')
        password = click.prompt('Password', hide_input=True, confirmation_prompt=True)
        if not 12 <= len(password) <= 128:
            raise click.ClickException('Password must be 12-128 characters.')
        db = get_db()
        if db.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone():
            raise click.ClickException('That username already exists.')
        with db:
            db.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (username, generate_password_hash(password, method='scrypt')),
            )
            audit('ADMIN_USER_CREATE', target=username, commit=False)
        click.echo(f'Admin {username} created.')

    @app.cli.command('disable-demo-accounts')
    def disable_demo_accounts_command():
        # Turn off the seeded demo logins before release.
        db = get_db()
        others = db.execute(
            'SELECT COUNT(*) FROM users WHERE role = ? AND is_active = 1 AND username NOT IN (?, ?, ?)',
            ('admin', *DEMO_USERNAMES),
        ).fetchone()[0]
        # a real admin must exist first.
        if others == 0:
            raise click.ClickException('Run "create-admin <name>" first; no other active admin exists.')
        with db:
            # Disable + bump session version so open sessions die too.
            cursor = db.execute(
                'UPDATE users SET is_active = 0, session_version = session_version + 1 '
                'WHERE username IN (?, ?, ?) AND is_active = 1',
                DEMO_USERNAMES,
            )
            audit('DEMO_ACCOUNTS_DISABLED', target=f'count:{cursor.rowcount}', commit=False)
        click.echo(f'Disabled {cursor.rowcount} demo account(s).')

    return app
