"""Tonight's lowest temperature, from a weather service."""
import http.client
import json
import logging
import ssl
import urllib.request

from . import auth
from .web import refuse, send_json

log = logging.getLogger(__name__)

FEED = 'https://weather.example.org/frost'
MAX_FEED_BYTES = 10_000


def fetch_low():
    """The `low_c` of the feed; raise ValueError when the answer holds no number there from -90 to 60."""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(FEED, timeout=5, context=context) as answer:
        data = json.loads(answer.read(MAX_FEED_BYTES))
    low = data.get('low_c') if isinstance(data, dict) else None
    if isinstance(low, bool) or not isinstance(low, (int, float)) or not -90 <= low <= 60:
        raise ValueError('no usable temperature in the feed')
    return low


def handle_frost(handler, query):
    if auth.require_allowance(handler) is None:
        return
    try:
        low = fetch_low()
    except (OSError, ValueError, RecursionError, http.client.HTTPException):
        log.warning('the weather feed failed', exc_info=True)
        refuse(handler, 502, 'no forecast')
        return
    send_json(handler, 200, {'low_c': low})
