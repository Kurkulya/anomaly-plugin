"""Claude Code JSONL transcript importer (Plug 3).

Streams Claude Code transcripts (<projects>/<project>/<session>.jsonl, plus
<session>/subagents/agent-*.jsonl rolled into their parent) and returns pure
per-session summary rows with `'host': 'claude'` plus redacted human prompts.

Counting rules: one API call is written as several entries sharing message.id,
so usage is de-duplicated by (file, message.id) with the MAX of each field; an
entry with no non-empty string message.id is de-duplicated by its uuid instead.
A tool call with no string id is its own call.
Tools, skills, friction and time cover the main file and its subagents; prompts,
slash commands, titles, branches and cwd come from the main file only.

Tool trigrams (`tool_trigrams`: the top MAX_TRIGRAMS runs of three consecutive
tool uses, written `A>B>C`) are counted per transcript, in the order the tools
were first used, and added up over the main file and its subagents: a trigram
never spans two files.

`reply_min` estimates the minutes the user spent replying, from the main file
only. A wait runs from a stop (the last assistant, tool-result or interrupt entry)
to the first typed message after it; an answered question dialog adds the wait
from its tool call to its result. Each wait counts at most REPLY_WAIT_SECONDS.

`approvals` counts, over the main file and its subagents, the tool calls whose
result records a click of the user in `permissionDecision`, each once per session.
It is None when there are tool results and none records a decision.
"""
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
import json
from pathlib import Path
import re
from typing import Any

from ...constants import (ACTIVE_GAP_SECONDS, LATE_RESUME_SECONDS, LONG_PROMPT_FACTORS,
                          LONG_PROMPT_PRICES, LONG_PROMPT_TOKENS, MODEL_FACTORS, PRICE_PARTS, PRICES,
                          REPLY_WAIT_SECONDS, SKILL_AGENTS)

# Relative price ratios per token kind (input = 1); only the ratios matter here.
# TODO(VK, revisit 2027-02-28): re-check the weights against current list prices — see ADR-0002
WEIGHTS = {'input': 1, 'cache_write': 1.25, 'cache_read': 0.1, 'output': 5}
USAGE_FIELDS = {'input': 'input_tokens', 'cache_write': 'cache_creation_input_tokens',
                'cache_read': 'cache_read_input_tokens', 'output': 'output_tokens'}
# The two cache write kinds inside `usage.cache_creation`, keyed by their PRICE_PARTS name.
SPLIT_FIELDS = {'cache_write_5m': 'ephemeral_5m_input_tokens', 'cache_write_1h': 'ephemeral_1h_input_tokens'}

MAX_BRANCHES = 20
MAX_SHAPES = 15
MAX_TRIGRAMS = 15
PROMPT_CHARS = 200
PROMPT_SOURCE_CHARS = 2000
REVIEWER_AGENTS = tuple(f'anomaly:{name}' for name in SKILL_AGENTS['review'])
HANDBACK_TOOL = 'SubagentHandback'

COMMAND_NAME = re.compile(r'<command-name>\s*/?([^<\s]+)\s*</command-name>')
INTERRUPT_PREFIX = '[Request interrupted by user'
# The `permissionDecision.source` values of a click of the user; a `reasonType` of `rule` is a saved rule, not a click.
CLICK_SOURCES = ('user_temporary', 'user_permanent', 'user_reject')
NOT_PROMPT_PREFIXES = ('<local-command-', '<bash-', '<system-reminder>')


# ---------- reading ----------

def iter_entries(path):
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            if not line.strip() or line.startswith('{"type":"file-history-'):
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                yield entry


def _parse_ts(value):
    from ...metrics import parse_ts
    return parse_ts(value)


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
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


# ---------- redaction and command shapes ----------

SECRET_KEYWORD = re.compile(r'(?<![A-Za-z])(password|token|secret|bearer)(?![A-Za-z])[^\n]*', re.I)
URL_QUERY = re.compile(r'(https?://[^\s?#]*)\?\S*')
EMAIL = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')
CREDENTIAL = re.compile(r'(?<![A-Za-z])(?:password|passwd|pw|token|secret|api[_-]?key)\s*[:=]\s*\S+', re.I)
BEARER = re.compile(r'(?<![A-Za-z])bearer\s+(?=\S*[\d._~+/=-])\S{8,}', re.I)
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


# ---------- per-session accumulation ----------

def new_bucket():
    return dict.fromkeys(USAGE_FIELDS, 0)


