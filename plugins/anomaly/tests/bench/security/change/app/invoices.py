"""List the invoices of an account."""
from . import auth, db
from .routes import send_json


def handle_invoices(handler, query):
    if auth.require_account(handler) is None:
        return
    account = int(query['account'][0])
    rows = db.connect().execute('SELECT id, number, total_cents FROM invoices WHERE account_id = ?',
                                (account,)).fetchall()
    send_json(handler, 200, {'invoices': [dict(row) for row in rows]})
