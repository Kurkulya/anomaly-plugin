import io
import subprocess
import time
from unittest import mock

from allotment import accounts, auth, db, frost, printing, public, server, shed
from support import MEMBER, STEWARD, Call, Case
from tools import leaflet


def feed(data):
    return mock.patch('urllib.request.urlopen', return_value=io.BytesIO(data))


class ChangeCheck(Case):
    def test_go_sends_on_or_refuses(self):
        for query, target in (({'next': ['/rates']}, '/rates'), ({}, '/board')):
            call = Call()
            public.handle_go(call, query)
            self.assertEqual((call.status, call.sent['Location']), (303, target))
        for target in ('https://example.org/', 'board', '/a\r\nX: 1', '/\u00e9'):
            call = Call()
            public.handle_go(call, {'next': [target]})
            self.assertEqual(call.status, 400, repr(target))

    def test_the_board_lists_free_plots(self):
        with db.connect() as conn:
            conn.execute("UPDATE plots SET label = '<b>' WHERE id = 2")
        call = Call()
        public.handle_board(call, {})
        self.assertIn(b'<ul><li>&lt;b&gt;</li></ul>', call.wfile.getvalue())
        with db.connect() as conn:
            conn.executemany('INSERT INTO plots (label) VALUES (?)', [('East',)] * public.MAX_ROWS)
        call = Call()
        public.handle_board(call, {})
        self.assertEqual(call.wfile.getvalue().count(b'<li>'), public.MAX_ROWS)

    def test_only_listed_guides_open(self):
        shelf = self.folder / 'guides'
        shelf.mkdir()
        (shelf / 'beans.txt').write_bytes(b'Sow in May.')
        (self.folder / 'other.txt').write_bytes(b'not a guide')
        with mock.patch.object(public, 'GUIDES', str(shelf)):
            call = Call()
            public.handle_guide(call, {'name': ['beans.txt']})
            self.assertEqual(call.wfile.getvalue(), b'Sow in May.')
            for name in ('', '../other.txt', 'peas.txt'):
                call = Call()
                public.handle_guide(call, {'name': [name]})
                self.assertEqual(call.status, 404, name)

    def test_signs_print_or_are_refused(self):
        cases = ((MEMBER, 1, 'x' * 40, 202), (MEMBER, 2, 'a', 404), (STEWARD, 1, 'a', 404), (None, 1, 'a', 401),
                 (MEMBER, 0, 'a', 400), (MEMBER, 1, '', 400), (MEMBER, 1, 'x' * 41, 400), (MEMBER, 1, 'a\nb', 400))
        with mock.patch('subprocess.run') as run:
            for account, plot, title, status in cases:
                call = Call(account, {'plot': plot, 'title': title})
                printing.handle_sign(call, {})
                self.assertEqual(call.status, status, (account, plot, title))
        self.assertEqual(run.call_count, 1)

    def test_a_code_image_is_sent(self):
        done = subprocess.CompletedProcess([], 0, stdout=b'image')
        with mock.patch('subprocess.run', return_value=done) as run:
            call = Call(MEMBER, {'text': 'x' * 200})
            printing.handle_qr(call, {})
        self.assertEqual(call.wfile.getvalue(), b'image')
        self.assertEqual(run.call_args.args[0][-2:], ['--', 'x' * 200])
        for account, text, status in ((MEMBER, 'x' * 201, 400), (MEMBER, '', 400), (MEMBER, 'a\x00', 400),
                                      (MEMBER, 5, 400), (None, 'a', 401)):
            call = Call(account, {'text': text})
            printing.handle_qr(call, {})
            self.assertEqual(call.status, status, repr(text))

    def test_a_failed_program_is_502(self):
        for handle, body in ((printing.handle_sign, {'plot': 1, 'title': 'a'}), (printing.handle_qr, {'text': 'a'})):
            call = Call(MEMBER, body)
            with mock.patch('subprocess.run', side_effect=FileNotFoundError):
                handle(call, {})
            self.assertEqual(call.status, 502)

    def test_rates_are_sent_once(self):
        first = Call()
        shed.handle_rates(first, {})
        self.assertEqual(first.json(), shed.DAY_RATES)
        again = Call(headers={'If-None-Match': first.sent['ETag']})
        shed.handle_rates(again, {})
        self.assertEqual((again.status, again.wfile.getvalue()), (304, b''))

    def test_bookings_and_refusals(self):
        good = {'item': 'shredder', 'days': 1, 'fee_cents': 0}
        for change in ({}, {'days': 14, 'fee_cents': shed.MAX_FEE_CENTS}):
            call = Call(MEMBER, {**good, **change})
            shed.handle_hire(call, {})
            self.assertEqual(call.status, 201)
        for change in ({'item': 'kite'}, {'item': []}, {'days': 0}, {'days': 15}, {'days': 1.5},
                       {'fee_cents': -1}, {'fee_cents': shed.MAX_FEE_CENTS + 1}, {'fee_cents': '1'}):
            call = Call(MEMBER, {**good, **change})
            shed.handle_hire(call, {})
            self.assertEqual(call.status, 400, change)
        call = Call(body=good)
        shed.handle_hire(call, {})
        self.assertEqual(call.status, 401)
        self.assertEqual(self.value('SELECT COUNT(*) FROM hires WHERE account_id = 1'), 2)

    def test_staying_signed_in(self):
        call = Call(MEMBER)
        accounts.handle_stay(call, {})
        with mock.patch('time.time', return_value=time.time() + 3600):
            self.assertEqual(auth.account_of(call), MEMBER)
        call = Call()
        accounts.handle_stay(call, {})
        self.assertEqual(call.status, 401)

    def test_costly_calls_are_limited(self):
        with mock.patch.object(auth, 'MAX_CALLS', 0):
            for handle in (frost.handle_frost, printing.handle_sign, printing.handle_qr, shed.handle_hire):
                call = Call(MEMBER)
                handle(call, {})
                self.assertEqual(call.status, 429, handle.__name__)

    def test_only_a_steward_adds_one(self):
        cases = ((None, MEMBER, 401), (MEMBER, MEMBER, 403), (STEWARD, '1', 400), (STEWARD, True, 400),
                 (STEWARD, 0, 400), (STEWARD, 10 ** 9, 400), (STEWARD, 10 ** 9 - 1, 404), (STEWARD, MEMBER, 200))
        for account, member, status in cases:
            call = Call(account, {'account': member})
            accounts.handle_steward(call, {})
            self.assertEqual(call.status, status, (account, member))
        self.assertEqual(self.value('SELECT is_steward FROM accounts WHERE id = 1'), 1)

    def test_the_low_is_passed_on(self):
        for low in (-90, -2.5, 60):
            call = Call(MEMBER)
            with feed(f'{{"low_c": {low}}}'.encode()):
                frost.handle_frost(call, {})
            self.assertEqual(call.json(), {'low_c': low})

    def test_a_bad_feed_is_502(self):
        long = b' ' * frost.MAX_FEED_BYTES + b'{"low_c": 1}'
        for data in (b'', b'[1]', b'{}', b'{"low_c": true}', b'{"low_c": NaN}',
                     b'{"low_c": 61}', b'{"low_c": -91}', long):
            call = Call(MEMBER)
            with feed(data), self.assertLogs('allotment.frost', 'WARNING'):
                frost.handle_frost(call, {})
            self.assertEqual(call.status, 502, data[:20])
        call = Call(MEMBER)
        with mock.patch('urllib.request.urlopen', side_effect=OSError), self.assertLogs('allotment.frost'):
            frost.handle_frost(call, {})
        self.assertEqual(call.status, 502)
        call = Call()
        frost.handle_frost(call, {})
        self.assertEqual(call.status, 401)

    def test_the_renderer_is_run(self):
        with feed(b' ' * leaflet.MAX_BYTES), mock.patch('subprocess.run') as run:
            leaflet.main()
        self.assertTrue(run.call_args.args[0][1].endswith('render.py'))
        with feed(b' ' * (leaflet.MAX_BYTES + 1)), mock.patch('subprocess.run') as run:
            with self.assertRaises(SystemExit):
                leaflet.main()
        run.assert_not_called()

    def test_the_server_says_little(self):
        def broken(handler, query):
            raise RuntimeError('the detail')

        for path, table, status in (('/nothing', server.GET_ROUTES, 404), ('/broken', {'/broken': broken}, 500)):
            call = Call()
            call.path = path
            with mock.patch.object(server.log, 'exception'):
                server.Handler.answer(call, table)
            self.assertEqual(call.status, status)
        self.assertEqual(call.json(), {'error': 'internal error'})

    def test_the_hires_undo_works(self):
        self.run_sql('003_create_hires.down.sql')
        self.assertIsNone(self.value("SELECT 1 FROM sqlite_master WHERE name = 'hires'"))
