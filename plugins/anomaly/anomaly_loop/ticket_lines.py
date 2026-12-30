"""ticket_lines: the shapes of ticket lines, and the reading and changing of the lines of a text. It works on
text in memory only: it reads and writes no file.
"""
import re

from .constants import KEY_LINE_CORE, PROOF_KINDS, TICKET_NUMBER_DIGITS, TICKET_START_UNKNOWN

LINE_ORDER = ('Status', 'Metrics', 'Built', 'Reviewed', 'Verified', 'Green', 'Red', 'Red-changed', 'Proof', 'Result')
HEADER_KEYS = (KEY_LINE_CORE, 'Covers', 'Blocked by', 'Tests', 'Model')   # where a line goes when none before it exists
SHOWN_KEYS = ('Status', 'Blocked by', 'Covers', KEY_LINE_CORE, 'Tests', 'Model', 'Repro', 'Base', 'Built', 'Reviewed', 'Verified',
              'Green', 'Red', 'Red-changed', 'Proof')   # Base: the work unit's integration branch, which build reads here;
                                      # KEY_LINE_CORE marks the slot of the key line, shown under the `key_line` name
METRIC_COUNTS = (('full suites', 'suites'), ('type-checks', 'type_checks'), ('reviewer passes', 'reviewer_passes'),
                 ('High', 'high'), ('fix rounds', 'fix_rounds'), ('changed lines', 'changed_lines'))   # Metrics: label, count
BOM = chr(0xFEFF)   # a byte order mark; written as a code point so the file holds no invisible character
BEHAVIOUR, LOOK, MEASURE, DOCS = PROOF_KINDS  # unpacked, so the words keep one owner; a changed length fails here;
                                              # the order is behaviour, look, measure, docs
PROOF_LINE_KINDS = (LOOK, MEASURE)          # the kinds a `Proof:` line proves: behaviour has `Red:`, docs needs no line
PROOF_WAVE = 'wave'                         # an old `Proof: look wave <n>` line: a look proof still open, read, never written

LINE_SPLIT = re.compile(r'(\r\n|\n|\r)')
FENCE = re.compile(r'\s{0,3}(`{3,}|~{3,})')
NUMBERED_TITLE = re.compile(rf'#\s*[0-9]{{{TICKET_NUMBER_DIGITS}}}:\s*(.+?)\s*$')
HEADING = re.compile(r'#\s+(\S.*?)\s*$')
STATUS_WORD = re.compile(r'[\w-]+')
AC_ID = re.compile(r'AC-\d+')
AMEND_TARGET = re.compile(r'(?:AC|D|T)-\d+')
AMENDED_LINE = re.compile(r'(\s*)Amended \d{4}-\d{2}-\d{2}\b')
CHECKBOX_MARK = r'[ xX]'   # the mark inside an AC checkbox `[ ]`: open, or ticked in either case
CHECKBOX = re.compile(rf'(\s*[-*+]\s+\[)({CHECKBOX_MARK})(\]\s*\**AC-(\d+)(?!\d))')
AC_TAG = rf' \[({"|".join(PROOF_KINDS)})\]'   # the proof-kind tag after an AC id, one space after it (group 1: the kind)
AC_KIND = re.compile(rf'{CHECKBOX.pattern}{AC_TAG}:')   # group 5: the tag of an AC copy, as in stories.md
STARTED = re.compile(r'\bstarted\s+(\d{4}-\d{2}-\d{2}(?: \d{2}:\d{2})?)')
UNKNOWN_START = re.compile(rf'\bstarted\s+{re.escape(TICKET_START_UNKNOWN)}\b')
OPEN_ITEMS = re.compile(r'\bOpen(?:\s*\([^)]*\))?:\s*(.+)$')
BLOCKER_NUMBER = re.compile(rf'\b([0-9]{{{TICKET_NUMBER_DIGITS}}})\b')
BLOCKED_UNREADABLE = 'is not only two-digit ticket numbers (NN)'   # the end of every message about an unreadable Blocked by: value
TOUCH_NOTE = re.compile(r'\([^()]*\)')   # a bracketed note with no bracket inside it
TOUCH_WORD = re.compile(r'(`?)([\w.\-/]+)\1')   # a word, with the backticks around it when it has them


# ---------- lines ----------

class Lines(list):
    """The lines of a text as [body, ending] pairs; `bom` is a byte order mark that began the text."""
    bom = ''


def split_lines(text):
    """The lines of `text` with their own endings; join_lines gives `text` back."""
    bom = BOM if text.startswith(BOM) else ''
    parts = LINE_SPLIT.split(text[len(bom):])
    lines = Lines([parts[i], parts[i + 1] if i + 1 < len(parts) else ''] for i in range(0, len(parts), 2))
    if lines and lines[-1] == ['', '']:
        lines.pop()
    lines.bom = bom
    return lines


def join_lines(lines):
    return lines.bom + ''.join(body + end for body, end in lines)


def fenced(lines):
    """Indexes of the lines inside a fenced code block, fence lines included. A fence is three or
    more backticks or tildes; it ends at a line of only that character, at least as long."""
    inside, marker = set(), None
    for index, (body, _) in enumerate(lines):
        match = FENCE.match(body)
        if marker is None:
            if match:
                marker = match.group(1)
                inside.add(index)
            continue
        inside.add(index)
        if match and set(body.strip()) == {marker[0]} and len(body.strip()) >= len(marker):
            marker = None
    return inside


