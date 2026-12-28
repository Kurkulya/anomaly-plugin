"""Each module of `anomaly_loop/` has a domain and imports only the domains that its domain allows (ADR-0125), no
modules import each other in a circle, and no module is over the length limit (ADR-0126).

Each check is a function over file texts, run on small made-up cases and once on the repository.
"""
import ast
import functools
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
LONG_FOR_NOW = [   # the modules that are still over the length limit; the list only gets shorter
    'bench',
    'bench_run',
    'bench_skill',
    'calibrate',
    'check',
    'hosts.claude.backfill',
    'hosts.claude.transcript',
    'mr',
    'ports',
    'raised',
    'records',
    'ticket',
    'verdict',
]
CIRCLE_FOR_NOW = [   # the modules that are still in an import circle; the list only gets shorter
    'addenda', 'bench', 'bench_run', 'bench_skill', 'check', 'conduct', 'denied', 'eval_spend', 'flags', 'frontier',
    'glab', 'held', 'hosts', 'hosts.claude', 'hosts.claude.backfill', 'hosts.claude.hooks', 'hosts.claude.replay',
    'hosts.claude.session_name', 'hosts.claude.transcript', 'index', 'lens', 'log', 'metrics', 'mr', 'observe',
    'ports', 'preflight', 'privacy', 'progress', 'records', 'scans', 'seams', 'shell', 'subagent_gate', 'ticket',
    'trends', 'upgrade', 'verdict', 'worklog',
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
LINE_LIMIT = 600   # the most lines that a module may have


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


@functools.cache
def parse(path, text):
    """The syntax tree of the file `path`, or its SyntaxError; all the checks share one parse of a file."""
    try:
        return ast.parse(text, path)
    except SyntaxError as error:
        return error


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
        tree = parse(path, text)
        if isinstance(tree, SyntaxError):
            findings.append(f'{path} does not parse: {tree}')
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


def import_graph(texts):
    """Module name -> the other modules that it imports, sorted, for each file of `texts` that parses."""
    modules = {module_name(path) for path in texts} - {''}
    graph = {}
    for path, text in texts.items():
        name, tree = module_name(path), parse(path, text)
        if name and not isinstance(tree, SyntaxError):
            found = set().union(*(imported_modules(node, path, modules) for node in ast.walk(tree)))
            graph[name] = sorted(found - {name})
    return graph


def ways_from(start, graph):
    """Each module that `start` reaches by imports -> a shortest way there, both ends included. `start` is one of
    them only when it is in a circle."""
    ways, queue = {}, [[start]]
    for way in queue:   # grows in the loop, so the shorter ways come first
        for target in graph.get(way[-1], []):
            if target not in ways:
                ways[target] = [*way, target]
                queue.append(ways[target])
    return ways


def import_groups(graph):
    """One sorted list of module names for each group of two or more modules of `graph`, as `import_graph` gives
    it, that reach each other, the groups ordered by their first name."""
    reached = {name: ways_from(name, graph) for name in graph}
    groups = {tuple(sorted(other for other in reached[name] if name in reached.get(other, {}))) for name in graph}
    return [list(group) for group in sorted(groups) if group]


def check_circles(texts):
    """The message lines for the import circles in `texts`, one for each group."""
    graph = import_graph(texts)
    ways = [ways_from(group[0], graph)[group[0]] for group in import_groups(graph)]
    return [f'import circle: {" -> ".join(way)}; move the shared code down (ADR-0126)' for way in ways]


def long_files(texts):
    """Path -> line count, for each file of `texts` that parses and is over the length limit."""
    counts = {path: text.count('\n') for path, text in texts.items()
              if not isinstance(parse(path, text), SyntaxError)}
    return {path: lines for path, lines in counts.items() if lines > LINE_LIMIT}


def long_modules(texts):
    """The sorted names of the modules over the length limit."""
    return sorted(module_name(path) for path in long_files(texts))


def check_length(texts):
    """The message lines for the files of `texts` over the length limit."""
    return [f'{path} has {lines} lines, limit {LINE_LIMIT}; split it by job'
            for path, lines in long_files(texts).items()]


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


def circle(*names):
    return f'import circle: {" -> ".join(names)}; move the shared code down (ADR-0126)'


def too_long(path, lines):
    return f'{path} has {lines} lines, limit 600; split it by job'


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

    def test_a_file_that_does_not_parse_is_reported_once_by_all_checks_and_the_others_are_still_checked(self):
        texts = {'ticket.py': 'def (:\n' + '\n' * 700,
                 'check.py': 'from . import conduct\n',
                 'conduct.py': 'from . import check\n',
                 'log.py': '\n' * 601}
        domains = {'pipeline': ['ticket', 'check', 'conduct', 'log']}
        found = check_imports(texts, domains, []) + check_circles(texts) + check_length(texts)
        others = [circle('check', 'conduct', 'check'), too_long('log.py', 601)]
        self.assertEqual(len(found), 3, found)
        for other in others:
            self.assertIn(other, found)
        self.assert_parse_message(next(message for message in found if message not in others))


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


class CircleTest(unittest.TestCase):
    def test_each_group_gets_one_line_that_starts_at_its_first_module_by_name(self):
        texts = {'ticket.py': 'from . import metrics\n',
                 'metrics.py': 'from . import ticket\n',
                 'log.py': 'from . import check\n',   # imports into a group and is in none
                 'conduct.py': 'from . import check\n',
                 'check.py': 'from . import conduct\n'}
        self.assertEqual(import_groups(import_graph(texts)), [['check', 'conduct'], ['metrics', 'ticket']])
        self.assertCountEqual(check_circles(texts), [circle('check', 'conduct', 'check'),
                                                     circle('metrics', 'ticket', 'metrics')])

    def test_the_line_shows_the_shortest_way_back_in_the_direction_of_the_imports(self):
        cases = [
            ({'check.py': 'from . import conduct, ticket\n',
              'conduct.py': 'from . import log\n',
              'log.py': 'from . import check\n',
              'ticket.py': 'from . import check\n'},
             circle('check', 'ticket', 'check')),
            ({'check.py': 'from . import ticket\n',
              'ticket.py': 'from . import conduct\n',
              'conduct.py': 'from . import check\n'},
             circle('check', 'ticket', 'conduct', 'check')),
        ]
        for texts, message in cases:
            with self.subTest(message=message):
                self.assertEqual(check_circles(texts), [message])

    def test_a_circle_is_found_in_one_domain_between_domains_and_through_an_import_in_a_function(self):
        cases = [
            ('one domain', 'conduct', 'from . import check\n', 'from . import conduct\n'),
            ('between domains', 'metrics', 'from . import check\n', 'from . import metrics\n'),
            ('in a function', 'conduct', 'from . import check\n', 'def run():\n    from . import conduct\n'),
        ]
        for case, other, other_text, check_text in cases:
            with self.subTest(case=case):
                texts = {'check.py': check_text, f'{other}.py': other_text}
                self.assertEqual(check_circles(texts), [circle('check', other, 'check')])


class LengthTest(unittest.TestCase):
    def test_a_module_of_601_lines_is_reported_and_one_of_600_is_not(self):
        cases = [('601 lines', '\n' * 601, [too_long('new_thing.py', 601)]),
                 ('600 lines', '\n' * 600, []),
                 ('600 lines and an open one', '\n' * 600 + 'pass', [])]   # `wc -l` counts newlines
        for case, text, expected in cases:
            with self.subTest(case=case):
                self.assertEqual(check_length({'new_thing.py': text}), expected)

    def test_the_limit_holds_in_a_sub_folder(self):
        texts = {'ticket.py': '\n' * 601, 'hosts/claude/new_thing.py': '\n' * 602, 'check.py': '\n' * 600}
        self.assertEqual(long_modules(texts), ['hosts.claude.new_thing', 'ticket'])
        self.assertCountEqual(check_length(texts),
                              [too_long('ticket.py', 601), too_long('hosts/claude/new_thing.py', 602)])


class RepositoryTest(unittest.TestCase):
    def test_the_long_modules_are_the_listed_ones(self):
        self.assertEqual(long_modules(package_texts()), LONG_FOR_NOW)

    def test_the_modules_in_a_circle_are_the_listed_ones(self):
        groups = import_groups(import_graph(package_texts()))
        self.assertEqual(sorted(name for group in groups for name in group), CIRCLE_FOR_NOW)

    def test_the_package_keeps_its_import_directions(self):
        texts = package_texts()
        found = check_imports(texts, DOMAINS, KNOWN)
        self.assertEqual(found, [], '\n' + '\n'.join(found))
        names = [path.removesuffix('.py').removesuffix('/__init__').replace('/', '.')
                 for path in texts if path != '__init__.py']
        self.assertCountEqual([name for modules in DOMAINS.values() for name in modules], names)


if __name__ == '__main__':
    unittest.main()
