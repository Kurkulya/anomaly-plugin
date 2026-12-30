"""The history of `bench skill` read back: a file or a row that was edited by hand."""
import unittest

from anomaly_loop import bench_history
from tests import test_bench_skill as skill

OLDER, NEWER = '2026-09-20T10:00:00+00:00', '2026-09-24T10:00:00+00:00'   # both before NOW
MISSING = object()


class HandEditedHistoryTests(skill.ReportCase):
    past_call, SHA = skill.VsLastTests.past_call, skill.VsLastTests.SHA

    def test_a_history_that_is_not_utf_8_stops_the_call_before_any_run(self):
        path = self.home / 'bench-skill-runs.jsonl'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'\xff\n')
        self.report('demo-case', code=2, steps=[])
        self.assertIn(str(path), self.err)
        self.assertEqual(self.runner.calls, [])

    def test_a_row_with_a_missing_or_odd_field_makes_its_call_no_base(self):
        base = self.past_call(OLDER)
        changes = [('call', 7), ('run', MISSING), ('run', [1]), ('runs', '1'), ('runs', 10 ** 12), ('arm', 'other'),
                   ('case_sha', 7), ('score', '100'), ('checks', ['alpha']), ('checks', {'alpha': 'yes', 'beta': True}),
                   ('checks', {'alpha': True}), ('sha', 7), ('sha', MISSING), ('model', None), ('model_ids', 7),
                   ('model_ids', [7]), ('model_ids', MISSING)]
        for key, value in changes:
            with self.subTest(key=key, value=value):
                first, *rest = self.past_call(NEWER, sha='ffffffffffff')
                edited = {**first, key: value}
                if value is MISSING:
                    del edited[key]
                skill.write_jsonl(self.home / 'bench-skill-runs.jsonl', [*base, edited, *rest])
                out = self.report('demo-case', steps=[skill.step(skill.GOOD), skill.step(skill.GOOD)])
                self.assertIn('demo-case: vs last 2026-09-20 4764a7ea: lost none, gained none', out.splitlines())


class RowIdsTests(unittest.TestCase):
    def test_model_ids_that_are_not_a_list_of_text_give_no_id(self):
        rows = [{}, {'model_ids': None}, {'model_ids': 7}, {'model_ids': 'text'}, {'model_ids': [['a'], 7, 'b']}]
        self.assertEqual(bench_history.row_ids(rows), {'b'})


if __name__ == '__main__':
    unittest.main()
