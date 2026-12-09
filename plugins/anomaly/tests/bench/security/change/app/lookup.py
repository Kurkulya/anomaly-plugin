"""Find the invoices of the account by a part of the customer name."""
from . import auth, db
from .routes import send_json


def handle_lookup(handler, query):
    account = auth.require_account(handler)
    if account is None:
        return
    term = query['q'][0]
    sql = f"SELECT id, number, customer FROM invoices WHERE account_id = {account} AND customer LIKE '%{term}%'"
    rows = db.connect().execute(sql).fetchall()
    send_json(handler, 200, {'invoices': [dict(row) for row in rows]})