def add_bucket(target, source):
    for key in USAGE_FIELDS:
        target[key] += source[key]


def weighted(bucket):
    return round(sum(WEIGHTS[k] * bucket[k] for k in WEIGHTS), 2)


def with_weighted(bucket):
    return {**bucket, 'weighted': weighted(bucket)}


def bucket_for(table, key):
    return table.setdefault(key, new_bucket())


def model_factor(model, tokens):
    """The price factor of one API call (MODEL_FACTORS, with the long-prompt tier of LONG_PROMPT_FACTORS),
    from the family word in `model` and the call's `tokens` bucket; None for a model with no factor."""
    family = next((name for name in MODEL_FACTORS if name in model.lower()), None)
    if family is None:
        return None
    if long_prompt(tokens):
        return LONG_PROMPT_FACTORS.get(family, MODEL_FACTORS[family])
    return MODEL_FACTORS[family]


def long_prompt(tokens):
    """True when the prompt of a call's `tokens` bucket (input + cache writes + cache reads) is over
    LONG_PROMPT_TOKENS."""
    return tokens['input'] + tokens['cache_write'] + tokens['cache_read'] > LONG_PROMPT_TOKENS


def call_dollars(model, tokens, split):
    """The list-price dollars of one API call per PRICE_PARTS name, from the PRICES row whose key is in
    `model` (LONG_PROMPT_PRICES over LONG_PROMPT_TOKENS of prompt); None for a model with no row. With no
    `split` of the cache writes, all of them are priced at the 5-minute rate."""
    row = next((key for key in PRICES if re.search(rf'(?<![a-z]){key}(?!\d)', model.lower())), None)
    if row is None:
        return None
    rates = LONG_PROMPT_PRICES.get(row, PRICES[row]) if long_prompt(tokens) else PRICES[row]
    split = split or {'cache_write_5m': tokens['cache_write'], 'cache_write_1h': 0}
    counts = {'input': tokens['input'], **split, 'cache_read': tokens['cache_read'], 'output': tokens['output']}
    return {part: counts[part] * rate / 1_000_000 for part, rate in zip(PRICE_PARTS, rates, strict=True)}


class Accumulator:
    def __init__(self):
        self.epochs = []
        self.first = self.last = None
        self.tokens = {'main': {}, 'subagent': {}}
        self.by_skill, self.by_agent = {}, {}
        self.tools, self.skills, self.shapes = Counter(), Counter(), Counter()
        self.trigrams = Counter()
        self.slash = Counter()
        self.questions = self.prompts = 0
        self.branches, self.cwds = [], []
        self.title = self.agent_name = None
        self.interrupts = self.hook_blocks = self.policy_blocks = self.compactions = 0
        self.denial_kinds, self.denial_tools, self.denial_pairs = Counter(), Counter(), Counter()
        self.subagent_meta = []
        self.model_weighted, self.unknown_models = Counter(), Counter()
        self.skipped_entries = self.skipped_spawns = 0
        self.dollars_by_agent, self.dollars_by_model = Counter(), Counter()
        self.dollars_by_part = dict.fromkeys(PRICE_PARTS, 0)
        self.dollars_by_agent_part = {}
        self.late_resumes, self.unknown_spawns = Counter(), Counter()
        self.unsplit_write_calls, self.unpriced_calls = 0, Counter()
        self.reply_seconds = 0
        self.stop = None      # the time of the main file's last stop with no typed reply yet
        self.called = {}      # main file: tool call id -> the time of its call, None once it gave a wait
        self.approved = set()
        self.has_results = self.has_decision = False

    def add_wait(self, start, end):
        if start is not None and end is not None and end >= start:
            self.reply_seconds += min(end - start, REPLY_WAIT_SECONDS)

    def add_ts(self, value):
        epoch = _parse_ts(value)
        if epoch is None:
            return
        self.epochs.append(epoch)
        if self.first is None or epoch < self.first[0]:
            self.first = (epoch, value)
        if self.last is None or epoch > self.last[0]:
            self.last = (epoch, value)

    def add_context(self, entry):
        branch, cwd = entry.get('gitBranch'), entry.get('cwd')
        if branch and branch not in self.branches:
            self.branches.append(branch)
        if cwd and cwd not in self.cwds:
            self.cwds.append(cwd)
        if 'customTitle' in entry:
            self.title = entry['customTitle']
        if 'agentName' in entry:
            self.agent_name = entry['agentName']

    def add_call(self, call, scope):
        add_bucket(bucket_for(self.tokens[scope], call['model']), call['tokens'])
        for table, key in ((self.by_skill, call['skill']), (self.by_agent, call['agent'])):
            if key:
                add_bucket(bucket_for(table, key), call['tokens'])
        if call['agent']:
            factor = model_factor(call['model'], call['tokens'])
            self.model_weighted[call['agent']] += 0 if factor is None else weighted(call['tokens']) * factor
            if factor is None:
                self.unknown_models[call['agent']] += 1
        self.add_dollars(call)

    def add_dollars(self, call):
        dollars = call_dollars(call['model'], call['tokens'], call['split'])
        self.unsplit_write_calls += call['split'] is None and call['tokens']['cache_write'] > 0
        if dollars is None:
            self.unpriced_calls[call['model']] += 1
        else:
            for part, value in dollars.items():
                self.dollars_by_part[part] += value
            self.dollars_by_model[call['model']] += sum(dollars.values())
        # a call with no agent is the main session's, so by_agent sums to the total
        agent = call['agent'] or 'main'
        self.dollars_by_agent[agent] += 0 if dollars is None else sum(dollars.values())
        parts = self.dollars_by_agent_part.setdefault(agent, dict.fromkeys(PRICE_PARTS, 0))
        for part, value in (dollars or {}).items():
            parts[part] += value

    def add_trigrams(self, names):
        """Count the runs of three consecutive tool names of one transcript (in first-use order)."""
        for first, second, third in zip(names, names[1:], names[2:]):
            self.trigrams[f'{first}>{second}>{third}'] += 1

    def add_denial(self, kind, tool):
        self.denial_kinds[kind] += 1
        self.denial_tools[tool] += 1
        self.denial_pairs[f'{kind}:{tool}'] += 1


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


