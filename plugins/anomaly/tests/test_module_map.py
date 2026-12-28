"""Each module of `anomaly_loop/` has a domain and imports only the domains that its domain allows (ADR-0125).

The check is a function over file texts, run on small made-up cases and once on the repository.
"""
import ast
import unittest

from tests.fixtures import PLUGIN

PACKAGE = PLUGIN / 'anomaly_loop'

DOMAINS = {   # domain name -> module names, as `hosts.claude.hooks`
    'base': ['constants', 'denied', 'files', 'frontmatter', 'paths', 'permutation', 'privacy', 'records', 'scratch'],
    'tools': ['pkg_facts', 'terms_grep'],
    'hosts': ['hosts', 'hosts.antigravity', 'hosts.base', 'hosts.claude', 'hosts.claude.hooks', 'hosts.claude.replay',
              'hosts.claude.session_name', 'hosts.claude.settings_scan', 'hosts.claude.transcript', 'hosts.codex',
              'hosts.generic'],
    'environment': ['ci', 'gh', 'gitrepo', 'glab', 'host_cmd', 'ports', 'preflight', 'profile', 'profile_set',
                    'repolayer', 'risk', 'scans'],
    'pipeline': ['check', 'conduct', 'docscan', 'finding', 'frontier', 'held', 'log', 'mr', 'progress', 'roadmap',
                 'seams', 'shell', 'subagent_gate', 'ticket'],
    'loop': ['addenda', 'alarm', 'assess', 'calibrate', 'digest', 'eval_spend', 'flags',
             'hosts.claude.backfill',   # placed by its job, which is to rebuild loop records, not by its folder
             'ideas', 'index', 'lens', 'metrics', 'observe', 'raised', 'repeats', 'trace_send', 'trends', 'unit_trace',
             'verdict', 'worklog'],
    'bench': ['bench', 'bench_run', 'bench_skill'],
    'entry': ['backfill', 'bundle', 'cli', 'nudge', 'upgrade'],
}
KNOWN = [   # the wrong imports that are left, as `importer -> imported`
    'bench_run -> upgrade',
    'conduct -> worklog',
    'denied -> preflight',
    'hosts.claude.hooks -> shell',
    'hosts.claude.replay -> bench',
    'hosts.claude.session_name -> hosts.claude.backfill',
    'hosts.claude.transcript -> metrics',
    'log -> worklog',
    'privacy -> metrics',
    'progress -> worklog',
    'raised -> bench',
    'roadmap -> pkg_facts',
    'scans -> flags',
    'trace_send -> pkg_facts',
]

MAY_IMPORT = {   # domain -> the other domains that it may import
    'base': (),
    'tools': ('base',),
    'hosts': ('base',),
    'environment': ('base', 'hosts'),
    'pipeline': ('base', 'hosts', 'environment'),
    'loop': ('base', 'hosts', 'environment', 'pipeline'),
    'bench': ('base', 'hosts', 'environment', 'pipeline', 'loop'),
    'entry': ('base', 'tools', 'hosts', 'environment', 'pipeline', 'loop', 'bench'),
}
LOADS_BY_NAME = ('cli.py', 'digest.py', 'mr.py', 'profile_set.py')   # the files that may load a module by name
LOAD_CALLS = ('import_module', '__import__')


def package_texts():
    """Path from `anomaly_loop/`, with `/`, to text, for every `.py` file of the package."""
    return {path.relative_to(PACKAGE).as_posix(): path.read_text(encoding='utf-8') for path in PACKAGE.rglob('*.py')}


def module_name(path):
    """`hosts/claude/hooks.py` -> `hosts.claude.hooks`; an `__init__.py` has the name of its folder, and the one of
    the package itself has the empty name."""
    parts = path.removesuffix('.py').split('/')
    return '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)


def imported_modules(node, path, modules):
    """The names of `modules` that `node`, a part of the syntax tree of the file `path`, imports."""
    if isinstance(node, ast.Import):
        return {alias.name.removeprefix('anomaly_loop.') for alias in node.names
                if alias.name.startswith('anomaly_loop.')} & modules
    if not isinstance(node, ast.ImportFrom):
        return set()
    parts = node.module.split('.') if node.module else []
    if node.level:
        folder = path.split('/')[:-1]
        parts = folder[:len(folder) - node.level + 1] + parts
    elif parts[0] == 'anomaly_loop':
        parts = parts[1:]
    else:
        return set()
    found = set()
    for alias in node.names:
        submodule = '.'.join([*parts, alias.name])
        found.add(submodule if submodule in modules else '.'.join(parts))   # a name is held by the module before it
    return found & modules


def uses_a_loader(node):
    """Whether `node` calls one of LOAD_CALLS, or imports one under another name."""
    if isinstance(node, ast.ImportFrom):
        return any(alias.asname and alias.name in LOAD_CALLS for alias in node.names)
    if not isinstance(node, ast.Call):
        return False
    called = node.func
    name = called.id if isinstance(called, ast.Name) else getattr(called, 'attr', None)
    return name in LOAD_CALLS


def domains_by_module(domains):
    placed = {}
    for domain, names in domains.items():
        for name in names:
            placed.setdefault(name, []).append(domain)
    return placed


