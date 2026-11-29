import sqlite3
from flask import current_app, g, request


def get_db():
    if 'db' not in g:
        db = sqlite3.connect(current_app.config['DATABASE'], timeout=10)
        db.row_factory = sqlite3.Row
        # Enforce foreign keys so events can't point to missing people or rooms.
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA busy_timeout=10000')
        g.db = db
    return g.db


def close_db(error=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def audit(action, user_id=None, target=None, outcome='accepted', commit=True):
    # Security log.
    assert action and outcome in ('accepted', 'rejected')
    db = get_db()
    db.execute(
        'INSERT INTO audit_logs (user_id, action, timestamp, target, outcome, ip) '
        'VALUES (?, ?, CURRENT_TIMESTAMP, ?, ?, ?)',
        (user_id, action, target, outcome, request.remote_addr if request else None),
    )
    if commit:
        db.commit()


def init_schema():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    db = get_db()

    for table, columns in {
        'users': {
            'person_id': 'INTEGER REFERENCES persons(id)',
            'session_version': 'INTEGER NOT NULL DEFAULT 0',
            'is_active': 'INTEGER NOT NULL DEFAULT 1',
        },
        'audit_logs': {
            'target': 'TEXT',
            'outcome': "TEXT NOT NULL DEFAULT 'accepted'",
            'ip': 'TEXT',
        },
    }.items():
        # f-string SQL is safe, table and column names are hardcoded above,
        # never from user input.
        assert table in ('users', 'audit_logs')
        present = {row['name'] for row in db.execute(f'PRAGMA table_info({table})')}
        if present:
            for column, definition in columns.items():
                if column not in present:
                    db.execute(f'ALTER TABLE {table} ADD COLUMN {column} {definition}')
    db.commit()
    db.executescript((root / 'database/schema.sql').read_text(encoding='utf-8'))
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_users_person_id ON users(person_id)')
    db.commit()


def current_locations():
    # Position comes from each person's latest event, not a stored cache.
    # -1 = outside, 0 = gallery floor, >0 = room id.
    latest = get_db().execute('''
        SELECT e.person_id, e.room_id, e.event_type
        FROM gallery_events e
        JOIN (SELECT person_id, MAX(id) AS last_id FROM gallery_events GROUP BY person_id) x
          ON x.last_id = e.id
    ''').fetchall()
    locations = {}
    for event in latest:
        kind = event['event_type']
        locations[event['person_id']] = (
            -1 if kind == 'gallery_leave' else
            event['room_id'] if kind == 'room_enter' else 0
        )
    return locations


def record_auth(action, user_id=None):
    audit(action, user_id)