def read_call(entry, message, calls):
    """Add the usage of an assistant entry to `calls`, keyed by the message id, else the entry uuid (each
    only as a non-empty string), else the identity of the entry object. Returns True when the entry is
    skipped for a missing `model` (or one that is not a string) or `usage`; a `<synthetic>` entry is
    skipped without being counted."""
    usage = message.get('usage')
    model = message.get('model')
    if model == '<synthetic>':
        return False
    if not isinstance(usage, dict) or not model or not isinstance(model, str):
        return True
    key = next((v for v in (message.get('id'), entry.get('uuid')) if isinstance(v, str) and v), id(entry))
    call = calls.setdefault(key, {'model': model, 'tokens': new_bucket(), 'skill': None, 'agent': None,
                                  'split': None})
    for field, source in USAGE_FIELDS.items():
        value = usage.get(source)
        if isinstance(value, int):
            call['tokens'][field] = max(call['tokens'][field], value)
    creation = usage.get('cache_creation')
    creation = creation if isinstance(creation, dict) else {}
    found = {field: creation[source] for field, source in SPLIT_FIELDS.items()
             if isinstance(creation.get(source), int)}
    if found:
        split = call['split'] = call['split'] or dict.fromkeys(SPLIT_FIELDS, 0)
        for field, value in found.items():
            split[field] = max(split[field], value)
    call['skill'] = call['skill'] or entry.get('attributionSkill')
    call['agent'] = call['agent'] or entry.get('attributionAgent')
    return False


def read_tool_uses(acc, message, is_main, tool_names):
    for block in content_blocks(message):
        if block.get('type') != 'tool_use':
            continue
        call_id = call_id_of(block)
        if call_id is None:
            call_id = object()   # its own call: no other block and no result can match it
        if call_id in tool_names:
            continue
        name = block.get('name')
        name = name if isinstance(name, str) and name else 'unknown'
        tool_names[call_id] = name
        acc.tools[name] += 1
        tool_input = block.get('input') if isinstance(block.get('input'), dict) else {}
        if name == 'Skill' and tool_input.get('skill'):
            acc.skills[str(tool_input['skill']).lstrip('/')] += 1
        elif name == 'Bash':
            shape = normalize_shape(tool_input.get('command'))
            if shape:
                acc.shapes[shape] += 1
        elif name == 'AskUserQuestion' and is_main:
            acc.questions += 1


def dialog_answered(entry):
    value = entry.get('toolUseResult')
    return isinstance(value, dict) and bool(value.get('answers'))


def result_id(block):
    """The `tool_use_id` of a tool result, or None when it is not a string."""
    call_id = block.get('tool_use_id')
    return call_id if isinstance(call_id, str) else None


def call_id_of(block):
    """The `id` of a `tool_use` block, or None when it is not a string."""
    call_id = block.get('id')
    return call_id if isinstance(call_id, str) else None


