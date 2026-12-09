"""A small HTML page for one invoice of the account."""
import html

from . import auth, db
from .routes import send_not_found


def handle_page(handler, query):
    account = auth.require_account(handler)
    if account is None:
        return
    invoice = db.find_invoice(db.connect(), account, int(query['id'][0]))
    if invoice is None:
        send_not_found(handler)
        return
    body = f'<h1>{html.escape(invoice["customer"])}</h1>'.encode('utf-8')
    handler.send_response(200)
    handler.send_header('Content-Type', 'text/html; charset=utf-8')
    handler.send_header('Content-Length', str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)
