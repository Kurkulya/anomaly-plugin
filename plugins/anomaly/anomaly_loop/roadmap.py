"""The roadmap: the rows of `.anomaly/roadmap.md` read from its markdown tables, and the `roadmap` command (ADR-0103).

The file is parsed again on every run (no cache). A table is read when its header has an `ID` column; the columns
are found by header name and any other column, any text outside tables and any table with no `ID` column is
ignored. Run in a linked worktree, the command reads the file of the main checkout, where `.anomaly/` lives.
`roadmap check` exits 0 with no problem and 1 with at least one (errors exit 2 through the CLI's own handling)."""
import re
from typing import NamedTuple

from . import files, gitrepo

ROADMAP_FILE = '.anomaly/roadmap.md'
STATUSES = ('idea', 'planned', 'in-unit', 'done', 'dropped')
REQUIRED_COLUMNS = ('Status', 'Depends on')
EMPTY_CELL = '—'
UNITS_PREFIX = '.anomaly/'
NO_ROADMAP = f'no roadmap: {ROADMAP_FILE} not found'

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


def roadmap_text(args):
    """The text of the main checkout's roadmap file, or None when it has none."""
    repo = gitrepo.repo_for(args.repo)
    path = gitrepo.shared_root(repo, repo) / ROADMAP_FILE
    return files.read_input(path) if path.is_file() else None


def register(commands, common):
    command = commands.add_parser('roadmap', help='read the roadmap table of .anomaly/roadmap.md')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    check = actions.add_parser('check', parents=[common],
                               help='report the problems of the roadmap table (exit 1 when there is one)')
    check.add_argument('--repo', help=gitrepo.REPO_HELP)
    check.set_defaults(handler=run_check)


def run_check(args, environ):
    text = roadmap_text(args)
    if text is None:
        print(NO_ROADMAP)
        return 0
    table = read_table(text)
    for problem in table.problems:
        print(f'{ROADMAP_FILE}:{problem.line}: {problem.text}')
    print(f'roadmap check: {len(table.rows)} rows, {len(table.problems)} problems, 0 warnings')
    return 1 if table.problems else 0
