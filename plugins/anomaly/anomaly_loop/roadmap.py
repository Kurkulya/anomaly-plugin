"""The roadmap: the rows of `.anomaly/roadmap.md` read from its markdown tables, and the `roadmap` command (ADR-0103).

The file is parsed again on every run (no cache). A table is read when its header has an `ID` column; the columns
are found by header name and any other column, any text outside tables and any table with no `ID` column is
ignored. Run in a linked worktree, the command reads the file of the main checkout, where `.anomaly/` lives.
`roadmap check` reports the problems of the tables, of the row IDs and of the `Depends on` links, one line each.
With no problem it lists the rows that can start; with `--graph` it prints a Mermaid diagram of the linked open
rows instead. It exits 0 with no problem (or no file) and 1 with at least one (errors exit 2 through the CLI's own
handling)."""
import re
from typing import NamedTuple

from . import files, gitrepo
from .check import blocker_cycle

ROADMAP_FILE = '.anomaly/roadmap.md'
STATUSES = ('idea', 'planned', 'in-unit', 'done', 'dropped')
REQUIRED_COLUMNS = ('Status', 'Depends on')
EMPTY_CELL = '—'
UNITS_PREFIX = '.anomaly/'
NO_ROADMAP = f'no roadmap: {ROADMAP_FILE} not found'
CLOSED_STATUSES = ('done', 'dropped')   # every other row is open
STARTABLE_STATUSES = ('idea', 'planned')
NO_GRAPH_LINK = 'roadmap graph: no open row has a link'
GRAPH_TITLE_CHARS = 40
CAN_START_CLASS, IN_UNIT_CLASS, WAITING_CLASS = 'canStart', 'inUnit', 'waiting'
GRAPH_STYLES = {CAN_START_CLASS: 'fill:#d4edda,color:#000', IN_UNIT_CLASS: 'fill:#cce5ff,color:#000',
                WAITING_CLASS: 'fill:#eeeeee,color:#000'}

UNESCAPED_PIPE = re.compile(r'(?<!\\)\|')
ALIGNMENT_CELL = re.compile(r':?-+:?')


class Row(NamedTuple):
    line: int          # 1-based line of the row in the file
    id: str
    status: str
    depends_on: list
    parent: str
    units: list
    title: str
    evidence: str


class Problem(NamedTuple):
    line: int
    text: str


class Roadmap(NamedTuple):
    rows: list
    problems: list


def split_cells(line):
    """The raw cells of a table line: the outer pipes dropped, an escaped pipe (`\\|`) kept inside its cell."""
    text = line.strip()[1:]
    if text.endswith('|') and not text.endswith('\\|'):
        text = text[:-1]
    return [cell.strip() for cell in UNESCAPED_PIPE.split(text)]


def cell_text(cell):
    """A cell's value: `\\|` is `|`, and a cell holding only `—` is empty."""
    text = cell.replace('\\|', '|')
    return '' if text == EMPTY_CELL else text


def comma_list(cell):
    return [part.strip() for part in cell_text(cell).split(',') if part.strip()]


def unit_name(value):
    """A `Unit` value without backticks, a leading `.anomaly/` or a trailing `/`."""
    name = value.strip('`').strip()
    if name.startswith(UNITS_PREFIX):
        name = name[len(UNITS_PREFIX):]
    return name.rstrip('/')


def is_alignment_row(cells):
    return all(ALIGNMENT_CELL.fullmatch(cell) for cell in cells)


def table_blocks(lines):
    """[(first line number, [lines])] of each run of consecutive lines that start with `|`."""
    blocks = []
    run = None
    for number, line in enumerate(lines, 1):
        if line.lstrip().startswith('|'):
            if run is None:
                run = (number, [])
                blocks.append(run)
            run[1].append(line)
        else:
            run = None
    return blocks


def make_row(number, cells, columns):
    def at(name):
        index = columns.get(name)
        return cells[index] if index is not None and index < len(cells) else ''
    return Row(number, cell_text(at('ID')), cell_text(at('Status')), comma_list(at('Depends on')),
               cell_text(at('Parent')), [name for name in map(unit_name, comma_list(at('Unit'))) if name],
               cell_text(at('Title')), cell_text(at('Evidence')))


def read_table(text):
    """The rows of every table with an `ID` column, and the problems found while reading them.

    A row of such a table is a row of the result whatever its cell count (a missing cell reads as empty), so the
    count of rows is the count of table lines under the alignment row."""
    rows, problems = [], []
    for first, block in table_blocks(text.splitlines()):
        header = split_cells(block[0])
        if 'ID' not in header:
            continue
        if len(block) < 2 or not is_alignment_row(split_cells(block[1])) or len(split_cells(block[1])) != len(header):
            problems.append(Problem(first, 'the table has an ID column but no alignment row'))
            continue
        columns = {}
        for index, name in enumerate(header):
            columns.setdefault(name, index)
        for name in REQUIRED_COLUMNS:
            if name not in columns:
                problems.append(Problem(first, f'the table has an ID column but no {name} column'))
        for offset, line in enumerate(block[2:], 2):
            number = first + offset
            cells = split_cells(line)
            row = make_row(number, cells, columns)
            rows.append(row)
            if len(cells) != len(header):
                problems.append(Problem(number, f'the row has {len(cells)} cells, the table has {len(header)} columns'))
            elif 'Status' in columns and row.status not in STATUSES:
                problems.append(Problem(number, f"status '{row.status}' is not one of {', '.join(STATUSES)}"))
    return Roadmap(rows, problems)