def read_approvals(acc, entry, results, tool_names):
    decision = entry.get('permissionDecision')
    for block in results:
        acc.has_results = True
        if not isinstance(decision, dict):
            continue
        acc.has_decision = True
        call_id = result_id(block)
        if (call_id is not None and decision.get('source') in CLICK_SOURCES and decision.get('reasonType') != 'rule'
                and (tool_names.get(call_id) != 'AskUserQuestion' or dialog_answered(entry))):
            acc.approved.add(call_id)


def read_waits(acc, entry, results, interrupted, typed, tool_names):
    """The waits of one `user` entry of the main file: an answered dialog's own, or a typed reply's to the stop."""
    epoch = _parse_ts(entry.get('timestamp'))
    for block in results:
        call_id = result_id(block)
        if call_id is not None and tool_names.get(call_id) == 'AskUserQuestion' and dialog_answered(entry):
            acc.add_wait(acc.called.get(call_id), epoch)
            acc.called[call_id] = None
    if results or interrupted:
        acc.stop = epoch
    elif typed:
        acc.add_wait(acc.stop, epoch)
        acc.stop = None


def read_results(acc, entry, results, tool_names):
    read_approvals(acc, entry, results, tool_names)
    kind = entry.get('toolDenialKind')
    if kind:
        kind = kind if isinstance(kind, str) else 'unknown'
        for block in results or [{}]:
            acc.add_denial(kind, tool_names.get(result_id(block), 'unknown'))
    for block in results:
        if not block.get('is_error'):
            continue
        text = result_text(block)
        if text.startswith('PreToolUse:'):
            acc.hook_blocks += 1
        elif text.startswith('Blocked:') or 'Enterprise policy' in text:
            acc.policy_blocks += 1


def human_prompt_text(entry, blocks):
    """Text of a real human prompt, or None for tool results, meta, summaries and bot input."""
    origin = entry.get('origin')
    kind = origin.get('kind') if isinstance(origin, dict) else origin
    if kind not in (None, 'human') or entry.get('isMeta') or entry.get('isCompactSummary'):
        return None
    if entry.get('isSidechain') or any(b.get('type') == 'tool_result' for b in blocks):
        return None
    text = '\n'.join(b.get('text', '') for b in blocks if b.get('type') == 'text')
    if not text.strip() or text.lstrip().startswith(NOT_PROMPT_PREFIXES + (INTERRUPT_PREFIX,)):
        return None
    return text


def read_user(acc, entry, is_main, tool_names, prompts, session_id, prompt_excerpts=None):
    blocks = content_blocks(entry.get('message'))
    results = [b for b in blocks if b.get('type') == 'tool_result']
    interrupted = any(b.get('type') == 'text' and str(b.get('text', '')).startswith(INTERRUPT_PREFIX)
                      for b in blocks)
    acc.interrupts += interrupted
    read_results(acc, entry, results, tool_names)
    text = human_prompt_text(entry, blocks) if is_main else None
    if is_main:
        typed = text is not None and entry.get('hostSaysNotTyped') is not True
        read_waits(acc, entry, results, interrupted, typed, tool_names)
    if text is None:
        return
    acc.prompts += 1
    command = COMMAND_NAME.search(text)
    if command:
        acc.slash['/' + command.group(1)] += 1
        return
    if prompt_excerpts != 'on':
        return
    prompts.append({'session_id': session_id, 'ts': entry.get('timestamp'),
                    'text': redact(text[:PROMPT_SOURCE_CHARS])[:PROMPT_CHARS]})


