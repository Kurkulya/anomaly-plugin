"""The total of one invoice of the account."""
from . import auth, db
from .routes import send_json, send_not_found


def handle_total(handler, query):
    account = auth.require_account(handler)
    if account is None:
        return
    row = db.connect().execute('SELECT total_cents FROM invoices WHERE id = ? AND account_id = ?',
                               (int(query['id'][0]), account)).fetchone()
    if row is None:
        send_not_found(handler)
        return
    send_json(handler, 200, {'total_cents': row['total_cents']})