def read_rows(text):
    """The rows of the roadmap text, each with its line number."""
    return read_table(text).rows


def id_problems(rows):
    """The problems of the row IDs: an empty ID, an ID used before and a `Depends on` ID with no row."""
    ids = {row.id for row in rows}
    first_lines, problems = {}, []
    for row in rows:
        if not row.id:
            problems.append(Problem(row.line, 'the ID cell is empty'))
        elif row.id in first_lines:
            problems.append(Problem(row.line, f"ID '{row.id}' is already used on line {first_lines[row.id]}"))
        else:
            first_lines[row.id] = row.line
        problems.extend(Problem(row.line, f"Depends on ID '{name}' has no row")
                        for name in row.depends_on if name not in ids)
    return problems


def cycle_problems(rows):
    """One problem for each row, in file order, that is in a dependency cycle no earlier problem names. Rows with
    the same ID count as one row with all their links."""
    graph = {}
    for row in rows:
        graph.setdefault(row.id, []).extend(row.depends_on)
    problems, named = [], set()
    for row in rows:
        path = None if row.id in named else blocker_cycle(graph, row.id)
        if path:
            problems.append(Problem(row.line, f"dependency cycle: {' -> '.join(path)}"))
            named.update(path)
    return problems


def startable_rows(rows):
    """The rows that can start, in file order. Needs rows with no ID or link problem."""
    statuses = {row.id: row.status for row in rows}
    return [row for row in rows if row.status in STARTABLE_STATUSES
            and all(statuses[name] in CLOSED_STATUSES for name in row.depends_on)]


def node_label(row):
    title = row.title
    if len(title) > GRAPH_TITLE_CHARS:
        title = title[:GRAPH_TITLE_CHARS] + '…'
    label = f'{row.id}: {title}' if title else row.id
    return label.replace('"', '#quot;').replace('`', '')


def graph_lines(rows):
    """The Mermaid diagram of the open rows that have a link to another open row, as lines; the one `NO_GRAPH_LINK`
    line when there is no such link. Needs rows with no ID or link problem."""
    open_rows = {row.id: row for row in rows if row.status not in CLOSED_STATUSES}
    links = [(name, row.id) for row in open_rows.values() for name in dict.fromkeys(row.depends_on)
             if name in open_rows]
    if not links:
        return [NO_GRAPH_LINK]
    linked = {row_id for link in links for row_id in link}
    drawn = [row for row in open_rows.values() if row.id in linked]
    nodes = {row.id: f'n{number}' for number, row in enumerate(drawn, 1)}
    startable = {row.id for row in startable_rows(rows)}
    lines = ['graph LR']
    lines += [f'  {nodes[row.id]}["{node_label(row)}"]' for row in drawn]
    lines += [f'  {nodes[before]} --> {nodes[after]}' for before, after in links]
    for row in drawn:
        kind = (CAN_START_CLASS if row.id in startable
                else IN_UNIT_CLASS if row.status == 'in-unit' else WAITING_CLASS)
        lines.append(f'  class {nodes[row.id]} {kind}')
    lines += [f'  classDef {name} {style}' for name, style in GRAPH_STYLES.items()]
    return lines


def roadmap_text(args):
    """The text of the main checkout's roadmap file, or None when it has none."""
    repo = gitrepo.repo_for(args.repo)
    path = gitrepo.shared_root(repo, repo) / ROADMAP_FILE
    return files.read_input(path) if path.is_file() else None


def register(commands, common):
    command = commands.add_parser('roadmap', help='read the roadmap table of .anomaly/roadmap.md')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    check = actions.add_parser('check', parents=[common],
                               help='report the problems of the roadmap table (exit 1 when there is one), '
                                    'or list the rows that can start')
    check.add_argument('--repo', help=gitrepo.REPO_HELP)
    check.add_argument('--graph', action='store_true',
                       help='with no problem, print only a Mermaid diagram of the linked open rows')
    check.set_defaults(handler=run_check)


def run_check(args, environ):
    text = roadmap_text(args)
    if text is None:
        print(NO_ROADMAP)
        return 0
    table = read_table(text)
    problems = table.problems + id_problems(table.rows) + cycle_problems(table.rows)
    if args.graph and not problems:
        print('\n'.join(graph_lines(table.rows)))
        return 0
    for problem in problems:
        print(f'{ROADMAP_FILE}:{problem.line}: {problem.text}')
    if not problems:
        print(f"can start: {', '.join(row.id for row in startable_rows(table.rows)) or 'none'}")
    print(f'roadmap check: {len(table.rows)} rows, {len(problems)} problems, 0 warnings')
    return 1 if problems else 0