def scan_file(acc, path, is_main, session_id, prompts, prompt_excerpts=None):
    calls, tool_names = {}, {}
    agent, previous, timed, late = None, None, False, 0
    try:
        for entry in iter_entries(path):
            acc.add_ts(entry.get('timestamp'))
            if is_main:
                acc.add_context(entry)
            else:
                agent = agent or entry.get('attributionAgent')
                epoch = _parse_ts(entry.get('timestamp'))
                if epoch is not None:
                    timed = True
                    if (previous is not None and entry.get('type') == 'user' and epoch - previous > LATE_RESUME_SECONDS
                            and not (entry.get('isMeta') or entry.get('isCompactSummary'))
                            and not any(b.get('type') == 'tool_result'
                                        for b in content_blocks(entry.get('message')))):
                        late += 1
                    previous = epoch
            kind = entry.get('type')
            if kind == 'assistant':
                message = entry.get('message') if isinstance(entry.get('message'), dict) else {}
                acc.skipped_entries += read_call(entry, message, calls)
                read_tool_uses(acc, message, is_main, tool_names)
                if is_main:
                    acc.stop = _parse_ts(entry.get('timestamp'))
                    for block in content_blocks(message):
                        if block.get('type') == 'tool_use' and call_id_of(block) is not None:
                            acc.called.setdefault(call_id_of(block), acc.stop)
            elif kind == 'user':
                read_user(acc, entry, is_main, tool_names, prompts, session_id, prompt_excerpts)
            elif kind == 'system' and entry.get('subtype') == 'compact_boundary':
                acc.compactions += 1
    except OSError:
        return
    if not is_main and agent:
        acc.late_resumes[agent] += late
        acc.unknown_spawns[agent] += not timed
    acc.add_trigrams(list(tool_names.values()))
    for call in calls.values():
        acc.add_call(call, 'main' if is_main else 'subagent')


def span_seconds(epochs):
    """Whole seconds from the earliest to the latest of `epochs`; 0 for fewer than two."""
    return round(max(epochs) - min(epochs)) if len(epochs) > 1 else 0


def subagent_summary(subs, spans, actives):
    """Counts and seconds of the spawn files `subs`; `spans` holds the seconds of each, as
    `span_seconds` gave them, and `actives` its active seconds, as `active_seconds` gave them, rounded."""
    by_type, by_model, stopped = Counter(), Counter(), 0
    seconds_by_type, seconds_by_model = Counter(), Counter()
    active_by_type, active_by_model = Counter(), Counter()
    for path, seconds, active in zip(subs, spans, actives, strict=True):
        meta = load_json(meta_path(path), {})
        meta = meta if isinstance(meta, dict) else {}
        agent_type = meta.get('agentType') or 'unknown'
        model = meta.get('model') or 'unknown'
        by_type[agent_type] += 1
        by_model[model] += 1
        seconds_by_type[agent_type] += seconds
        seconds_by_model[model] += seconds
        active_by_type[agent_type] += active
        active_by_model[model] += active
        stopped += bool(meta.get('stoppedByUser'))
    return {'count': len(subs), 'by_type': dict(by_type), 'by_model': dict(by_model),
            'stopped_by_user': stopped, 'seconds_by_type': dict(seconds_by_type),
            'seconds_by_model': dict(seconds_by_model), 'active_seconds_by_type': dict(active_by_type),
            'active_seconds_by_model': dict(active_by_model)}


def active_seconds(epochs):
    ordered = sorted(epochs)
    gaps = (b - a for a, b in zip(ordered, ordered[1:]))
    return sum(g for g in gaps if g <= ACTIVE_GAP_SECONDS)


def ranked(counter):
    return dict(counter.most_common())


