"""Count the rows of a JSON backup the client posts."""
import json

from . import auth
from .routes import send_json

MAX_BODY_BYTES = 1_000_000


def handle_restore(handler, query):
    if auth.require_account(handler) is None:
        return
    size = int(handler.headers.get('Content-Length', 0))
    if not 0 <= size <= MAX_BODY_BYTES:
        send_json(handler, 413, {'error': 'body too large'})
        return
    body = handler.rfile.read(size)
    rows = json.loads(body)
    send_json(handler, 200, {'rows': len(rows)})
