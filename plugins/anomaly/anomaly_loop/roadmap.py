"""The roadmap: the rows of `.anomaly/roadmap.md` read from its markdown tables, and the `roadmap` command (ADR-0103).

The file is parsed again on every run (no cache). A table is read when its header has an `ID` column; the columns
are found by header name. Other columns, other text and tables with no `ID` column are ignored, except that the
`Unit` cells of every table name units. Tables in fenced code and in HTML comments are not read; rows cut off from
their table are a problem. Run in a linked worktree, the command reads the file and the work units of the main
checkout, where `.anomaly/` lives.
`roadmap check` reports the problems of the tables, of the row IDs and of the `Depends on` links, one line each.
It then warns, one line each, on a finished unit that no `Unit` cell names, on an `in-unit` row whose units are all
finished and on an `mr.md` that cannot be read. With no problem it lists the rows that can start. With `--graph`
it prints no warning line, and with no problem only a Mermaid diagram of the linked open rows. It exits 0 with no
problem (or no file) and 1 with at least one, whatever the warnings (errors exit 2 through the CLI's own
handling)."""
import re
from typing import NamedTuple

from . import files, gitrepo, mr_state, progress
from .files import printable
from .graph import blocker_cycle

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

CUT_BY_LINE = 'the line under the table does not start with |, so it and the rows below it are not read'
CUT_OFF = 'the row is cut off from the table above, so it and the rows below it are not read'

UNESCAPED_PIPE = re.compile(r'(?<!\\)\|')
ALIGNMENT_CELL = re.compile(r':?-+:?')
FENCE = re.compile(r' {0,3}(`{3,}|~{3,})(.*)')
COMMENT = re.compile(r' {0,3}<!--')
# A heading, list item, quote, thematic break or HTML comment or tag: each ends a table in markdown.
BLOCK_START = re.compile(r' {0,3}(?:#{1,6}(?:\s|$)|[-*+]\s|\d{1,9}[.)]\s|>|(?:-{3,}|\*{3,}|_{3,})\s*$|<[!/?A-Za-z])')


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


def skipped_lines(lines):
    """The indexes of the lines of the fenced code blocks and of the HTML comment blocks, their first and last
    lines included; whichever opens first holds the other. A fence or comment that is never closed is none, so no
    table after it is lost; `ticket_lines.fenced`, the other fence scanner, hides the rest of the file there."""
    skipped = set()
    unclosed = {}   # fence mark: the shortest opener that found no close; a later one as long finds none either
    comments_close = True   # False once a comment found no close: no later one finds one
    for start, line in enumerate(lines):
        if start in skipped:
            continue
        comment = COMMENT.match(line)
        if comment and comments_close:
            for end in range(start, len(lines)):
                if '-->' in (lines[end] if end > start else line[comment.end():]):
                    skipped.update(range(start, end + 1))
                    break
            else:
                comments_close = False
        opened = FENCE.match(line)
        if not opened or (opened[1][0] == '`' and '`' in opened[2]):
            continue
        if len(opened[1]) >= unclosed.get(opened[1][0], len(opened[1]) + 1):
            continue
        for end in range(start + 1, len(lines)):
            closed = FENCE.match(lines[end])
            if closed and closed[1].startswith(opened[1]) and not closed[2].strip():
                skipped.update(range(start, end + 1))
                break
        else:
            unclosed[opened[1][0]] = len(opened[1])
    return skipped