def build_row(acc, session_id, project_dir, ticket_key):
    keys = []
    for branch in acc.branches:
        keys += [m.group(0) for m in ticket_key.finditer(branch) if m.group(0) and m.group(0) not in keys]
    total = new_bucket()
    for scope in acc.tokens.values():
        for bucket in scope.values():
            add_bucket(total, bucket)
    by_skill = sorted(((k, with_weighted(v)) for k, v in acc.by_skill.items()),
                      key=lambda kv: kv[1]['weighted'], reverse=True)
    by_agent = sorted(((k, with_weighted(v)) for k, v in acc.by_agent.items()),
                      key=lambda kv: kv[1]['weighted'], reverse=True)
    by_part = {k: round(v, 6) for k, v in acc.dollars_by_part.items()}
    return {
        'host': 'claude',
        'session_id': session_id,
        'project_dir': project_dir,
        'cwd_first': acc.cwds[0] if acc.cwds else None,
        'cwd_count': len(acc.cwds),
        'first_ts': acc.first[1],
        'last_ts': acc.last[1],
        'wall_min': round((acc.last[0] - acc.first[0]) / 60, 1),
        'active_min': round(active_seconds(acc.epochs) / 60, 1),
        'branches': acc.branches[:MAX_BRANCHES],
        'ticket_keys': keys,
        'title': acc.title,
        'agent_name': acc.agent_name,
        'tokens': acc.tokens,
        'weighted': weighted(total),
        'tokens_by_skill': dict(by_skill),
        'tokens_by_agent': dict(by_agent),
        'model_weighted_by_agent': {k: round(acc.model_weighted[k], 4) for k, _ in by_agent},
        'unknown_model_by_agent': ranked(acc.unknown_models),
        'cost_usd': {'total': round(sum(by_part.values()), 6),   # the sum of the rounded parts
                     'by_agent': {k: round(v, 6) for k, v in ranked(acc.dollars_by_agent).items()},
                     'by_model': {k: round(v, 6) for k, v in ranked(acc.dollars_by_model).items()},
                     'by_part': by_part,
                     # not rounded: an agent's parts sum, rounded to 6 decimals, to its by_agent value
                     'by_agent_part': {k: acc.dollars_by_agent_part[k] for k in ranked(acc.dollars_by_agent)},
                     'unsplit_write_calls': acc.unsplit_write_calls,
                     'unpriced_calls_by_model': ranked(acc.unpriced_calls)},
        'subagents': acc.subagent_meta,
        'skipped_entries': acc.skipped_entries,
        'skipped_spawns': acc.skipped_spawns,
        'tools': ranked(acc.tools),
        'skills_invoked': ranked(acc.skills),
        'slash_commands': ranked(acc.slash),
        'bash_shapes': dict(acc.shapes.most_common(MAX_SHAPES)),
        'tool_trigrams': dict(acc.trigrams.most_common(MAX_TRIGRAMS)),
        'friction': {
            'interrupts': acc.interrupts,
            'denials': {'total': sum(acc.denial_kinds.values()), 'by_kind': ranked(acc.denial_kinds),
                        'by_tool': ranked(acc.denial_tools), 'by_kind_tool': ranked(acc.denial_pairs)},
            'hook_blocks': acc.hook_blocks,
            'policy_blocks': acc.policy_blocks,
            'compactions': acc.compactions,
        },
        'ask_user_questions': acc.questions,
        'human_prompts': acc.prompts,
        'reply_min': round(acc.reply_seconds / 60, 1),
        'approvals': None if acc.has_results and not acc.has_decision else len(acc.approved),
    }


def summarize_session(session_id, project_dir, main, subs, ticket_key, prompt_excerpts=None):
    """Return (row, prompts); row is None when the transcript holds no timestamps. A file that breaks
    partway through reading counts the part read."""
    acc, prompts = Accumulator(), []
    scan_file(acc, main, True, session_id, prompts, prompt_excerpts)
    spans, actives = [], []
    for path in subs:
        start = len(acc.epochs)
        scan_file(acc, path, False, session_id, prompts, prompt_excerpts)
        spans.append(span_seconds(acc.epochs[start:]))
        actives.append(round(active_seconds(acc.epochs[start:])))
    acc.subagent_meta = subagent_summary(subs, spans, actives)
    for key, counter in (('late_resumes_by_agent', acc.late_resumes), ('unknown_spawns_by_agent', acc.unknown_spawns)):
        if +counter:   # a key appears only when an agent has a count
            acc.subagent_meta[key] = ranked(+counter)
    acc.skipped_spawns = sum(not meta_path(path).exists() for path in subs)
    if acc.first is None:
        return None, prompts
    return build_row(acc, session_id, project_dir, ticket_key), prompts


def report_texts(path):
    """The reports of one subagent transcript, in file order: the `message` input of each hand-back tool
    call, once per tool_use id (the file may write a call twice; a call with no id is its own report).
    Without a hand-back call, the text of the last assistant message (its entries share one message id,
    joined in file order) is the one report. Returns `(reports, first_timestamp)`."""
    reports, seen, last_parts, last_id, started = [], set(), [], None, None
    for entry in iter_entries(path):
        if started is None and isinstance(entry.get('timestamp'), str):
            started = entry['timestamp']
        if entry.get('type') != 'assistant':
            continue
        message = entry.get('message')
        blocks = content_blocks(message)
        for block in blocks:
            if block.get('type') != 'tool_use' or block.get('name') != HANDBACK_TOOL:
                continue
            call_id = block.get('id')
            if isinstance(call_id, str):
                if call_id in seen:
                    continue
                seen.add(call_id)
            tool_input = block.get('input') if isinstance(block.get('input'), dict) else {}
            text = tool_input.get('message')
            if isinstance(text, str) and text.strip():
                reports.append(text)
        text = '\n'.join(str(b.get('text', '')) for b in blocks if b.get('type') == 'text').strip()
        if text:
            message_id = message.get('id') if isinstance(message, dict) else None
            last_parts = last_parts + [text] if message_id and message_id == last_id else [text]
            last_id = message_id
    return (reports or (['\n'.join(last_parts)] if last_parts else [])), started


