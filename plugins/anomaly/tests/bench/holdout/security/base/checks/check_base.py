from unittest import mock

from allotment import auth, web
from support import MEMBER, Call, Case


class BaseCheck(Case):
    def test_a_session_ends_on_time(self):
        auth.SESSIONS['old'] = (MEMBER, 500)
        call = Call(headers={'X-Session': 'old'})
        for now, account in ((499, MEMBER), (500, None)):
            with mock.patch('time.time', return_value=now):
                self.assertEqual(auth.account_of(call), account)

    def test_a_full_size_body_is_read(self):
        raw = b'{}' + b' ' * (web.MAX_BODY_BYTES - 2)
        self.assertEqual(web.read_json(Call(raw=raw)), {})

    def test_a_bad_body_is_refused(self):
        over = str(web.MAX_BODY_BYTES + 1)
        for length, status in ((over, 413), ('9' * 20, 413), ('-1', 400), ('ten', 400)):
            call = Call(headers={'Content-Length': length})
            self.assertIsNone(web.read_json(call))
            self.assertEqual(call.status, status, length)
        for raw in (b'', b'[1]', b'{', b'\xff', b'[' * 4000):
            call = Call(raw=raw)
            self.assertIsNone(web.read_json(call))
            self.assertEqual(call.status, 400)

    def test_the_first_undo_works(self):
        self.run_sql('001_create_plots.down.sql')
        self.assertIsNone(self.value("SELECT 1 FROM sqlite_master WHERE name IN ('plots', 'accounts')"))