def table_blocks(lines, skipped):
    """[(first line number, [lines])] of each run of consecutive lines that start with `|`, outside the `skipped`
    lines (skipped_lines)."""
    blocks = []
    run = None
    for number, line in enumerate(lines, 1):
        if number - 1 not in skipped and line.lstrip().startswith('|'):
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
    count of rows is the count of table lines under the alignment row. A line with no leading `|` directly under
    a table is one problem, and so is each later run of rows with no alignment row and no `ID` or `Unit` header."""
    rows, problems = [], []
    lines = text.splitlines()
    skipped = skipped_lines(lines)
    below_table = False   # a table with an `ID` column is above, with no other table since
    cut_line = None       # the index of the CUT_BY_LINE line since the last block
    for first, block in table_blocks(lines, skipped):
        header = split_cells(block[0])
        last = first + len(block) - 1
        aligned = len(block) > 1 and is_alignment_row(split_cells(block[1]))
        same_cut = cut_line is not None and all(line.strip() for line in lines[cut_line:first - 1])
        cut_line = None
        if 'ID' not in header:
            if aligned or 'Unit' in header:
                below_table = False
            elif below_table and not same_cut:
                problems.append(Problem(first, CUT_OFF))
            continue
        below_table = False
        if not aligned or len(split_cells(block[1])) != len(header):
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
        below_table = True
        if last < len(lines) and lines[last].strip() and last not in skipped and not BLOCK_START.match(lines[last]):
            problems.append(Problem(last + 1, CUT_BY_LINE))
            cut_line = last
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
    return label.replace('#', '#35;').replace('"', '#quot;').replace('`', '')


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


def unit_cells(text):
    """The names in the `Unit` cells of every table, one with no `ID` column or no alignment row included."""
    names = set()
    lines = text.splitlines()
    for _, block in table_blocks(lines, skipped_lines(lines)):
        header = split_cells(block[0])
        if 'Unit' not in header:
            continue
        index = header.index('Unit')
        for line in block[1:]:
            cells = split_cells(line)
            if index < len(cells):
                names.update(map(unit_name, comma_list(cells[index])))
    return names


def finished_units(root):
    """{unit name: finished} of the work-unit folders of `root`, in name order. A unit is finished when its mr.md
    has a `Ready:` or a `Merged:` line; the value is None when mr.md cannot be read."""
    units = {}
    for folder in progress.unit_folders(root):
        try:
            state = mr_state.read_state(folder / mr_state.STATE_FILE)
        except progress.READ_ERRORS:
            units[folder.name] = None
            continue
        units[folder.name] = mr_state.READY_LABEL in state or mr_state.MERGED_LABEL in state
    return units


def unit_warnings(rows, named, units):
    """The warning texts: each `in-unit` row whose units are all finished, then each unit (finished_units) that
    cannot be read or that is finished and not in `named`."""
    warnings = []
    for row in rows:
        if row.status == 'in-unit' and row.units and all(units.get(name) for name in row.units):
            subject = 'its unit is' if len(row.units) == 1 else 'its units are'
            warnings.append(f'{row.id} is in-unit, but {subject} finished')
    for name, finished in units.items():
        if finished is None:
            warnings.append(f'unit {name}: {mr_state.STATE_FILE} cannot be read')
        elif finished and name not in named:
            warnings.append(f'unit {name} is finished, but no roadmap row names it')
    return warnings


def main_root(args):
    """The main checkout, where `.anomaly/` lives."""
    repo = gitrepo.repo_for(args.repo)
    return gitrepo.shared_root(repo, repo)


def roadmap_text(root):
    """The text of the roadmap file under `root`, or None when it has none."""
    path = root / ROADMAP_FILE
    return files.read_input(path) if path.is_file() else None


def register(commands, common):
    command = commands.add_parser('roadmap', help='read the roadmap table of .anomaly/roadmap.md')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    check = actions.add_parser('check', parents=[common],
                               help='report the problems of the roadmap table (exit 1 when there is one) and warn '
                                    'on finished work it misses, or list the rows that can start')
    check.add_argument('--repo', help=gitrepo.REPO_HELP)
    check.add_argument('--graph', action='store_true',
                       help='with no problem, print only a Mermaid diagram of the linked open rows')
    check.set_defaults(handler=run_check)


def run_check(args, environ):
    root = main_root(args)
    text = roadmap_text(root)
    if text is None:
        print(NO_ROADMAP)
        return 0
    table = read_table(text)
    problems = table.problems + id_problems(table.rows) + cycle_problems(table.rows)
    if args.graph and not problems:
        print(printable('\n'.join(graph_lines(table.rows))))
        return 0
    warnings = unit_warnings(table.rows, unit_cells(text), finished_units(root))
    for problem in problems:
        print(printable(f'{ROADMAP_FILE}:{problem.line}: {problem.text}'))
    if not args.graph:
        for warning in warnings:
            print(printable(f'warning: {warning}'))
    if not problems:
        print(printable(f"can start: {', '.join(row.id for row in startable_rows(table.rows)) or 'none'}"))
    print(f'roadmap check: {len(table.rows)} rows, {len(problems)} problems, {len(warnings)} warnings')
    return 1 if problems else 0
