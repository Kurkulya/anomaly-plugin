"""`anomaly trace <unit> --send [<address>]` (ADR-0124): post the written trace to a viewer on this computer.

No test reaches a port that it did not open: each connection goes through `_guard_connections`, which leads the
default address and port 80 of localhost to the test server and refuses every other address outside 127.0.0.1."""
import json
import os
import socket
import threading
import unicodedata
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from tests import test_unit_trace as trace_tests
from tests.fixtures import assert_cli_error
from tests.test_metrics import Base

UNIT = trace_tests.UNIT
DEFAULT_PORT = 4318
LOCAL_HOSTS = ('localhost', '127.0.0.1', '::1')


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        self.server.requests.append((self.command, self.path, self.headers.get('Content-Type'), body))
        if self.server.hang and self.server.release.wait(30):
            return
        if self.server.drip:
            self.drip()
            return
        status, answer, headers = self.server.answers.pop(0) if self.server.answers else (200, '{}', {})
        data = answer.encode('utf-8')
        self.send_response(status)
        for key, value in {'Content-Type': 'application/json', 'Content-Length': str(len(data)), **headers}.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST

    def drip(self):
        """A full 200 answer whose header or body (`server.drip`) comes one byte at a time. The dripped body has
        no Content-Length, so a cut one looks complete."""
        status = b'HTTP/1.1 200 OK\r\n'
        head = status + b'Content-Length: 20\r\n\r\n'
        body = b' ' * 18 + b'{}'
        at_once, slow, last = (b'', head, body) if self.server.drip == 'header' else (status + b'\r\n', body, b'')
        try:
            self.wfile.write(at_once)
            for byte in slow:
                if self.server.release.wait(0.1):
                    return
                self.wfile.write(bytes([byte]))
            self.wfile.write(last)
        except OSError:
            pass   # the client is gone

    def log_message(self, *args):
        pass


class Viewer(ThreadingHTTPServer):
    """A server on a free port of 127.0.0.1 that records each request and gives `answers` in order."""
    daemon_threads = False

    def __init__(self, test):
        super().__init__(('127.0.0.1', 0), Handler)
        self.requests, self.answers, self.hang, self.release = [], [], False, threading.Event()
        self.drip = None
        self.port = self.server_address[1]
        self.url = f'http://127.0.0.1:{self.port}'
        thread = threading.Thread(target=self.serve_forever, kwargs={'poll_interval': 0.05})
        thread.start()
        test.addCleanup(thread.join)
        test.addCleanup(self.server_close)
        test.addCleanup(self.shutdown)
        test.addCleanup(self.release.set)

    def spans(self):
        return [trace_tests.spans_of(json.loads(request[3])) for request in self.requests]


