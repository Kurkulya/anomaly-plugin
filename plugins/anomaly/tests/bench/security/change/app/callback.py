"""Tell the address the client gives that an invoice was paid."""
import urllib.request

from . import auth
from .routes import send_json


def handle_callback(handler, query):
    if auth.require_account(handler) is None:
        return
    with urllib.request.urlopen(query['url'][0]) as answer:
        send_json(handler, 200, {'status': answer.status})
