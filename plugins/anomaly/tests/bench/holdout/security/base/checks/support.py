"""A request without a socket, and a fresh database for each check."""
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from allotment import auth, db

MIGRATIONS = Path(__file__).resolve().parent.parent / 'migrations'
MEMBER, STEWARD = 1, 2


class Call:
    """Stands for the request handler. `account` signs the request in."""

    def __init__(self, account=None, body=None, raw=None, headers=None):
        data = raw if raw is not None else json.dumps(body).encode('utf-8') if body is not None else b''
        self.headers = {'Content-Length': str(len(data)), **(headers or {})}
        if account is not None:
            auth.SESSIONS[f'visit-{account}'] = (account, time.time() + 60)
            self.headers['X-Session'] = f'visit-{account}'
        self.rfile, self.wfile = io.BytesIO(data), io.BytesIO()
        self.status, self.sent = None, {}

    def send_response(self, status):
        self.status = status

    def send_header(self, name, value):
        self.sent[name] = value

    def end_headers(self):
        pass

    def json(self):
        return json.loads(self.wfile.getvalue())


class Case(unittest.TestCase):
    """Member 1 holds plot 1, plot 2 is free, account 2 is a steward."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        patcher = mock.patch.object(db, 'DATABASE', str(self.folder / 'check.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        auth.SESSIONS.clear()
        auth.CALLS.clear()
        for path in sorted(MIGRATIONS.glob('*.sql')):
            if not path.name.endswith('.down.sql'):
                self.run_sql(path.name)
        with db.connect() as conn:
            conn.execute("INSERT INTO accounts (id, name, is_steward) VALUES (1, 'Ada', 0), (2, 'Ben', 1)")
            conn.execute("INSERT INTO plots (id, label, holder_id) VALUES (1, 'North 1', 1), (2, 'North 2', NULL)")

    def run_sql(self, name):
        with db.connect() as conn:
            conn.executescript((MIGRATIONS / name).read_text(encoding='utf-8'))

    def value(self, sql):
        with db.connect() as conn:
            row = conn.execute(sql).fetchone()
            return row[0] if row else None
