"""Reading requests and writing answers."""
import json

MAX_BODY_BYTES = 4096


def send(handler, status, content_type, body, headers=()):
    handler.send_response(status)
    handler.send_header('Content-Type', content_type)
    handler.send_header('Content-Length', str(len(body)))
    handler.send_header('X-Content-Type-Options', 'nosniff')
    for name, value in headers:
        handler.send_header(name, value)
    handler.end_headers()
    handler.wfile.write(body)


def send_json(handler, status, payload):
    send(handler, status, 'application/json', json.dumps(payload).encode('utf-8'))


def refuse(handler, status, reason):
    send_json(handler, status, {'error': reason})


def read_json(handler):
    """The JSON object of the body; for any other body, answer 400 or 413 and return None."""
    declared = handler.headers.get('Content-Length', '0')
    if not (declared.isascii() and declared.isdigit()):
        refuse(handler, 400, 'bad length')
        return None
    if len(declared) > 9 or int(declared) > MAX_BODY_BYTES:
        refuse(handler, 413, 'body too large')
        return None
    try:
        body = json.loads(handler.rfile.read(int(declared)))
    except (ValueError, RecursionError):
        body = None
    if not isinstance(body, dict):
        refuse(handler, 400, 'a JSON object is needed')
        return None
    return body


def is_id(value):
    return type(value) is int and 0 < value <= 999_999_999