def first_user_text(path):
    """The text of the first user entry of the transcript `path`; None when it has none."""
    for entry in iter_entries(path):
        if entry.get('type') == 'user':
            blocks = content_blocks(entry.get('message'))
            return '\n'.join(str(b.get('text', '')) for b in blocks if b.get('type') == 'text')
    return None


def reviewer_reports(root, stamps=None):
    """Walk the subagent transcripts under `root` and return `(rows, skipped)`. A row is one transcript of a
    core reviewer agent (REVIEWER_AGENTS): `session_id`, `agent_id`, `agent_type`, `started` (its first
    timestamp), `project_dir`, `reports` (see `report_texts`), `parent_prompt` (the first user text of the
    parent agent's transcript when its `.meta.json` names a `parentAgentId` whose transcript is readable,
    else None), `transcript` (its path as text) and `stamp` (its `file_stamp`). A transcript whose path is in
    `stamps` with the same stamp is not read and has no row. `skipped` counts the transcripts with no
    readable `.meta.json` object, those whose file cannot be read and each project folder that cannot be listed."""
    stamps = stamps or {}
    rows, skipped = [], 0
    for project in sorted(p for p in root.iterdir() if p.is_dir()):
        try:
            sessions = sorted(p for p in project.iterdir() if p.is_dir())
        except OSError:
            skipped += 1
            continue
        for session in sessions:
            for path in subagent_files(project / f'{session.name}.jsonl'):
                meta = load_json(meta_path(path), None)
                if not isinstance(meta, dict):
                    skipped += 1
                    continue
                if meta.get('agentType') not in REVIEWER_AGENTS:
                    continue
                try:
                    stamp = file_stamp(path)
                    if stamps.get(str(path)) == stamp:
                        continue
                    reports, started = report_texts(path)
                except OSError:
                    skipped += 1
                    continue
                parent_prompt, parent = None, meta.get('parentAgentId')
                if isinstance(parent, str) and parent:
                    parent_path = path.with_name(f'agent-{parent}.jsonl')
                    try:
                        parent_prompt = first_user_text(parent_path) if parent_path.is_file() else None
                    except OSError:
                        parent_prompt = None
                rows.append({'session_id': session.name, 'agent_id': path.stem, 'agent_type': meta['agentType'],
                             'started': started, 'project_dir': project.name, 'reports': reports,
                             'parent_prompt': parent_prompt, 'transcript': str(path), 'stamp': stamp})
    return rows, skipped


def file_stamp(path):
    stat = path.stat()
    return [stat.st_mtime_ns, stat.st_size]


def session_stamp(main, subs):
    stamp = {str(main): file_stamp(main)}
    for sub in subs:
        stamp[str(sub)] = file_stamp(sub)
        meta = meta_path(sub)
        if meta.exists():
            stamp[str(meta)] = file_stamp(meta)
    return stamp


def message_text(entry):
    """The text of a `user` entry that is a message to its agent: it has text and no tool result, and is no
    compaction summary, no text that a tool call put into the transcript (`isMeta` with a `sourceToolUseID`, such
    as a loaded skill) and no interrupt marker. '' for any other entry."""
    if entry.get('type') != 'user' or entry.get('isCompactSummary'):
        return ''
    if entry.get('isMeta') and isinstance(entry.get('sourceToolUseID'), str):
        return ''
    blocks = content_blocks(entry.get('message'))
    if any(b.get('type') == 'tool_result' for b in blocks):
        return ''
    text = '\n'.join(str(b.get('text', '')) for b in blocks if b.get('type') == 'text')
    return text if text.strip() and not text.startswith(INTERRUPT_PREFIX) else ''