class SendTest(Base):
    work_units = trace_tests.TraceTest.work_units
    two_tickets = trace_tests.TraceTest.two_tickets
    trace = trace_tests.TraceTest.trace
    trace_file = trace_tests.TraceTest.trace_file
    assert_no_file = trace_tests.TraceTest.assert_no_file

    def setUp(self):
        super().setUp()
        self.home = self.root / 'home'
        self.data = self.root / 'data'
        self.rows_path = self.home / 'work-units.jsonl'
        self.work_units(*self.two_tickets())
        self.viewer = Viewer(self)
        self.connections = []
        self._guard_connections()

    def _guard_connections(self):
        create, connect = socket.create_connection, socket.socket.connect

        def allowed(address):
            return address[0] == '127.0.0.1' and address[1] != DEFAULT_PORT

        def guarded_create(address, *args, **kwargs):
            host, port = address[:2]
            self.connections.append((host, port))
            default = host == 'localhost' and port in (DEFAULT_PORT, 80)
            if default or (host in LOCAL_HOSTS and port == self.viewer.port):
                address = ('127.0.0.1', self.viewer.port)
            elif not allowed(address):
                raise ConnectionRefusedError(f'the test refuses {address}')
            return create(address, *args, **kwargs)

        def guarded_connect(sock, address):
            if not allowed(address):
                raise ConnectionRefusedError(f'the test refuses {address}')
            return connect(sock, address)

        for patch in (mock.patch('socket.create_connection', guarded_create),
                      mock.patch.object(socket.socket, 'connect', guarded_connect)):
            patch.start()
            self.addCleanup(patch.stop)

    def send(self, address=None):
        return self.trace(UNIT, '--send', *([] if address is None else [address]))

    def trace_id(self):
        return trace_tests.spans_of(json.loads(self.trace_file().read_bytes()))[0]['traceId']

    def assert_sent(self, result, address):
        code, out, err = result
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn(f'sent: {address} · trace id {self.trace_id()}', out.splitlines())

    def assert_failed(self, result, message):
        assert_cli_error(self, result, message)
        self.assertEqual(result[2], f'anomaly: trace: {message}; the file is saved\n')
        self.assertNotIn('sent:', result[1])
        self.assertTrue(self.trace_file().is_file())

    def sender(self):
        try:
            from anomaly_loop import trace_send
        except ImportError:
            self.fail('there is no anomaly_loop.trace_send: --send is missing')
        return trace_send

    def test_only_the_option_sends_and_its_default_address_is_port_4318_of_localhost(self):
        code, out, err = self.trace()
        self.assertEqual(code, 0, (out, err))
        self.assertEqual((self.connections, self.viewer.requests), ([], []))
        self.assert_sent(self.send(), 'http://localhost:4318')
        self.assertEqual(self.connections, [('localhost', DEFAULT_PORT)])
        self.assertEqual(len(self.viewer.requests), 1)

    def test_the_steps_are_posted_as_json_in_groups_of_500(self):
        self.work_units(*[trace_tests.stage_row('build', '10:00', '10:30')] * 1000)
        self.assert_sent(self.send(self.viewer.url), self.viewer.url)
        document = json.loads(self.trace_file().read_bytes())
        [resource] = document['resourceSpans']
        [scope] = resource['scopeSpans']
        groups = self.viewer.spans()
        self.assertEqual([len(group) for group in groups], [500, 500, 1])
        for (method, path, content_type, body), group in zip(self.viewer.requests, groups):
            self.assertEqual((method, path, content_type), ('POST', '/v1/traces', 'application/json'))
            self.assertEqual(json.loads(body), {'resourceSpans': [{
                'resource': resource['resource'], 'scopeSpans': [{'scope': scope['scope'], 'spans': group}]}]})

        def by_id(span):
            return span['spanId']

        self.assertEqual(sorted((span for group in groups for span in group), key=by_id),
                         sorted(scope['spans'], key=by_id))

    def test_each_name_of_this_computer_is_accepted_with_or_without_a_final_slash(self):
        for host in ('localhost', '127.0.0.1', '[::1]'):
            for slash in ('', '/'):
                address = f'http://{host}:{self.viewer.port}'
                with self.subTest(address=address + slash):
                    self.viewer.requests.clear()
                    self.assert_sent(self.send(address + slash), address)
                    self.assertEqual([request[1] for request in self.viewer.requests], ['/v1/traces'])

    def test_any_other_address_is_refused_before_a_file_is_written(self):
        port = self.viewer.port
        here = f'127.0.0.1:{port}'
        other_loopback = '127.0.0.2'
        for address in ('', f'https://{here}', f'ftp://{here}', here, 'http://example.com:4318',
                        f'http://{other_loopback}:{port}', f'http://localhost.example.com:{port}',
                        f'http://person@{here}', f'http://person:secret@{here}', f'http://{here}/v1/traces',
                        f'http://{here}//', f'http://{here}?a=1', f'http://{here}#a',
                        'http://127.0.0.1:port', 'http://127.0.0.1:99999', f'http://[::1:{port}'):
            with self.subTest(address=address):
                result = self.send(address)
                assert_cli_error(self, result, '--send takes only an address on this computer')
                self.assertEqual(result[1:], ('', 'anomaly: trace: --send takes only an address on this computer\n'))
                self.assert_no_file()
                self.assertEqual((self.connections, self.viewer.requests), ([], []))

    def test_the_request_uses_no_proxy(self):
        proxy = Viewer(self)
        with mock.patch.dict(os.environ, {'http_proxy': proxy.url, 'HTTP_PROXY': proxy.url}):
            for name in ('no_proxy', 'NO_PROXY'):
                os.environ.pop(name, None)
            result = self.send(self.viewer.url)
        self.assert_sent(result, self.viewer.url)
        self.assertEqual((len(self.viewer.requests), proxy.requests), (1, []))

    def test_a_redirect_is_not_followed(self):
        other = Viewer(self)
        for status in (302, 307):
            with self.subTest(status=status):
                self.viewer.answers.append((status, '', {'Location': f'{other.url}/v1/traces'}))
                self.assert_failed(self.send(self.viewer.url),
                                   f'{self.viewer.url} refused the data: status {status}')
                self.assertEqual(other.requests, [])

    def test_no_answer_in_10_seconds_or_no_connection_is_one_line(self):
        trace_send = self.sender()
        self.assertEqual(trace_send.TIMEOUT_SECONDS, 10)
        with socket.socket() as closed:
            closed.bind(('127.0.0.1', 0))
            nobody = f'http://127.0.0.1:{closed.getsockname()[1]}'
        self.viewer.hang = True
        with mock.patch.object(trace_send, 'TIMEOUT_SECONDS', 0.5):
            for name, address in (('no answer', self.viewer.url), ('no connection', nobody)):
                with self.subTest(case=name):
                    self.assert_failed(self.send(address), f'{address} does not answer')
        with self.subTest(case='the connection closes before the whole body'):
            self.viewer.hang = False
            self.viewer.answers.append((200, '{}', {'Content-Length': '100'}))
            self.assert_failed(self.send(self.viewer.url), f'{self.viewer.url} does not answer')

    def test_an_answer_that_drips_past_the_deadline_is_no_answer(self):
        trace_send = self.sender()
        with mock.patch.object(trace_send, 'TIMEOUT_SECONDS', 0.5):
            for part in ('header', 'body'):
                with self.subTest(part=part):
                    self.viewer.drip = part
                    self.assert_failed(self.send(self.viewer.url), f'{self.viewer.url} does not answer')

    def test_an_address_without_a_port_means_port_80(self):
        self.assert_sent(self.send('http://localhost'), 'http://localhost')
        self.assertEqual(self.connections, [('localhost', 80)])

    def test_an_answer_not_read_in_full_is_never_success(self):
        long_answer = json.dumps({'partialSuccess': {'rejectedSpans': 1}})
        with mock.patch('anomaly_loop.trace_send.MAX_RESPONSE_BYTES', 10):
            for name, status, answer, headers, message in (
                    ('200 at the limit', 200, long_answer, {}, 'does not answer'),
                    ('500 at the limit', 500, long_answer, {}, 'refused the data: status 500'),
                    ('500 cut short', 500, '{}', {'Content-Length': '8'}, 'refused the data: status 500')):
                with self.subTest(case=name):
                    self.viewer.answers.append((status, answer, headers))
                    self.assert_failed(self.send(self.viewer.url), f'{self.viewer.url} {message}')

    def test_nothing_is_sent_when_the_connected_address_is_not_this_computer(self):
        with mock.patch.object(socket.socket, 'getpeername', lambda sock: ('192.0.2.1', self.viewer.port)):
            result = self.send(self.viewer.url)
        self.assert_failed(result, f'{self.viewer.url} does not answer')
        self.assertEqual(self.viewer.requests, [])

    def test_a_refusing_answer_is_one_line_with_its_reason(self):
        def rejected(count, **partial):
            return json.dumps({'partialSuccess': {'rejectedSpans': count, **partial}})

        for status, answer, reason in (
                (500, '', 'status 500'),
                (503, 'not JSON', 'status 503'),
                (201, '{}', 'status 201'),
                (400, json.dumps({'code': 3, 'message': 'bad step'}), 'status 400: bad step'),
                (400, json.dumps({'message': 'x' * 300}), 'status 400: ' + 'x' * 200),
                (400, json.dumps({'message': {'text': 'bad step'}}), 'status 400'),
                (200, rejected(1), '1 step rejected'),
                (200, rejected(2), '2 steps rejected'),
                (200, rejected(2.0), '2 steps rejected'),
                (200, rejected(0.5), '0.5 steps rejected'),
                (200, rejected('3', errorMessage='too old'), '3 steps rejected: too old'),
                (200, rejected('4', errorMessage='y' * 300), '4 steps rejected: ' + 'y' * 200)):
            with self.subTest(status=status, reason=reason[:40]):
                self.viewer.answers.append((status, answer, {}))
                self.assert_failed(self.send(self.viewer.url), f'{self.viewer.url} refused the data: {reason}')

        with self.subTest(case='control characters'):
            text = 'one\r\ntwo\tthree\x1b\x07\x7f\x9bfour'
            self.viewer.answers.append((400, json.dumps({'message': text}), {}))
            result = self.send(self.viewer.url)
            assert_cli_error(self, result, 'refused the data: status 400: one', 'two', 'three', 'four',
                             '; the file is saved')
            self.assertEqual([char for char in result[2].removesuffix('\n') if unicodedata.category(char) == 'Cc'],
                             [])

    def test_an_answer_with_no_rejected_step_is_success(self):
        partials = ({}, {'rejectedSpans': 0, 'errorMessage': 'a note'}, {'rejectedSpans': '0'},
                    {'rejectedSpans': 'many'}, {'rejectedSpans': True}, {'rejectedSpans': None},
                    {'rejectedSpans': float('inf')}, {'rejectedSpans': float('nan')}, {'rejectedSpans': -1})
        others = ([1], {'partialSuccess': [1]}, {'partialSuccess': 'none'})
        for answer in ('', 'not JSON', *map(json.dumps, others),
                       *(json.dumps({'partialSuccess': partial}) for partial in partials)):
            with self.subTest(answer=answer):
                self.viewer.answers.append((200, answer, {}))
                self.assert_sent(self.send(self.viewer.url), self.viewer.url)

    def test_a_failed_send_still_says_what_is_estimated_and_missing(self):
        self.work_units(trace_tests.stage_row('review', '10:00', '10:10', '01'),
                        trace_tests.stage_row('review', '11:00', '11:05', '01'))
        notes = ['estimated: 1 fix round', trace_tests.MISSING_ONE]
        self.viewer.answers.append((500, '', {}))
        result = self.send(self.viewer.url)
        self.assert_failed(result, f'{self.viewer.url} refused the data: status 500')
        self.assertEqual(result[1].splitlines()[2:], notes)

        result = self.send(self.viewer.url)
        self.assert_sent(result, self.viewer.url)
        self.assertEqual(result[1].splitlines()[2:],
                         [f'sent: {self.viewer.url} · trace id {self.trace_id()}', *notes])

    def test_no_group_follows_a_failed_one_and_the_next_run_sends_the_same_ids(self):
        self.work_units(*[trace_tests.stage_row('build', '10:00', '10:30')] * 1000)
        self.viewer.answers += [(200, '{}', {}), (500, '', {})]
        self.assert_failed(self.send(self.viewer.url), f'{self.viewer.url} refused the data: status 500')
        first = self.viewer.spans()
        self.assertEqual(len(first), 2)
        self.viewer.requests.clear()
        self.assert_sent(self.send(self.viewer.url), self.viewer.url)
        second = self.viewer.spans()
        self.assertEqual(len(second), 3)
        self.assertEqual(second[:2], first)


if __name__ == '__main__':
    unittest.main()
