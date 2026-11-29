from flask_login import UserMixin

# Seeded demo accounts. Must be disabled before a real release.
DEMO_USERNAMES = ('guest11', 'employee11', 'admin11')


class User(UserMixin):
    def __init__(self, row):
        self.id = row['id']
        self.username = row['username']
        self.role = row['role']
        self.person_id = row['person_id']
        self.session_version = row['session_version']
        self._active = bool(row['is_active'])

    @property
    def is_active(self):
        # Flask-Login refuses to log in a user whose is_active is False.
        return self._active

    def get_id(self):
        # Session id includes a version number.
        # Bumping the version (logout, role change) kills all old sessions.
        assert isinstance(self.id, int) and isinstance(self.session_version, int)
        return f'{self.id}:{self.session_version}'
