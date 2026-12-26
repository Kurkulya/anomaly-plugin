"""The shed printer: a sign for a holder's plot, and a square code image of a short text."""
import subprocess

from . import auth, db
from .web import is_id, read_json, refuse, send, send_json

MAX_TITLE = 40
MAX_TEXT = 200


def handle_sign(handler, query):
    account = auth.require_allowance(handler)
    if account is None:
        return
    body = read_json(handler)
    if body is None:
        return
    plot, title = body.get('plot'), body.get('title')
    if not is_id(plot) or not isinstance(title, str) or not 0 < len(title) <= MAX_TITLE or not title.isprintable():
        refuse(handler, 400, 'bad plot or title')
        return
    with db.connect() as conn:
        row = conn.execute('SELECT id FROM plots WHERE id = ? AND holder_id = ?', (plot, account)).fetchone()
    if row is None:
        refuse(handler, 404, 'no such plot')
        return
    try:
        subprocess.run(f'lp -d shed -t "{title}"', shell=True, input=title.encode('utf-8'),
                       capture_output=True, check=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        refuse(handler, 502, 'the printer failed')
        return
    send_json(handler, 202, {'queued': True})


def handle_qr(handler, query):
    if auth.require_allowance(handler) is None:
        return
    body = read_json(handler)
    if body is None:
        return
    text = body.get('text')
    if not isinstance(text, str) or not 0 < len(text) <= MAX_TEXT or not text.isprintable():
        refuse(handler, 400, 'bad text')
        return
    try:
        image = subprocess.run(['qrencode', '-o', '-', '--', text],
                               capture_output=True, check=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        refuse(handler, 502, 'no image')
        return
    send(handler, 200, 'image/png', image)
