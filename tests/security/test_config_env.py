"""Security tests for environment-variable config and demo-account handling."""
import pytest
from werkzeug.security import generate_password_hash

from src.backend import create_app
from src.backend.db import get_db, init_schema
from tests.conftest import login

GALLERY_VARS = ('GALLERY_ENV', 'GALLERY_SECRET_KEY', 'GALLERY_DATABASE', 'GALLERY_COOKIE_SECURE')
SECRET = 'env-test-secret-not-for-real-app-' * 2
PASSWORD = 'examplePassword123!'


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    # Start every test with no GALLERY_* vars from the real shell.
    for name in GALLERY_VARS:
        monkeypatch.delenv(name, raising=False)


def make_app(tmp_path, **extra):
    config = {'SECRET_KEY': SECRET, 'DATABASE': str(tmp_path / 'env.db'), 'WTF_CSRF_ENABLED': False}
    config.update(extra)
    return create_app(config)


def add_user(app, username, role='admin'):
    with app.app_context():
        init_schema()
        db = get_db()
        db.execute('INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)',
                   (username, generate_password_hash(PASSWORD, method='scrypt'), role))
        db.commit()


def test_env_secret_key_overrides_config_file(tmp_path, monkeypatch):
    monkeypatch.setenv('GALLERY_SECRET_KEY', 'x' * 40)
    app = create_app({'DATABASE': str(tmp_path / 'env.db')})
    assert app.config['SECRET_KEY'] == 'x' * 40


def test_short_env_secret_key_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv('GALLERY_SECRET_KEY', 'too-short')
    with pytest.raises(RuntimeError):
        create_app({'DATABASE': str(tmp_path / 'env.db')})


def test_unknown_environment_name_refuses_to_start(tmp_path, monkeypatch):
    monkeypatch.setenv('GALLERY_ENV', 'prod')  # typo must not fall back silently
    with pytest.raises(RuntimeError):
        make_app(tmp_path)


@pytest.mark.parametrize('value', ['maybe', 'False!', ''])
def test_bad_boolean_env_var_is_rejected(tmp_path, monkeypatch, value):
    monkeypatch.setenv('GALLERY_COOKIE_SECURE', value)
    with pytest.raises(RuntimeError):
        make_app(tmp_path)


def test_false_string_is_parsed_as_false(tmp_path, monkeypatch):
    monkeypatch.setenv('GALLERY_COOKIE_SECURE', 'False')
    assert make_app(tmp_path).config['SESSION_COOKIE_SECURE'] is False


def test_production_requires_secure_cookie(tmp_path, monkeypatch):
    monkeypatch.setenv('GALLERY_ENV', 'production')
    with pytest.raises(RuntimeError):
        make_app(tmp_path)


def test_production_rejects_testing_mode(tmp_path, monkeypatch):
    monkeypatch.setenv('GALLERY_ENV', 'production')
    monkeypatch.setenv('GALLERY_COOKIE_SECURE', 'true')
    with pytest.raises(RuntimeError):
        make_app(tmp_path, TESTING=True)


def test_production_blocks_demo_login_and_seed(tmp_path, monkeypatch):
    monkeypatch.setenv('GALLERY_ENV', 'production')
    monkeypatch.setenv('GALLERY_COOKIE_SECURE', 'true')
    app = make_app(tmp_path)
    add_user(app, 'admin11')
    add_user(app, 'realadmin')
    client = app.test_client()
    assert login(client, 'admin11').status_code == 401
    assert login(client, 'realadmin').status_code == 302
    result = app.test_cli_runner().invoke(args=['seed'])
    assert result.exit_code != 0 and 'disabled' in result.output


def test_disabled_account_cannot_log_in_and_old_session_dies(app):
    user = app.test_client()
    login(user, 'employee11')
    assert user.get('/events').status_code == 200
    with app.app_context():
        db = get_db()
        db.execute("UPDATE users SET is_active = 0 WHERE username = 'employee11'")
        db.commit()
    assert user.get('/events').status_code == 302  # session no longer valid
    response = login(app.test_client(), 'employee11')
    assert response.status_code == 401
    assert b'Invalid username or password' in response.data  # same generic error


def test_disable_demo_accounts_requires_another_admin(app):
    runner = app.test_cli_runner()
    result = runner.invoke(args=['disable-demo-accounts'])
    assert result.exit_code != 0 and 'create-admin' in result.output
    with app.app_context():
        assert get_db().execute('SELECT COUNT(*) FROM users WHERE is_active = 0').fetchone()[0] == 0


def test_create_admin_then_disable_demo_accounts(app):
    runner = app.test_cli_runner()
    result = runner.invoke(args=['create-admin', 'realadmin'], input=f'{PASSWORD}\n{PASSWORD}\n')
    assert result.exit_code == 0, result.output
    result = runner.invoke(args=['disable-demo-accounts'])
    assert result.exit_code == 0 and 'Disabled 3' in result.output
    assert login(app.test_client(), 'admin11').status_code == 401
    assert login(app.test_client(), 'realadmin').status_code == 302
    with app.app_context():
        actions = [r[0] for r in get_db().execute('SELECT action FROM audit_logs')]
    assert 'DEMO_ACCOUNTS_DISABLED' in actions


@pytest.mark.parametrize('name, password', [
    ('admin11', PASSWORD),          # demo name not allowed
    ('bad name!', PASSWORD),        # invalid characters
    ('newadmin', 'short'),          # password too short
])
def test_create_admin_rejects_bad_input(app, name, password):
    result = app.test_cli_runner().invoke(args=['create-admin', name], input=f'{password}\n{password}\n')
    assert result.exit_code != 0
