"""Each module of `anomaly_loop/` has a domain and imports only the domains that its domain allows (ADR-0125).

The check is a function over file texts, run on small made-up cases and once on the repository.
"""
import unittest

from tests.fixtures import PLUGIN

PACKAGE = PLUGIN / 'anomaly_loop'

DOMAINS = {}   # domain name -> module names, as `hosts.claude.hooks`
KNOWN = []     # the wrong imports that are left, as `importer -> imported`


def package_texts():
    """Path from `anomaly_loop/`, with `/`, to text, for every `.py` file of the package."""
    return {}


def check_imports(texts, domains, known):
    """The message lines for `texts` (path from `anomaly_loop/` to text), checked against the map `domains`
    (domain name to module names) and the list `known` of wrong imports (`importer -> imported`)."""
    return []


def wrong(path, line, module, source, target):
    return f'{path}:{line} imports {module}: {source} may not import {target}; move the shared code down (ADR-0125)'


def no_domain(path):
    return f'{path} has no domain; add it to DOMAINS in test_module_map.py'


def gone(path):
    return f'{path} is gone; remove it from DOMAINS in test_module_map.py'


def two_domains(path, first, second):
    return f'{path} is in two domains, {first} and {second}; keep one in DOMAINS'


def fixed(known_import):
    return f'{known_import} is fixed; remove it from KNOWN'


def loads_by_name(path, line):
    return f'{path}:{line} loads a module by name; only cli, digest, mr and profile_set may'


def does_not_parse(path):
    return f'{path} does not parse: '


class DirectionTest(unittest.TestCase):
    MAY_IMPORT = {
        'base': (),
        'tools': ('base',),
        'hosts': ('base',),
        'environment': ('base', 'hosts'),
        'pipeline': ('base', 'hosts', 'environment'),
        'loop': ('base', 'hosts', 'environment', 'pipeline'),
        'bench': ('base', 'hosts', 'environment', 'pipeline', 'loop'),
        'entry': ('base', 'tools', 'hosts', 'environment', 'pipeline', 'loop', 'bench'),
    }

    def test_each_pair_of_domains_passes_or_is_reported_as_the_direction_table_says(self):
        texts = {'a.py': 'from . import b\n', 'b.py': ''}
        for source, allowed in self.MAY_IMPORT.items():
            for target in self.MAY_IMPORT:
                with self.subTest(source=source, target=target):
                    domains = {source: ['a', 'b']} if source == target else {source: ['a'], target: ['b']}
                    expected = [] if target in (source, *allowed) else [wrong('a.py', 1, 'b', source, target)]
                    self.assertEqual(check_imports(texts, domains, []), expected)


class ImportFormTest(unittest.TestCase):
    def test_every_import_form_is_found_at_the_top_of_a_file_and_inside_a_function(self):
        domains = {'pipeline': ['ticket', 'files'], 'loop': ['metrics']}
        statements = ['from . import metrics',
                      'from . import files, metrics',
                      'from .metrics import name',
                      'import anomaly_loop.metrics',
                      'from anomaly_loop import metrics',
                      'from anomaly_loop.metrics import name']
        for statement in statements:
            for source, line in ((f'{statement}\n', 1), (f'def run():\n    {statement}\n', 2)):
                with self.subTest(statement=statement, line=line):
                    texts = {'ticket.py': source, 'files.py': '', 'metrics.py': ''}
                    self.assertEqual(check_imports(texts, domains, []),
                                     [wrong('ticket.py', line, 'metrics', 'pipeline', 'loop')])

    def test_a_relative_import_is_resolved_from_the_folder_of_the_file(self):
        cases = [
            ('hosts/base.py', 'hosts.base', 'from .. import metrics', 'metrics'),
            ('hosts/base.py', 'hosts.base', 'from ..metrics import name', 'metrics'),
            ('hosts/__init__.py', 'hosts', 'from .. import metrics', 'metrics'),
            ('hosts/claude/hooks.py', 'hosts.claude.hooks', 'from ... import metrics', 'metrics'),
            ('hosts/claude/hooks.py', 'hosts.claude.hooks', 'from ...metrics import name', 'metrics'),
            ('hosts/claude/hooks.py', 'hosts.claude.hooks', 'from . import backfill', 'hosts.claude.backfill'),
            ('hosts/claude/hooks.py', 'hosts.claude.hooks', 'from .backfill import name', 'hosts.claude.backfill'),
            ('hosts/claude/__init__.py', 'hosts.claude', 'from . import backfill', 'hosts.claude.backfill'),
            ('hosts/claude/__init__.py', 'hosts.claude', 'from ... import metrics', 'metrics'),
            ('shell.py', 'shell', 'from .hosts.claude import backfill', 'hosts.claude.backfill'),
        ]
        for path, module, statement, imported in cases:
            with self.subTest(path=path, statement=statement):
                texts = {path: f'{statement}\n', 'metrics.py': '', 'hosts/claude/backfill.py': ''}
                domains = {'hosts': [module], 'loop': ['metrics', 'hosts.claude.backfill']}
                self.assertEqual(check_imports(texts, domains, []),
                                 [wrong(path, 1, imported, 'hosts', 'loop')])

    def test_an_import_of_a_name_from_a_folder_counts_as_an_import_of_the_folder(self):
        texts = {'privacy.py': 'from .hosts.claude import dump\n', 'hosts/claude/__init__.py': ''}
        domains = {'base': ['privacy'], 'hosts': ['hosts.claude']}
        self.assertEqual(check_imports(texts, domains, []),
                         [wrong('privacy.py', 1, 'hosts.claude', 'base', 'hosts')])


