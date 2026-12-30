"""Reading and cleaning helpers for Claude Code transcripts: the transcript files of a session and their entries,
the `.meta.json` files and file stamps, the blocks of a message, the ids of tool calls and results, the redaction
of prompt text and the shape of a shell command."""
import json
import re

from ... import files
from ...privacy import BEARER, CREDENTIAL, EMAIL, SECRET_KEYWORD, URL_QUERY

INTERRUPT_PREFIX = '[Request interrupted by user'


# ---------- reading ----------

def iter_entries(path):
    with files.open_text(path) as f:
        for line in f:
            if not line.strip() or line.startswith('{"type":"file-history-'):
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                yield entry


def subagent_files(main):
    """The subagent transcripts of the main transcript `main` (`<project>/<session>/subagents/agent-*.jsonl`),
    sorted."""
    return sorted((main.parent / main.stem / 'subagents').glob('agent-*.jsonl'))


def list_sessions(root):
    """Yield (project_dir_name, main_transcript, [subagent transcripts])."""
    for project in sorted(p for p in root.iterdir() if p.is_dir()):
        for main in sorted(project.glob('*.jsonl')):
            yield project.name, main, subagent_files(main)


def meta_path(spawn):
    """The `.meta.json` file beside the transcript `spawn` of a subagent."""
    return spawn.with_suffix('.meta.json')


def load_json(path, default):
    try:
        return json.loads(files.read_text(path))
    except (OSError, ValueError):
        return default


def content_blocks(message):
    content = message.get('content') if isinstance(message, dict) else None
    if isinstance(content, str):
        return [{'type': 'text', 'text': content}]
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def result_text(block):
    content = block.get('content')
    if isinstance(content, list):
        content = '\n'.join(b.get('text', '') for b in content if isinstance(b, dict))
    return content.lstrip() if isinstance(content, str) else ''


def result_id(block):
    """The `tool_use_id` of a tool result, or None when it is not a string."""
    call_id = block.get('tool_use_id')
    return call_id if isinstance(call_id, str) else None


def call_id_of(block):
    """The `id` of a `tool_use` block, or None when it is not a string."""
    call_id = block.get('id')
    return call_id if isinstance(call_id, str) else None


def new_tool_uses(message, seen):
    """Yield `(call id, name, block)` for each `tool_use` block of `message` whose id is not in `seen`, which the
    caller fills between the yields. A block with no text id gets a new object as its id, and a name that is not text
    or is empty is `unknown`."""
    for block in content_blocks(message):
        if block.get('type') != 'tool_use':
            continue
        call_id = call_id_of(block)
        if call_id is None:
            call_id = object()   # its own call: no other block and no result can match it
        if call_id in seen:
            continue
        name = block.get('name')
        yield call_id, name if isinstance(name, str) and name else 'unknown', block


def file_stamp(path):
    stat = path.stat()
    return [stat.st_mtime_ns, stat.st_size]


# ---------- redaction and command shapes ----------

LONG_RUN = re.compile(r'[A-Za-z0-9+/=_-]{20,}')
WORDY_RUN = re.compile(r'[a-z]+(?:[-/_][a-z]+)+')
HEX_ID = re.compile(r'(?<![A-Za-z0-9])(?=[0-9a-f]*\d)[0-9a-f]{7,}(?![A-Za-z0-9])')
NUMBER = re.compile(r'(?<![A-Za-z0-9])\d+')
# NAME=$(...) as a word: the command substitution (one level of nesting, or unclosed to the end of
# the line) is the variable's value, not the command, so the shape keeps only NAME=<str>.
SUBSTITUTED_VALUE = re.compile(r'(?<!\S)([A-Za-z_][A-Za-z0-9_]*=)\$\((?:[^()]|\([^()]*\))*(?:\)|$)')


def scrub_runs(text, placeholder):
    """Replace 20+ char base64/hex-like runs; keep readable kebab-case words and paths."""
    return LONG_RUN.sub(
        lambda m: m.group(0) if WORDY_RUN.fullmatch(m.group(0)) else placeholder, text)


def redact(text):
    text = BEARER.sub('bearer <redacted>', text)
    text = SECRET_KEYWORD.sub(lambda m: m.group(1) + ' <redacted>', text)
    text = CREDENTIAL.sub('<redacted>', text)
    text = URL_QUERY.sub(r'\1?<query>', text)
    text = EMAIL.sub('<email>', text)
    return scrub_runs(text, '<redacted>')


def normalize_atom(word):
    word = scrub_runs(word, '<id>')
    word = HEX_ID.sub('<id>', word)
    return NUMBER.sub('<id>', word)


def normalize_path(word):
    parts = [p for p in word.replace('\\', '/').split('/') if p]
    prefix = '/' if word.startswith(('/', '\\')) else ''
    return f'{prefix}{normalize_atom(parts[0]) if parts else ""}/<path>'


def normalize_word(word):
    env = re.match(r'([A-Za-z_][A-Za-z0-9_]*)=', word)
    if env:
        return env.group(1) + '=<str>'
    if word.startswith('-'):
        name, sep, _ = word.partition('=')
        return normalize_atom(name) + ('=<str>' if sep else '')
    if '/' in word or '\\' in word:
        return normalize_path(word)
    return normalize_atom(word)


def normalize_shape(command):
    """First three words of the first simple command, with values replaced by placeholders."""
    if not isinstance(command, str) or not command.strip():
        return ''
    line = command.strip().splitlines()[0]
    line = re.sub(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'', '<str>', line)
    line = re.sub(r'["\'].*$', '<str>', line)
    line = SUBSTITUTED_VALUE.sub(r'\1<str>', line)
    while True:
        stripped = re.match(r'\s*cd\s+\S+\s*(?:&&|;)\s*(.*)$', line)
        if not stripped:
            break
        line = stripped.group(1)
    line = re.split(r'&&|\|\||;|\|', line, maxsplit=1)[0]
    return ' '.join(normalize_word(w) for w in line.split()[:3])