def label(key):
    """Matches a header line of this key, plain or bold; group 1 is the label, group 2 the value."""
    return re.compile(rf'(\*\*{re.escape(key)}:\*\*|{re.escape(key)}:)[ \t]*(.*?)[ \t]*$')


def find_lines(lines, key):
    """Indexes of every line of this key outside fenced code blocks, in file order."""
    pattern, skip = label(key), fenced(lines)
    return [index for index, (body, _) in enumerate(lines) if index not in skip and pattern.match(body)]


def where(lines, key):
    """The 1-based number of the first line of this key."""
    return find_lines(lines, key)[0] + 1


COPIED_HEAD = re.compile(r'- [DT]-\d+:')   # the first line of a copied decision or term block


def copied_blocks(lines):
    """The blocks a ticket copies, in file order, as (first, end) line indexes, `end` one past the last
    line: a `- D-n:` or `- T-n:` line with the indented `Amended` lines right under it, or an AC checkbox
    line with the `Amended` lines right under it, indented or not (as `ticket_write.amend` writes them). Lines
    inside fenced code blocks are not copies."""
    skip, blocks, under_ac = fenced(lines), [], False
    for index, (body, _) in enumerate(lines):
        if index in skip:
            continue
        if blocks and blocks[-1][1] == index and (under_ac or body[:1].isspace()) and AMENDED_LINE.match(body):
            blocks[-1][1] = index + 1
        elif COPIED_HEAD.match(body) or CHECKBOX.match(body):
            blocks.append([index, index + 1])
            under_ac = not COPIED_HEAD.match(body)
    return [tuple(block) for block in blocks]


def value_of(lines, key):
    """The first value of this key, or None when the file has no such line."""
    found = find_lines(lines, key)
    return label(key).match(lines[found[0]][0]).group(2) if found else None


def values_of(lines, key):
    pattern = label(key)
    return tuple(pattern.match(lines[index][0]).group(2) for index in find_lines(lines, key))


def line_ending(lines):
    return next((end for _, end in lines if end), '\n')


def insert_after(lines, index, body):
    """Insert one line after lines[index]. It takes that line's ending; when that line is the last
    one and has none, it gets the file's ending and the new line has none, so a missing final
    newline stays missing."""
    end = lines[index][1]
    if not end:
        lines[index][1] = line_ending(lines)
    lines.insert(index + 1, [body, end])


def anchor(lines, key):
    """The index after which a new line of this key goes: the last line of a key at or before it in
    LINE_ORDER, else the last header line, else the title."""
    before = LINE_ORDER[:LINE_ORDER.index(key) + 1] if key in LINE_ORDER else ()
    for keys in (before, HEADER_KEYS):
        found = [index for name in keys for index in find_lines(lines, name)]
        if found:
            return max(found)
    return 0


def put_line(lines, key, value):
    """Set the key's line to `value`: the first existing line keeps its label shape and ending;
    otherwise a plain line is added."""
    found = find_lines(lines, key)
    if found:
        set_value(lines, found[0], key, value)
    elif lines:
        insert_after(lines, anchor(lines, key), f'{key}: {value}')
    else:
        lines.append([f'{key}: {value}', ''])


def set_value(lines, index, key, value):
    """Rewrite the value of the key's line at `index`; its label shape and ending stay."""
    body = lines[index][0]
    match = label(key).match(body)
    gap = body[match.end(1):match.start(2)] or ' '
    lines[index][0] = body[:match.end(1)] + gap + value


def add_line(lines, key, value):
    insert_after(lines, anchor(lines, key), f'{key}: {value}')


def remove_lines(lines, key):
    """Delete every line of this key outside fenced code blocks. When the last line of a file with no
    final newline goes, the line before it becomes the last and has no ending either."""
    for index in reversed(find_lines(lines, key)):
        end = lines[index][1]
        del lines[index]
        if not end and index > 0 and index == len(lines):
            lines[index - 1][1] = ''


def item_block(lines, item_id):
    """(first, last, indent) of the list item `item_id` (AC-n, D-n, T-n) in a file's lines, or None when it has no
    such line: `last` is the line of its last `Amended` line (or `first`), `indent` what a line written after `last`
    takes: two spaces under a D-n or T-n, else that of the last `Amended` line (none under an AC-n with none).
    Under a D-n or T-n the walk stops at the first unindented line, so the block is what `copied_blocks` copies."""
    item, skip = re.compile(rf'\s*[-*+]\s+(?:\[{CHECKBOX_MARK}\]\s*)?\**{re.escape(item_id)}(?!\d)'), fenced(lines)
    first = next((index for index, (body, _) in enumerate(lines) if index not in skip and item.match(body)), None)
    if first is None:
        return None
    is_ac = item_id.startswith('AC-')
    last, indent = first, ''
    while last + 1 < len(lines) and last + 1 not in skip and (older := AMENDED_LINE.match(lines[last + 1][0])):
        if not is_ac and not older.group(1):
            break
        last, indent = last + 1, older.group(1)
    return first, last, indent if is_ac else '  '