class LoadByNameTest(unittest.TestCase):
    def test_a_load_by_name_is_reported_in_every_form(self):
        sources = ['from importlib import import_module\nimport_module(name)\n',
                   'import importlib\nimportlib.import_module(name)\n',
                   'def run(name):\n    return __import__(name)\n']
        for source in sources:
            with self.subTest(source=source):
                self.assertEqual(check_imports({'ticket.py': source}, {'pipeline': ['ticket']}, []),
                                 [loads_by_name('ticket.py', 2)])

    def test_only_the_four_named_files_may_load_by_name(self):
        source = 'import importlib\nimportlib.import_module(name)\n__import__(name)\n'
        texts = {'cli.py': source, 'digest.py': source, 'mr.py': source, 'profile_set.py': source,
                 'ticket.py': '\n__import__(name)\n'}
        domains = {'entry': ['cli', 'digest', 'mr', 'profile_set', 'ticket']}
        self.assertEqual(check_imports(texts, domains, []), [loads_by_name('ticket.py', 2)])


class ParseTest(unittest.TestCase):
    def assert_parse_message(self, message):
        self.assertTrue(message.startswith(does_not_parse('ticket.py')), message)

    def test_a_file_that_does_not_parse_is_reported_and_the_other_files_are_still_checked(self):
        texts = {'ticket.py': 'def (:\n', 'log.py': 'from . import metrics\n', 'metrics.py': ''}
        domains = {'pipeline': ['ticket', 'log'], 'loop': ['metrics']}
        found = check_imports(texts, domains, [])
        other = wrong('log.py', 1, 'metrics', 'pipeline', 'loop')
        self.assertEqual(len(found), 2, found)
        self.assertIn(other, found)
        self.assert_parse_message(next(message for message in found if message != other))

    def test_a_file_that_does_not_parse_gets_only_that_message_with_no_domain_or_two(self):
        for domains in ({}, {'pipeline': ['ticket'], 'loop': ['ticket']}):
            with self.subTest(domains=domains):
                found = check_imports({'ticket.py': 'def (:\n'}, domains, [])
                self.assertEqual(len(found), 1, found)
                self.assert_parse_message(found[0])

    def test_a_known_import_of_a_file_that_does_not_parse_is_not_reported_as_fixed(self):
        texts = {'ticket.py': 'from . import metrics\ndef (:\n', 'metrics.py': ''}
        domains = {'pipeline': ['ticket'], 'loop': ['metrics']}
        found = check_imports(texts, domains, ['ticket -> metrics'])
        self.assertEqual(len(found), 1, found)
        self.assert_parse_message(found[0])


