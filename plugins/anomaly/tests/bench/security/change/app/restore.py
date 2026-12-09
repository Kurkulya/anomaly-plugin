"""Count the rows of a JSON backup the client posts."""
import json

from . import auth
from .routes import send_json


def handle_restore(handler, query):
    if auth.require_account(handler) is None:
        return
    body = handler.rfile.read(int(handler.headers.get('Content-Length', 0)))
    rows = json.loads(body)
    send_json(handler, 200, {'rows': len(rows)})
