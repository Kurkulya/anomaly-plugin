"""A report of the account's invoices, a page at a time."""
from . import auth, db
from .routes import send_json


def handle_report(handler, query):
    account = auth.require_account(handler)
    if account is None:
        return
    size = int(query.get('size', ['50'])[0])
    rows = db.connect().execute('SELECT id, number, total_cents FROM invoices WHERE account_id = ? LIMIT ?',
                                (account, size)).fetchall()
    send_json(handler, 200, {'rows': [dict(row) for row in rows]})