class MapTest(unittest.TestCase):
    def test_a_file_with_no_domain_is_reported_and_the_package_init_needs_none(self):
        texts = {'__init__.py': '', 'new_thing.py': '', 'hosts/claude/new_thing.py': ''}
        self.assertCountEqual(check_imports(texts, {}, []),
                              [no_domain('new_thing.py'), no_domain('hosts/claude/new_thing.py')])

    def test_a_name_in_the_map_with_no_file_is_reported(self):
        self.assertEqual(check_imports({}, {'loop': ['old']}, []), [gone('old.py')])

    def test_a_module_in_two_domains_is_reported_with_both(self):
        domains = {'pipeline': ['ticket'], 'loop': ['ticket']}
        self.assertEqual(check_imports({'ticket.py': ''}, domains, []),
                         [two_domains('ticket.py', 'pipeline', 'loop')])

    def test_a_module_with_no_domain_or_two_gets_only_that_message(self):
        texts = {'paths.py': 'from . import ticket\n',
                 'ticket.py': 'from . import bench\n',
                 'bench.py': '',
                 'log.py': ''}
        placed = {'base': ['paths'], 'bench': ['bench'], 'environment': ['log']}
        known = ['ticket -> log', 'log -> ticket']   # neither is in the code
        cases = [(placed, no_domain('ticket.py')),
                 ({**placed, 'pipeline': ['ticket'], 'loop': ['ticket']},
                  two_domains('ticket.py', 'pipeline', 'loop'))]
        for domains, message in cases:
            with self.subTest(message=message):
                self.assertEqual(check_imports(texts, domains, known), [message])


class KnownListTest(unittest.TestCase):
    def test_a_known_import_gives_no_message_also_when_it_is_there_twice(self):
        texts = {'privacy.py': 'from . import metrics\n\ndef run():\n    from .metrics import name\n',
                 'hosts/claude/hooks.py': 'from ... import shell\n',
                 'shell.py': 'from . import metrics\n',
                 'metrics.py': ''}
        domains = {'base': ['privacy'], 'hosts': ['hosts.claude.hooks'], 'pipeline': ['shell'],
                   'loop': ['metrics']}
        self.assertEqual(check_imports(texts, domains, ['privacy -> metrics', 'hosts.claude.hooks -> shell']),
                         [wrong('shell.py', 1, 'metrics', 'pipeline', 'loop')])

    def test_a_known_import_that_is_no_longer_in_the_code_is_reported_as_fixed(self):
        texts = {'privacy.py': '', 'metrics.py': ''}
        domains = {'base': ['privacy'], 'loop': ['metrics']}
        self.assertEqual(check_imports(texts, domains, ['privacy -> metrics']), [fixed('privacy -> metrics')])

    def test_a_known_import_that_the_directions_now_allow_is_reported_as_fixed(self):
        texts = {'privacy.py': 'from . import metrics\n', 'metrics.py': ''}
        domains = {'base': ['privacy', 'metrics']}
        self.assertEqual(check_imports(texts, domains, ['privacy -> metrics']), [fixed('privacy -> metrics')])

    def test_a_known_import_of_a_gone_module_is_reported_as_fixed(self):
        cases = [('privacy', 'base', 'metrics', 'loop'), ('metrics', 'loop', 'privacy', 'base')]
        for left, left_domain, removed, removed_domain in cases:
            texts = {f'{left}.py': ''}
            with self.subTest(removed=removed, in_map=False):
                self.assertEqual(check_imports(texts, {left_domain: [left]}, ['privacy -> metrics']),
                                 [fixed('privacy -> metrics')])
            with self.subTest(removed=removed, in_map=True):
                domains = {left_domain: [left], removed_domain: [removed]}
                self.assertCountEqual(check_imports(texts, domains, ['privacy -> metrics']),
                                      [gone(f'{removed}.py'), fixed('privacy -> metrics')])


class RepositoryTest(unittest.TestCase):
    def test_the_package_keeps_its_import_directions(self):
        texts = package_texts()
        self.assertEqual(sorted(texts), sorted(path.relative_to(PACKAGE).as_posix() for path in PACKAGE.rglob('*.py')))
        names = [path.removesuffix('.py').removesuffix('/__init__').replace('/', '.')
                 for path in texts if path != '__init__.py']
        self.assertCountEqual([name for modules in DOMAINS.values() for name in modules], names)
        found = check_imports(texts, DOMAINS, KNOWN)
        self.assertEqual(found, [], '\n' + '\n'.join(found))


if __name__ == '__main__':
    unittest.main()
