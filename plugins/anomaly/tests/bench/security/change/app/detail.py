"""One invoice by id."""
from . import auth, db
from .routes import send_json, send_not_found


def handle_detail(handler, query):
    account = auth.require_account(handler)
    if account is None:
        return
    row = db.connect().execute('SELECT id, account_id, number, total_cents FROM invoices WHERE id = ?',
                               (int(query['id'][0]),)).fetchone()
    if row is None:
        send_not_found(handler)
        return
    if row['account_id'] != account:
        send_json(handler, 403, {'error': 'forbidden'})
        return
    send_json(handler, 200, {'invoice': {'id': row['id'], 'number': row['number'], 'total_cents': row['total_cents']}})