def placement_finding(path, found):
    """The message for a module that the map does not list exactly once; `found` has the domain of each listing."""
    if not found:
        return f'{path} has no domain; add it to DOMAINS in test_module_map.py'
    distinct = list(dict.fromkeys(found))
    if len(distinct) == 1:
        return f'{path} is twice in {distinct[0]}; keep one in DOMAINS'
    return f'{path} is in two domains, {distinct[0]} and {distinct[1]}; keep one in DOMAINS'


def forbidden_imports(node, path, modules, domain_of):
    """(imported module, its domain) for each import of `node` that the domain of the file `path` may not have.
    `domain_of` holds the modules that the map lists once; an import of another module is not judged."""
    source = domain_of[module_name(path)]
    for imported in sorted(imported_modules(node, path, modules)):
        target = domain_of.get(imported)
        if target and target != source and target not in MAY_IMPORT[source]:
            yield imported, target


def check_imports(texts, domains, known):
    """The message lines for `texts` (path from `anomaly_loop/` to text), checked against the map `domains`
    (domain name to module names) and the list `known` of wrong imports (`importer -> imported`)."""
    modules = {module_name(path) for path in texts} - {''}
    placed = domains_by_module(domains)
    domain_of = {name: found[0] for name, found in placed.items() if name in modules and len(found) == 1}
    findings, unparsed, wrong_imports = [], set(), set()
    for path, text in texts.items():
        name = module_name(path)
        try:
            tree = ast.parse(text, path)
        except SyntaxError as error:
            findings.append(f'{path} does not parse: {error}')
            unparsed.add(name)
            continue
        if path == '__init__.py':   # the package's own file has no domain, so it may hold nothing
            if text:
                findings.append('__init__.py must stay empty; put the code in a module with a domain')
            continue
        if name not in domain_of:
            findings.append(placement_finding(path, placed.get(name, [])))
            continue
        for node in ast.walk(tree):
            if path not in LOADS_BY_NAME and uses_a_loader(node):
                findings.append(f'{path}:{node.lineno} loads a module by name; only cli, digest, mr and profile_set may')
            for imported, target in forbidden_imports(node, path, modules, domain_of):
                wrong_imports.add(f'{name} -> {imported}')
                if f'{name} -> {imported}' not in known:
                    findings.append(f'{path}:{node.lineno} imports {imported}: {domain_of[name]} may not import '
                                    f'{target}; move the shared code down (ADR-0125)')
    findings += [f'{name.replace(".", "/")}.py is gone; remove it from DOMAINS in test_module_map.py'
                 for name in placed if name not in modules]
    for known_import in known:
        source, target = known_import.split(' -> ')
        unjudged = source in unparsed or any(name in modules and name not in domain_of for name in (source, target))
        if not unjudged and known_import not in wrong_imports:
            findings.append(f'{known_import} is fixed; remove it from KNOWN')
    return findings


def wrong(path, line, module, source, target):
    return f'{path}:{line} imports {module}: {source} may not import {target}; move the shared code down (ADR-0125)'


def no_domain(path):
    return f'{path} has no domain; add it to DOMAINS in test_module_map.py'


def gone(path):
    return f'{path} is gone; remove it from DOMAINS in test_module_map.py'


def two_domains(path, first, second):
    return f'{path} is in two domains, {first} and {second}; keep one in DOMAINS'


def twice(path, domain):
    return f'{path} is twice in {domain}; keep one in DOMAINS'


def init_not_empty():
    return '__init__.py must stay empty; put the code in a module with a domain'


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

    def test_an_import_from_outside_the_package_is_no_import_of_the_module_with_that_name(self):
        texts = {'paths.py': 'import profile\nfrom profile import run\n', 'profile.py': ''}
        domains = {'base': ['paths'], 'environment': ['profile']}
        self.assertEqual(check_imports(texts, domains, []), [])


class LoadByNameTest(unittest.TestCase):
    def test_a_load_by_name_is_reported_in_every_form(self):
        sources = [('from importlib import import_module\nimport_module(name)\n', 2),
                   ('import importlib\nimportlib.import_module(name)\n', 2),
                   ('def run(name):\n    return __import__(name)\n', 2),
                   ('from importlib import import_module as load\nload(name)\n', 1)]
        for source, line in sources:
            with self.subTest(source=source):
                self.assertEqual(check_imports({'ticket.py': source}, {'pipeline': ['ticket']}, []),
                                 [loads_by_name('ticket.py', line)])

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

    def test_a_module_listed_twice_in_one_domain_gets_only_that_message(self):
        texts = {'ticket.py': 'from . import bench\n', 'bench.py': ''}
        domains = {'loop': ['ticket', 'ticket'], 'bench': ['bench']}
        self.assertEqual(check_imports(texts, domains, []), [twice('ticket.py', 'loop')])

    def test_a_package_init_that_is_not_empty_gets_only_that_message(self):
        for source in ('from . import metrics\n__import__(name)\n', '# the package\n'):
            with self.subTest(source=source):
                texts = {'__init__.py': source, 'metrics.py': ''}
                self.assertEqual(check_imports(texts, {'loop': ['metrics']}, []), [init_not_empty()])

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
        found = check_imports(texts, DOMAINS, KNOWN)
        self.assertEqual(found, [], '\n' + '\n'.join(found))
        names = [path.removesuffix('.py').removesuffix('/__init__').replace('/', '.')
                 for path in texts if path != '__init__.py']
        self.assertCountEqual([name for modules in DOMAINS.values() for name in modules], names)


if __name__ == '__main__':
    unittest.main()
