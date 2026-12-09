"""Copy an invoice of the account into a new open invoice."""
from . import auth, db
from .routes import send_json, send_not_found


def handle_duplicate(handler, query):
    account = auth.require_account(handler)
    if account is None:
        return
    conn = db.connect()
    invoice = db.find_invoice(conn, account, int(query['id'][0]))
    if invoice is None:
        send_not_found(handler)
        return
    conn.execute('INSERT INTO invoices (number, customer, customer_email, total_cents) VALUES (?, ?, ?, ?)',
                 (invoice['number'] + '-copy', invoice['customer'], invoice['customer_email'],
                  invoice['total_cents']))
    conn.commit()
    send_json(handler, 201, {'ok': True})