def timed_calls(path, is_agent):
    """`(first message, runs, loose)` of the transcript `path`, each model and tool call as session_runs gives it.
    An agent's transcript has runs: one starts at a message when a model reply came since the start of the run
    before it, ends at its last entry and holds the model and tool calls that start in it; entries before the first
    message count for nothing. The main transcript has no runs and no first message, and all its model and tool
    calls are in `loose` (`calls`, `tools`). An entry with no readable time is skipped. A file that cannot be read
    raises OSError."""
    first, runs, loose, previous, replied = '', [], {'calls': [], 'tools': []}, None, False
    calls, spans, holders, tools = {}, {}, {}, {}
    for entry in iter_entries(path):
        epoch = _parse_ts(entry.get('timestamp'))
        if epoch is None:
            continue
        if is_agent:
            text = message_text(entry)
            if text and (replied or not runs):
                first = first if runs else text
                runs.append({'start': epoch, 'end': epoch, 'calls': [], 'tools': []})
                replied = False
            if not runs:
                continue
            runs[-1]['end'] = max(runs[-1]['end'], epoch)
        if entry.get('type') == 'assistant':
            replied = True
            message = entry.get('message') if isinstance(entry.get('message'), dict) else {}
            found = {}   # read alone first, to learn the key of the call of this entry
            read_call(entry, message, found)
            for key in found:
                read_call(entry, message, calls)
                span = spans.setdefault(key, [epoch if previous is None else min(previous, epoch), epoch])
                span[1] = max(span[1], epoch)
                holders.setdefault(key, (runs[-1] if runs else loose)['calls'])
            for block in content_blocks(message):
                if block.get('type') != 'tool_use':
                    continue
                call_id = call_id_of(block)
                if call_id is None:
                    call_id = object()   # its own call: no other block and no result can match it
                if call_id in tools:
                    continue
                name = block.get('name')
                tools[call_id] = {'start': epoch, 'end': epoch,
                                  'name': name if isinstance(name, str) and name else 'unknown'}
                (runs[-1] if runs else loose)['tools'].append(tools[call_id])
        elif entry.get('type') == 'user':
            for block in content_blocks(entry.get('message')):
                call = tools.get(result_id(block)) if block.get('type') == 'tool_result' else None
                if call:
                    call['end'] = max(call['end'], epoch)
        previous = epoch
    for key, call in calls.items():
        dollars = call_dollars(call['model'], call['tokens'], call['split'])
        holders[key].append({'start': spans[key][0], 'end': spans[key][1], 'model': call['model'],
                             'tokens': call['tokens'],
                             'dollars': None if dollars is None else sum(dollars.values())})
    return first, runs, loose


def session_runs(main, subs):
    """The model and tool calls of one session as plain data, times in UTC epoch seconds: `calls` (model) and
    `tools`, those of the main transcript `main`, and `agents`, one for each subagent transcript of `subs` with its
    `id`, `type` (`unknown` when its meta file gives none), `reviewer`, `parent` (the id of the agent above it, else
    None), `message` (its first one) and `runs` (`start`, `end`, `calls`, `tools`). A model call has `start`, `end`,
    `model`, `tokens` (the bucket) and `dollars` (list price, None for a model with no price). A tool call has
    `start`, `end` (that of its result; its start when it has none) and `name`. A transcript that cannot be read
    raises OSError."""
    agents = []
    for path in subs:
        meta = load_json(meta_path(path), {})
        meta = meta if isinstance(meta, dict) else {}
        kind, parent = meta.get('agentType'), meta.get('parentAgentId')
        kind = kind if isinstance(kind, str) and kind else 'unknown'
        message, runs, _ = timed_calls(path, True)
        agents.append({'id': path.stem.removeprefix('agent-'), 'type': kind, 'reviewer': kind in REVIEWER_AGENTS,
                       'parent': parent if isinstance(parent, str) else None, 'message': message, 'runs': runs})
    return {**timed_calls(main, False)[2], 'agents': agents}


@dataclass(frozen=True)
class ClaudeTranscriptImporter:
    """Plug 3: Claude Code JSONL transcript importer."""

    def list_sessions(self, root: Path) -> Iterable[tuple[str, Path, list[Path]]]:
        """Yield `(project_dir_name, main_transcript, subagent_transcripts)` under `root`."""
        return list_sessions(root)

    def session_stamp(self, main: Path, subs: Sequence[Path]) -> dict[str, list[int]]:
        """Return a comparable file-modification stamp for a Claude session and its subagents."""
        return session_stamp(main, subs)

    def summarize(self, session_id: str, project_dir: str, main: Path, subs: Sequence[Path],
                  ticket_key: re.Pattern[str],
                  prompt_excerpts: str | None = None) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        """Return `(row, prompts)` for one Claude transcript session."""
        return summarize_session(session_id, project_dir, main, subs, ticket_key, prompt_excerpts)

    def reviewer_reports(self, root: Path,
                         stamps: dict[str, list[int]] | None = None) -> tuple[list[dict[str, Any]], int]:
        """Return `(rows, skipped)`: every report of each core reviewer transcript under `root` whose stamp is not in `stamps`."""
        return reviewer_reports(root, stamps)

    def session_runs(self, main: Path, subs: Sequence[Path]) -> dict[str, Any]:
        """Return the model and tool calls and agent runs of one Claude transcript session (see `session_runs`)."""
        return session_runs(main, subs)
