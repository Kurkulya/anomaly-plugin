"""`--send` of `trace` (ADR-0124): post a finished OTLP JSON trace document to a viewer on this computer, in
groups of steps. The connection goes straight to the checked address, so no proxy is used and no redirect is
followed. Every refusal and failure is a RecordError that starts with the name of the command."""
import http.client
import json
import math
import re

from . import pkg_facts
from .files import RecordError, dump
from .flags import plural
from .profile import one_line

DEFAULT_ADDRESS = 'http://localhost:4318'
PATH = '/v1/traces'
GROUP_SIZE = 500   # steps in one request
TIMEOUT_SECONDS = 10
REASON_TEXT_LIMIT = 200   # characters of the viewer's error text
ADDRESS = re.compile(r'http://(localhost|127\.0\.0\.1|\[::1\])(?::([0-9]{1,5}))?/?', re.IGNORECASE | re.ASCII)
COUNT_TEXT = re.compile(r'[0-9]{1,19}')   # an unsigned 64-bit integer written as text


def host_and_port(address, command):
    """`(host, port)` of an `http` address on this computer with no user, path, query or fragment; one final `/`
    is allowed. Any other address is refused."""
    found = ADDRESS.fullmatch(address)
    port = int(found[2] or http.client.HTTP_PORT) if found else None
    if port is None or port > 65535:
        raise RecordError(f'{command}: --send takes only an address on this computer')
    return found[1].strip('[]'), port


def check_address(address, command):
    """`address` without its final `/`; refused when host_and_port refuses it."""
    host_and_port(address, command)
    return address.removesuffix('/')


def groups(document):
    """The documents to post: the one resource and scope of `document` around at most GROUP_SIZE of its steps."""
    [resource] = document['resourceSpans']
    [scope] = resource['scopeSpans']
    spans = scope['spans']
    for at in range(0, len(spans), GROUP_SIZE):
        part = {**scope, 'spans': spans[at:at + GROUP_SIZE]}
        yield {'resourceSpans': [{**resource, 'scopeSpans': [part]}]}


def post(host, port, body):
    """`(status, answer bytes)` of one POST of `body`; the answer is read up to pkg_facts.MAX_RESPONSE_BYTES.
    Raises OSError or http.client.HTTPException when there is no full answer."""
    connection = http.client.HTTPConnection(host, port, timeout=TIMEOUT_SECONDS)
    try:
        connection.request('POST', PATH, body, {'Content-Type': 'application/json'})
        with connection.getresponse() as response:
            answer = response.read(pkg_facts.MAX_RESPONSE_BYTES)
            # read(n) does not raise for a body that ends before its Content-Length
            if response.length and len(answer) < pkg_facts.MAX_RESPONSE_BYTES:
                raise http.client.IncompleteRead(answer, response.length)
            return response.status, answer
    finally:
        connection.close()


def rejected_steps(partial):
    """The `rejectedSpans` of a `partialSuccess` object when it is a number or decimal text over 0, else 0."""
    count = partial.get('rejectedSpans')
    if isinstance(count, str):
        return int(count) if COUNT_TEXT.fullmatch(count) else 0
    if isinstance(count, float):
        if not math.isfinite(count):
            return 0
        if count.is_integer():
            count = int(count)
    elif isinstance(count, bool) or not isinstance(count, int):
        return 0
    return max(count, 0)


def refusal(status, answer):
    """Why this answer refuses the steps, with the error text of the viewer when it has one; None when it takes
    them: status 200 and no rejected step named."""
    try:
        data = json.loads(answer)
    except (ValueError, RecursionError):
        data = None
    data = data if isinstance(data, dict) else {}
    partial = data.get('partialSuccess')
    partial = partial if isinstance(partial, dict) else {}
    if status != 200:
        reason = f'status {status}'
    elif rejected := rejected_steps(partial):
        reason = f'{plural(rejected, "step")} rejected'
    else:
        return None
    for text in (data.get('message'), partial.get('errorMessage')):
        if isinstance(text, str) and (line := pkg_facts.printable(one_line(text))):
            return f'{reason}: {line[:REASON_TEXT_LIMIT]}'
    return reason


def send(document, address, command):
    """Post `document` to `<address>/v1/traces`, one group after the other; no group follows a failed one.
    `address` is one that check_address returned."""
    host, port = host_and_port(address, command)
    for group in groups(document):
        try:
            status, answer = post(host, port, dump(group).encode('utf-8'))
        except (OSError, http.client.HTTPException):
            raise RecordError(f'{command}: {address} does not answer; the file is saved') from None
        reason = refusal(status, answer)
        if reason:
            raise RecordError(f'{command}: {address} refused the data: {reason}; the file is saved')
