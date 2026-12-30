"""The reports of the reviewer agents and the timed model and tool calls of a session, read from Claude Code
transcripts."""
from ...constants import SKILL_AGENTS
from ...records import parse_ts
from .transcript_cost import call_dollars, read_call
from .transcript_text import (INTERRUPT_PREFIX, content_blocks, file_stamp, iter_entries, load_json, meta_path,
                              new_tool_uses, result_id, subagent_files)

REVIEWER_AGENTS = tuple(f'anomaly:{name}' for name in SKILL_AGENTS['review'])
HANDBACK_TOOL = 'SubagentHandback'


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
        epoch = parse_ts(entry.get('timestamp'))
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
            for call_id, name, _ in new_tool_uses(message, tools):
                tools[call_id] = {'start': epoch, 'end': epoch, 'name': name}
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
