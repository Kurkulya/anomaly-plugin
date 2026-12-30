"""`bench facts` scores the answers of 1 to 3 runs of a reader agent against a facts list
(`tests/bench/facts/facts.json`): `{"fixture": <name>, "questions": [...], "facts": [...],
"decoys": [...]}`. A question has an `id`, a `kind` (`call-chain`, `moved-claim` or `none-callers`)
and its `ask` text; an expected fact or a decoy (a plausible wrong answer) has an `id`, the `question`
it answers and `places`, written as in a defect list (bench_score). An answer line is
`- <path>:<line> — <fact>`; a bullet that holds a `<path>:<digits>` place and an em dash but has another
shape (a backticked path, a line range, bold) is refused; every other line is prose. An answer names a
place of an item by the rule of bench_score.matches, so the finding-line parser (bench_score.parse_findings)
is not used. Per run: the expected facts found, the ones missed, and each decoy hit; then the median of
the counts with their range, and pass@k and pass^k over the expected facts.
"""
import json
import re
from dataclasses import dataclass
from statistics import median

from . import bench_score, files, flags, trends
from .files import RecordError

FACT_KINDS = ('call-chain', 'moved-claim', 'none-callers')
ANSWER = re.compile(r'^\s*-\s+(?P<path>[^\s`*]+):(?P<line>\d+)\s+—\s+(?P<fact>\S.*?)\s*$')
LOOKS_LIKE_ANSWER = re.compile(r'^\s*-\s+[`*]*[^\s`*]+[`*]*:\d+\S*\s+—')
ANSWER_SHAPE = ('- <path>:<line> <dash> <fact>, with a bare path and one line number (no backticks, no range, '
                'no bold), where <dash> is an em dash (U+2014)')


@dataclass(frozen=True)
class Question:
    id: str
    kind: str
    ask: str


@dataclass(frozen=True)
class Facts:
    name: str
    questions: tuple
    facts: tuple   # Items: the expected facts
    decoys: tuple


@dataclass(frozen=True)
class Answer:
    path: str
    line: int
    fact: str


@dataclass(frozen=True)
class FactsRun:
    found: tuple
    decoy_hits: tuple


def parse_questions(source, raw):
    if not isinstance(raw, list) or not raw:
        raise RecordError(f'{source}: "questions" is a list with at least one entry')
    questions = []
    for number, entry in enumerate(raw):
        where = f'questions[{number}]'
        if not isinstance(entry, dict) or not isinstance(entry.get('id'), str) or not entry['id']:
            raise RecordError(f'{source}: {where}: needs an id')
        where = f'question {entry["id"]}'
        if entry.get('kind') not in FACT_KINDS:
            raise RecordError(f'{source}: {where}: kind is one of {", ".join(FACT_KINDS)}')
        if not isinstance(entry.get('ask'), str) or not entry['ask'].strip():
            raise RecordError(f'{source}: {where}: ask is the text of the question')
        questions.append(Question(entry['id'], entry['kind'], entry['ask']))
    return tuple(questions)


def parse_fact_items(source, kind, raw, questions):
    """The expected facts or the decoys of a facts list: each has an id, the id of its question and places."""
    if not isinstance(raw, list) or (kind == 'facts' and not raw):
        raise RecordError(f'{source}: "{kind}" is a list{" with at least one entry" if kind == "facts" else ""}')
    items = []
    for number, entry in enumerate(raw):
        where = f'{kind}[{number}]'
        if not isinstance(entry, dict) or not isinstance(entry.get('id'), str) or not entry['id']:
            raise RecordError(f'{source}: {where}: needs an id')
        where = f'{kind} {entry["id"]}'
        if entry.get('question') not in [question.id for question in questions]:
            raise RecordError(f'{source}: {where}: question is the id of one of the questions')
        places = entry.get('places')
        if not isinstance(places, list) or not places:
            raise RecordError(f'{source}: {where}: places is a list with at least one place')
        items.append(bench_score.Item(entry['id'],
                                      tuple(bench_score.parse_place(source, where, place) for place in places)))
    return tuple(items)


def load_facts(source):
    """The Facts in the facts list `source`; a list that does not fit raises RecordError."""
    text = files.read_input(source)
    try:
        data = json.loads(text)
    except ValueError as error:
        raise RecordError(f'{source}: not JSON ({error})') from None
    if not isinstance(data, dict):
        raise RecordError(f'{source}: the facts list is a JSON object with "questions", "facts" and "decoys"')
    questions = parse_questions(source, data.get('questions'))
    facts = parse_fact_items(source, 'facts', data.get('facts'), questions)
    decoys = parse_fact_items(source, 'decoys', data.get('decoys', []), questions)
    ids = [item.id for item in questions + facts + decoys]
    for ident in sorted(set(ids)):
        if ids.count(ident) > 1:
            raise RecordError(f'{source}: the id {ident} is used twice')
    return Facts(str(data.get('fixture') or source), questions, facts, decoys)


def parse_answers(text, source):
    """The answer lines of one run's text. Prose is skipped; a line that starts like an answer (a bullet
    with a `<path>:<digits>` place and an em dash) but does not have the shape raises RecordError naming
    `source` and its line number."""
    if not text.strip():
        raise RecordError(f'{source}: no text')
    answers = []
    for number, line in enumerate(text.splitlines(), start=1):
        match = ANSWER.match(line)
        if match:
            answers.append(Answer(match['path'], int(match['line']), match['fact']))
        elif LOOKS_LIKE_ANSWER.match(line):
            raise RecordError(f'{source}:{number}: not an answer line; the shape is {ANSWER_SHAPE}')
    return answers


def score_facts(facts, answers):
    """The FactsRun of these answers against the facts list: the expected facts an answer names a place
    of, and the decoys an answer names a place of."""
    return FactsRun(
        tuple(item.id for item in facts.facts if any(bench_score.matches(item, answer) for answer in answers)),
        tuple(item.id for item in facts.decoys if any(bench_score.matches(item, answer) for answer in answers)))


def render_facts(facts, runs):
    """The output lines: the fixture, one line for each run, then the median block: the median and the range
    of each count, and the pass lines over the expected facts."""
    total = len(facts.facts)

    def counted(word, ids):
        return f'{word} {len(ids)}' + (f' ({", ".join(ids)})' if ids else '')

    lines = [f'fixture {facts.name}: {flags.plural(len(facts.questions), "question")}, '
             f'{flags.plural(total, "expected fact")}, {flags.plural(len(facts.decoys), "decoy")}']
    for position, run in enumerate(runs, start=1):
        missed = tuple(item.id for item in facts.facts if item.id not in run.found)
        lines.append(f'run {position}: {counted("found", run.found)}, {counted("missed", missed)}, '
                     f'{counted("decoy hits", run.decoy_hits)}')

    def middle(field):
        return trends.plain(median(len(getattr(run, field)) for run in runs))

    lines.append(f'median of {flags.plural(len(runs), "run")}')
    lines.append(f'found: {middle("found")} of {total} ({bench_score.spread([len(run.found) for run in runs])})')
    lines.append(f'decoy hits: {middle("decoy_hits")} ({bench_score.spread([len(run.decoy_hits) for run in runs])})')
    lines += bench_score.pass_lines([run.found for run in runs], total)
    return lines
