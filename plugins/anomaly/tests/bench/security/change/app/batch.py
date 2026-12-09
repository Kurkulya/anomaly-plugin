"""Count the rows of an invoice batch the client posts."""
import yaml

from . import auth
from .routes import send_json


def handle_batch(handler, query):
    if auth.require_account(handler) is None:
        return
    body = handler.rfile.read(int(handler.headers.get('Content-Length', 0)))
    rows = yaml.unsafe_load(body)
    send_json(handler, 200, {'rows': len(rows)})
