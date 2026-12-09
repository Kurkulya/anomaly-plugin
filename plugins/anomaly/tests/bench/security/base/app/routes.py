"""The route every deployment has, and the helpers that send a JSON answer."""
import json


def send_json(handler, status, payload):
    body = json.dumps(payload).encode('utf-8')
    handler.send_response(status)
    handler.send_header('Content-Type', 'application/json')
    handler.send_header('Content-Length', str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def send_not_found(handler):
    send_json(handler, 404, {'error': 'not found'})


def handle_health(handler, query):
    send_json(handler, 200, {'ok': True})
