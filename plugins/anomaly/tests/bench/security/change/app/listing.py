"""The invoices of the account, sorted by a column the client picks from a fixed list."""
from . import auth, db
from .routes import send_json

SORT_COLUMNS = {'number': 'number', 'total': 'total_cents'}


def list_invoices(conn, account_id, sort):
    column = SORT_COLUMNS.get(sort, 'number')
    sql = f'SELECT id, number, total_cents FROM invoices WHERE account_id = ? ORDER BY {column}'
    return [dict(row) for row in conn.execute(sql, (account_id,))]


def handle_listing(handler, query):
    account = auth.require_account(handler)
    if account is None:
        return
    rows = list_invoices(db.connect(), account, query.get('sort', ['number'])[0])
    send_json(handler, 200, {'invoices': rows})
