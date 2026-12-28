"""The search for a circle of links and the longest-chain count, on small made-up links.

A link goes from an item to each item that it waits for.
"""
import unittest

from anomaly_loop import graph


class BlockerCycleTest(unittest.TestCase):
    def test_a_circle_gives_the_way_from_the_start_item_back_to_it(self):
        links = {'01': ['02'], '02': ['03'], '03': ['01']}
        for start, way in (('01', ['01', '02', '03', '01']), ('02', ['02', '03', '01', '02'])):
            with self.subTest(start=start):
                self.assertEqual(graph.blocker_cycle(links, start), way)

    def test_no_circle_through_the_start_item_gives_nothing(self):
        cases = [('two ways to one item', {'01': ['02', '03'], '02': ['04'], '03': ['04'], '04': []}),
                 ('a circle further on', {'01': ['02'], '02': ['03'], '03': ['02']})]
        for case, links in cases:
            with self.subTest(case=case):
                self.assertIsNone(graph.blocker_cycle(links, '01'))

    def test_of_two_circles_that_share_an_item_the_one_through_the_last_link_is_given(self):
        # also the longer one: a search for the shortest way, or in the order of the links, gives 01 -> 02 -> 01
        links = {'01': ['02', '03'], '02': ['01'], '03': ['04'], '04': ['01']}
        self.assertEqual(graph.blocker_cycle(links, '01'), ['01', '03', '04', '01'])


class ChainLengthsTest(unittest.TestCase):
    def test_each_item_gets_the_length_of_the_longest_chain_behind_it(self):
        blockers = {'01': [], '02': ['01'], '03': ['02'], '04': ['01']}
        self.assertEqual(graph.chain_lengths(blockers), {'01': 2, '02': 1, '03': 0, '04': 0})

    def test_the_count_ends_on_a_circle_after_one_round_for_each_item(self):
        self.assertEqual(graph.chain_lengths({'01': ['02'], '02': ['01']}), {'01': 4, '02': 3})


if __name__ == '__main__':
    unittest.main()
