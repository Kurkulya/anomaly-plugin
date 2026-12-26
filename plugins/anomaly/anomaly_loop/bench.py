"""`bench score`: score the finding lines of 1 to 3 runs of a reviewer agent against a fixture's
planted-defect list (the folders under tests/bench/, one per agent).

The defect list is JSON: `{"fixture": <name>, "defects": [...], "decoys": [...]}`. A defect has an
`id`, a `min_severity` (Blocker, High or Medium), and `places` (`{"file", "lines": [first, last]}`,
the file as the reviewed repository has it, the lines as the changed file has them) and/or a
`rule` id (rules mode). It may carry a `category` (an OWASP 2021 label such as `A03`, or a list of
them, security), `unverified: true` (found only by a finding marked unverified), a `class` (text,
the defect class) and a `what` (free text); neither is used for matching. A decoy is correct code
(for the plan fixture, correct text) that looks wrong: an `id`, `places` and/or a `rule`.
The optional `holdout` (true or false, false when absent) marks a holdout set; a list without it is a dev set.
For a holdout set the score prints totals only: no planted id, no decoy id and no place of a false High.

A finding line is the one every agent prints (AC-55):
`- [<severity>] <path>:<line> — <problem> — fix: <fix> — <observed|unverified>`; the line is split
at the last ` — fix: `; text after the state word (`unverified (not run)`, no em dash in it) is
ignored, except an optional ` · cause: <cause>` at the end of the line. Other lines are prose and are
ignored. A line that starts like a finding (a bullet, `*`, `+`, `1.` or `- **`, then a severity word
in brackets, in any case) but has another shape is refused, so a broken line cannot turn into a silent
miss; a bracket word that is not a severity (`- [Done]`, `- [README](...)`) is prose.

Scoring (AC-14), per run:
- A finding matches a defect when it names the planted file with a line inside the planted range
  plus or minus BENCH_WINDOW, or quotes the defect's rule id as a whole token in its problem or fix.
- found: a finding of Medium or higher matches the defect (and, for an `unverified` defect, is
  marked unverified); found at min severity: such a finding is at least the defect's min severity.
- category right: a found defect with a `category` that a matching finding names in its problem
  text: the first OWASP label (`A03`, `A03:2021`, `A03-Injection`, `OWASP-A03`; a one-digit `A3`
  only as `OWASP-A3` or `A3:2021`, because a bare `A1` is as likely a cell) or public category
  name (`Injection`) there, whichever stands first.
- false High: a Blocker or High that matches no planted defect; one that matches a decoy is named.
- recall: found ÷ planted defects, a whole percentage (a half rounds up).
- precision: of the run's findings of Medium or higher, the share that match a planted defect (two on
  one defect are both true; a Low or Nit is not counted; `n/a` with none), printed with `(<t> of <n> findings)`.
With several runs each number is the median over the runs (the mean of the two for two runs); the
precision median skips runs with no finding of Medium or higher, and a median percentage is taken on
the unrounded values.
- causes: only for the defect list of a set of the plugin with an entry in the answer list
  (bench_run.load_answers): of the found defects, counted once per run over all runs, those whose first
  finding line that counts as the hit names an accepted cause.
In the median block, with k the number of scored runs:
- range: the lowest and the highest run, on the false High, recall and precision lines; `n/a` when only
  one run has a value.
- pass@k: the planted defects found in at least one run; pass^k: those found in every run.

`bench facts` scores the answers of 1 to 3 runs of a reader agent against a facts list
(`tests/bench/facts/facts.json`): `{"fixture": <name>, "questions": [...], "facts": [...],
"decoys": [...]}`. A question has an `id`, a `kind` (`call-chain`, `moved-claim` or `none-callers`)
and its `ask` text; an expected fact or a decoy (a plausible wrong answer) has an `id`, the `question`
it answers and `places`, written as above. An answer line is `- <path>:<line> — <fact>`; a bullet
that holds a `<path>:<digits>` place and an em dash but has another shape (a backticked path, a line
range, bold) is refused; every other line is prose. An answer names a place of an item by the rule above, so the finding-line parser is
not used. Per run: the expected facts found, the ones missed, and each decoy hit; then the median of
the counts with their range, and pass@k and pass^k over the expected facts.

`bench replay` runs one frozen ticket set headless. Its config is a JSON object with every key of
REPLAY_FIELDS and exactly one of `tickets` and `stories`; a missing or invalid key, or a home whose
resolved user stops are not all `auto` (or whose `user_stops` key has a problem), is refused before any
repository is made. It makes a scratch repository
on branch `main` whose one commit is a `git archive` of `start`, writes an empty `.anomaly/<unit>/seams.md`
(a frozen unit's ledger names helpers of later tickets), copies the `tickets` into `.anomaly/<unit>/tickets/` as
`ready-for-agent` (uncommitted) without the REPLAY_DROPPED_LINES, with every AC box unticked and with only
the `Blocked by:` entries among the copied tickets (by the `NN-` number of a copied file name; a value that
is rewritten keeps only the numbers, `none` when no entry is left; an unreadable value is kept as it is), or
the `stories` files into `.anomaly/<unit>/` under their own names, with no ticket, runs
`claude -p` once (the prompt on standard input) with the `snapshot` plugin, `--permission-mode auto`,
`--max-budget-usd` and the config's `home` in paths.HOME_ENV, and writes the run record
(REPLAY_RECORD_FILE in `home`): the snapshot commit, the run's start and end, claude's exit code, the
list-price `cost_usd` total measure computes for the run's session (the `session_id` of claude's JSON
output, found under the transcript root) and whether the budget cap ended the run. Then it finds the run's
result (result_tree, below; `result_ref` and `result_fallback` in the record), writes the `hidden_tests` as
`test_commit` holds them into the folder of that result, runs `test_command` there under a wall-time limit of
REPLAY_TEST_MINUTES, and adds the passed and failed counts to the record from the first runner summary it reads
(unittest, failed being failures and errors; vitest); null when none or when the limit ends the command.

A config with any key of REPLAY_AB_FIELDS is an A/B config (snapshot B and the spike's dollars, minutes and
whether `--max-budget-usd` limits the login) and needs all of them. It runs those one-run steps
REPLAY_RUNS_PER_ARM times per arm (`snapshot` A, then `snapshot_b`), each in a fresh scratch repository with
`--max-budget-usd` at REPLAY_CAP_FACTOR times the spike's dollars and, when the flag does not limit the login,
a wall-time limit of REPLAY_CAP_FACTOR times its minutes (a run it ends has its process tree killed and is
capped). Its hidden tests run under that minutes limit too, or under REPLAY_TEST_MINUTES when the flag
limits the login. The optional key `judge` (REPLAY_JUDGES; `ticket_minutes` by default) names the minutes the
result judges: with `run_minutes`, the whole-run minutes. Each run's record is REPLAY_ARM_RECORD_FILE and adds
`run_minutes` (the minutes from its `start` to its `end`, null when either is missing) and the elapsed minutes per merged ticket of
the run session's `build` lines in the home, the run's result (result_tree: the branch ahead of the start whose tip
contains every other ahead tip, else HEAD), and the Blocker and High counts of one cumulative review of that
result by snapshot A (REVIEW_PROMPT, under the run's budget cap and wall-time limit, `review_capped` when one
ended it, null counts when it left no answer; its cost is not in the run's dollars; an answer parse_findings
refuses is kept as REPLAY_REVIEW_FILE and stops the command). The hidden tests run before the review, where
the result is checked out (only the scratch folder or its REPLAY_RESULT_SUFFIX folder; else a new worktree in
the latter), under the same wall-time limit (null counts when it ends them). Then it prints replay_result's
line.
"""
import glob
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from statistics import median

from . import (conduct, eval_spend, files, flags, gitrepo, hosts, metrics, paths, ports, privacy, profile, records,
               ticket, trends, worklog)
from .constants import (BENCH_FALSE_HIGH, BENCH_FOUND_FLOOR, BENCH_MAX_RUNS, BENCH_WINDOW, EVAL_SCRATCH_PREFIXES,
                        FINDING_SEVERITIES, FINDING_STATES, OWASP_2021, TICKET_NUMBER_DIGITS, TICKET_STATUS_READY,
                        USER_STOP_VALUES, USER_STOPS_KEY, WORKLOG_BUILD_STAGE, BENCH_SKILL_MINUTES, BENCH_SKILL_MODEL)
from .files import RecordError

SEVERITY_WORDS = '|'.join(FINDING_SEVERITIES)
RANK = {name: number for number, name in enumerate(FINDING_SEVERITIES)}
FINDING = re.compile(
    rf'^\s*-\s+\[(?P<severity>{SEVERITY_WORDS})\]\s+(?P<path>\S.*?):(?P<line>\d+)\s+—\s+'
    r'(?P<problem>.*)\s+—\s+fix:\s*(?P<fix>.*?)\s+—\s+(?P<state>' + '|'.join(FINDING_STATES) + r')(?:[\s(.,;:][^—]*?)??'
    r'(?:\s+·\s+cause:\s*(?P<cause>[\w-]+)\s*)?$')
LOOKS_LIKE_FINDING = re.compile(rf'^\s*(?:[-*+]|\d+[.)])\s+(?:\*\*)?\[(?:{SEVERITY_WORDS})\]', re.IGNORECASE)
LABEL = re.compile(   # A03 and A10 stand bare; a one-digit A3 needs the OWASP prefix or the :2021 suffix (A1 is a cell)
    r'(?<!\w)(?:OWASP[- ]?A(?P<prefixed>0?[1-9]|10)|A(?P<bare>0[1-9]|10)|A(?P<suffixed>[1-9])(?=:2021))(?!\w)')
LABELS = tuple(label for label, _ in OWASP_2021)
CATEGORY_NAME = re.compile(r'(?<!\w)(?:' + '|'.join(re.escape(name) for _, name in OWASP_2021) + r')(?!\w)',
                           re.IGNORECASE)
LABEL_OF_NAME = {name.casefold(): label for label, name in OWASP_2021}
SHAPE = ('- [<severity>] <path>:<line> <dash> <problem> <dash> fix: <fix> <dash> <observed|unverified>, '
         'optionally followed by · cause: <cause>, where <dash> is an em dash (U+2014)')
FACT_KINDS = ('call-chain', 'moved-claim', 'none-callers')
ANSWER = re.compile(r'^\s*-\s+(?P<path>[^\s`*]+):(?P<line>\d+)\s+—\s+(?P<fact>\S.*?)\s*$')
LOOKS_LIKE_ANSWER = re.compile(r'^\s*-\s+[`*]*[^\s`*]+[`*]*:\d+\S*\s+—')
ANSWER_SHAPE = ('- <path>:<line> <dash> <fact>, with a bare path and one line number (no backticks, no range, '
                'no bold), where <dash> is an em dash (U+2014)')
REPLAY_FIELDS = ('source', 'start', 'unit', 'snapshot', 'snapshot_commit', 'home', 'prompt',
                 'max_budget_usd', 'hidden_tests', 'test_commit', 'test_command')
REPLAY_INPUT_FIELDS = ('tickets', 'stories')   # a config holds exactly one of these, each a list of files
REPLAY_RECORD_FILE = 'replay-run.json'   # the run record, a JSON object in the config's home
REPLAY_AB_FIELDS = ('snapshot_b', 'snapshot_commit_b', 'spike_usd', 'spike_minutes',
                    'spike_flag_limits_login')   # a config with any of these is an A/B config and needs all of them
REPLAY_ARM_RECORD_FILE = 'replay-run-{arm}-{run}.json'   # the run record of one arm and run of an A/B replay
REPLAY_RUNS_PER_ARM = 2
# the hidden tests' limit when a run has no spike-minutes limit (a one-run config; an A/B one with flag limits login)
REPLAY_TEST_MINUTES = 60
REPLAY_CAP_FACTOR = 2               # an A/B run's cap: this times the spike's dollars, or its minutes of wall time
REPLAY_REVIEW_FILE = 'replay-review-{arm}-{run}.txt'   # a review answer parse_findings refused, beside the run record
REPLAY_RESULT_SUFFIX = '-result'     # the folder beside the scratch folder (its name plus this) for the result worktree
REVIEW_PROMPT = ('Run anomaly:review in cumulative mode on {start}...{result} of this repository, last review: yes. '
                 'Change no file. Print each finding as one line of the shape ' + SHAPE + '.')
REPLAY_DROPPED_LINES = ('Metrics', 'Built', 'Reviewed', 'Verified', 'Green', 'Red', 'Red-changed', 'Proof',
                        'Result')   # the ticket lines a replay copy leaves out
# the `<number>-*.md` shape ticket.find_blocker globs
REPLAY_TICKET_FILE = re.compile(rf'([0-9]{{{TICKET_NUMBER_DIGITS}}})-.*\.md')
AUTO, _ = USER_STOP_VALUES   # unpacked, so the words keep one owner (constants.py); a changed length fails here
BLOCKER, HIGH, *_ = FINDING_SEVERITIES
TASKKILL_GONE = 128                  # taskkill's exit code when the process is already gone
SCRATCH_CONFIG = ('user.name=anomaly bench', 'user.email=bench@example.invalid',
                  'commit.gpgsign=false')   # the scratch commit's config; make_scratch adds an empty hooks folder
SCRATCH_MESSAGE = 'chore: start'     # the message of the scratch repository's one commit
SCRATCH_BRANCH = 'main'              # the scratch repository's branch, whatever git's default branch is
# A/B result: each B run's minutes (per the judge) this far below the A mean
REPLAY_MINUTES_CUT_PCT = 15
# the optional A/B config key `judge`: its value -> (the run record field the minutes condition reads, its wording)
REPLAY_JUDGES = {'ticket_minutes': ('minutes_per_ticket', 'elapsed minutes per merged ticket'),
                 'run_minutes': ('run_minutes', 'whole-run minutes')}
REPLAY_JUDGE_DEFAULT = 'ticket_minutes'
REPLAY_DOLLARS_RISE_PCT = 20         # A/B result: the mean B list-price dollars at most this far above the A mean
UNITTEST_RAN = re.compile(r'^Ran (\d+) tests? in ', re.M)
UNITTEST_SUMMARY = re.compile(r'^(?:OK|FAILED)(?: \(([^)]*)\))?\s*$', re.M)
UNITTEST_COUNT = re.compile(r'([a-z ]+)=(\d+)')
# `Tests  1 failed | 2 passed (3)`
VITEST_SUMMARY = re.compile(r'^\s*Tests\s+(.*\d+ (?:passed|failed).*?)\s+\(\d+\)\s*$', re.M)
VITEST_COUNT = re.compile(r'(\d+) (passed|failed)')
ANSI_COLOUR = re.compile(r'\x1b\[[0-9;]*m')   # a terminal colour code, as vitest prints around its counts


@dataclass(frozen=True)
class Place:
    file: str
    first: int
    last: int


@dataclass(frozen=True)
class Item:
    """A planted defect or a decoy."""
    id: str
    places: tuple
    rule: str = ''
    min_severity: str = ''
    category: tuple = ()
    unverified: bool = False
    defect_class: str = ''   # the `class` field; shown nowhere and never matched


@dataclass(frozen=True)
class Fixture:
    name: str
    defects: tuple
    decoys: tuple
    holdout: bool = False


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


@dataclass(frozen=True)
class Finding:
    severity: str
    path: str
    line: int
    problem: str
    fix: str
    state: str
    cause: str = ''

    @property
    def category(self):
        return category_of(self.problem)


@dataclass(frozen=True)
class FalseHigh:
    finding: Finding
    decoy: str


@dataclass(frozen=True)
class Run:
    found: tuple
    at_min: tuple
    category_right: tuple
    missed: tuple
    false_high: tuple
    true_findings: int   # findings of Medium or higher that match a planted defect
    findings: int        # findings of Medium or higher
    causes: tuple        # one for each id of `found`: the cause of its first hit, '' when that line names none


def category_of(text):
    """The OWASP 2021 label (`A03`) of the first label or public category name in `text`; '' when it
    holds none."""
    found = []
    label = LABEL.search(text)
    if label:
        found.append((label.start(), f'A{int(label["prefixed"] or label["bare"] or label["suffixed"]):02d}'))
    name = CATEGORY_NAME.search(text)
    if name:
        found.append((name.start(), LABEL_OF_NAME[name.group().casefold()]))
    return min(found)[1] if found else ''


def normal(path):
    """A path with forward slashes and no leading `./`."""
    path = path.replace('\\', '/')
    while path.startswith('./'):
        path = path[2:]
    return path


def parse_place(source, where, place):
    lines = place.get('lines') if isinstance(place, dict) else None
    ints = isinstance(lines, list) and len(lines) == 2 and all(type(n) is int for n in lines)
    if not (isinstance(place, dict) and isinstance(place.get('file'), str) and place['file'] and ints
            and 1 <= lines[0] <= lines[1]):
        raise RecordError(f'{source}: {where}: a place is {{"file": <path>, "lines": [first, last]}}, '
                          'with 1 <= first <= last')
    return Place(normal(place['file']), lines[0], lines[1])


def parse_item(source, kind, number, raw, planted):
    where = f'{kind}[{number}]'
    if not isinstance(raw, dict) or not isinstance(raw.get('id'), str) or not raw['id']:
        raise RecordError(f'{source}: {where}: needs an id')
    where = f'{kind} {raw["id"]}'
    places = raw.get('places', [])
    if not isinstance(places, list):
        raise RecordError(f'{source}: {where}: places is a list')
    places = tuple(parse_place(source, where, place) for place in places)
    rule = raw.get('rule', '')
    if not isinstance(rule, str):
        raise RecordError(f'{source}: {where}: rule is text')
    if not places and not rule:
        raise RecordError(f'{source}: {where}: needs places or a rule id')
    if not planted:
        return Item(raw['id'], places, rule)
    severity = raw.get('min_severity')
    if severity not in RANK or RANK[severity] > RANK[BENCH_FOUND_FLOOR]:
        allowed = ', '.join(name for name in FINDING_SEVERITIES if RANK[name] <= RANK[BENCH_FOUND_FLOOR])
        raise RecordError(f'{source}: {where}: min_severity is one of {allowed}')
    category = raw.get('category', ())
    category = (category,) if isinstance(category, str) else category
    if not isinstance(category, (list, tuple)) or ('category' in raw and not category) \
            or any(label not in LABELS for label in category):
        raise RecordError(f'{source}: {where}: category is an OWASP 2021 label such as A03, or a list of them')
    category = tuple(category)
    if not isinstance(raw.get('unverified', False), bool):
        raise RecordError(f'{source}: {where}: unverified is true or false')
    if not isinstance(raw.get('class', ''), str):
        raise RecordError(f'{source}: {where}: class is text')
    return Item(raw['id'], places, rule, severity, category, raw.get('unverified', False), raw.get('class', ''))


def load_fixture(source):
    """The Fixture in the defect list `source`; a list that does not fit raises RecordError."""
    text = files.read_input(source)
    try:
        data = json.loads(text)
    except ValueError as error:
        raise RecordError(f'{source}: not JSON ({error})') from None
    if not isinstance(data, dict):
        raise RecordError(f'{source}: the defect list is a JSON object with "defects" and "decoys"')
    groups = {}
    for kind, planted in (('defects', True), ('decoys', False)):
        raw = data.get(kind, [] if kind == 'decoys' else None)
        if not isinstance(raw, list) or (planted and not raw):
            raise RecordError(f'{source}: "{kind}" is a list{" with at least one entry" if planted else ""}')
        groups[kind] = tuple(parse_item(source, kind, number, item, planted) for number, item in enumerate(raw))
    ids = [item.id for item in groups['defects'] + groups['decoys']]
    for ident in sorted(set(ids)):
        if ids.count(ident) > 1:
            raise RecordError(f'{source}: the id {ident} is used twice')
    holdout = data.get('holdout', False)
    if not isinstance(holdout, bool):
        raise RecordError(f'{source}: "holdout" is true or false')
    return Fixture(str(data.get('fixture') or source), groups['defects'], groups['decoys'], holdout)


def parse_findings(text, source):
    """The finding lines of one run's text. Prose is skipped; a line that starts like a finding but
    does not have the shape raises RecordError naming `source` and its line number."""
    if not text.strip():
        raise RecordError(f'{source}: no text')
    findings = []
    for number, line in enumerate(text.splitlines(), start=1):
        match = FINDING.match(line)
        if match:
            findings.append(Finding(match['severity'], match['path'], int(match['line']), match['problem'],
                                    match['fix'], match['state'], match['cause'] or ''))
        elif LOOKS_LIKE_FINDING.match(line):
            raise RecordError(f'{source}:{number}: not a finding line; the shape is {SHAPE}')
    return findings


def names_rule(rule, finding):
    return bool(re.search(rf'(?<![\w-]){re.escape(rule)}(?![\w-])', f'{finding.problem} {finding.fix}'))


def matches(item, finding):
    """True when the finding names a place of the item (file, line within the range plus or minus the
    window) or quotes the item's rule id."""
    path = normal(finding.path)
    for place in item.places:
        if (path == place.file or path.endswith('/' + place.file)) \
                and place.first - BENCH_WINDOW <= finding.line <= place.last + BENCH_WINDOW:
            return True
    return bool(item.rule) and names_rule(item.rule, finding)


def score_run(fixture, findings):
    """The Run of these findings against the fixture."""
    found, at_min, category_right, causes = [], [], [], []
    counted = [finding for finding in findings if RANK[finding.severity] <= RANK[BENCH_FOUND_FLOOR]]
    for defect in fixture.defects:
        hits = [finding for finding in counted
                if matches(defect, finding) and (finding.state == 'unverified' or not defect.unverified)]
        if not hits:
            continue
        found.append(defect.id)
        causes.append(hits[0].cause)
        if any(RANK[finding.severity] <= RANK[defect.min_severity] for finding in hits):
            at_min.append(defect.id)
        if any(finding.category in defect.category for finding in hits):
            category_right.append(defect.id)
    false_high = []
    for finding in findings:
        if finding.severity in BENCH_FALSE_HIGH and not any(matches(defect, finding) for defect in fixture.defects):
            decoy = next((item.id for item in fixture.decoys if matches(item, finding)), '')
            false_high.append(FalseHigh(finding, decoy))
    missed = tuple(defect.id for defect in fixture.defects if defect.id not in found)
    true_findings = sum(1 for finding in counted if any(matches(defect, finding) for defect in fixture.defects))
    return Run(tuple(found), tuple(at_min), tuple(category_right), missed, tuple(false_high), true_findings,
               len(counted), tuple(causes))


def percent(value):
    """A percentage as a whole number; a half rounds up (not round(): that rounds a half to even)."""
    return math.floor(value + 0.5)


def recall(run, fixture):
    """The recall percentage of one run: its found defects of the fixture's planted ones."""
    return percent(100 * len(run.found) / len(fixture.defects))


def precision(run):
    """The precision percentage of one run, or None when it has no findings."""
    return percent(100 * run.true_findings / run.findings) if run.findings else None


def spread(values, unit=''):
    """The lowest and the highest of the runs' whole numbers, `range n/a` for a single one."""
    return f'range {min(values)}-{max(values)}{unit}' if len(values) > 1 else 'range n/a'


def pass_lines(found_of_runs, total):
    """pass@k and pass^k over the ids each of the k runs found: the ids of `total` found in at least one
    run, and those found in every run."""
    sets = [set(found) for found in found_of_runs]
    return [f'pass{mark}{len(sets)}: {len(ids)} of {total} ({percent(100 * len(ids) / total)}%)'
            for mark, ids in (('@', set.union(*sets)), ('^', set.intersection(*sets)))]


def render(fixture, runs, answers):
    """The output lines: the fixture, one line for each run (false Highs indented under it), then the
    median block: the median of each count, with the range on the false High, recall and precision lines,
    the pass lines and, with `answers` (bench_run.load_answers), how many causes match. For a holdout
    fixture a run line names no missed id and no false High line follows it."""
    total = len(fixture.defects)
    lines = [f'fixture {fixture.name}: {flags.plural(total, "planted defect")}, '
             f'{flags.plural(len(fixture.decoys), "decoy")}']
    for position, run in enumerate(runs, start=1):
        named = () if fixture.holdout else run.missed
        missed = f'missed {len(run.missed)}' + (f' ({", ".join(named)})' if named else '')
        shown = ('precision n/a (0 findings)' if not run.findings
                 else f'precision {precision(run)}% '
                      f'({run.true_findings} of {run.findings} findings)')
        lines.append(f'run {position}: found {len(run.found)}, found at min severity {len(run.at_min)}, '
                     f'{missed}, false High {len(run.false_high)}, '
                     f'recall {recall(run, fixture)}%, {shown}')
        for hit in () if fixture.holdout else run.false_high:
            lines.append(f'  false High: {hit.finding.path}:{hit.finding.line}'
                         + (f' (decoy {hit.decoy})' if hit.decoy else ''))

    def middle(field):
        return trends.plain(median(len(getattr(run, field)) for run in runs))

    lines.append(f'median of {flags.plural(len(runs), "run")}')
    lines.append(f'found: {middle("found")} of {total}')
    lines.append(f'found at min severity: {middle("at_min")} of {total}')
    lines.append(f'missed: {middle("missed")} of {total}')
    lines.append(f'false High: {middle("false_high")} ({spread([len(run.false_high) for run in runs])})')
    lines.append(f'recall: {percent(median(100 * len(run.found) / total for run in runs))}% '
                 f'({spread([recall(run, fixture) for run in runs], "%")})')
    with_findings = [run for run in runs if run.findings]
    if not with_findings:
        lines.append('precision: n/a (0 findings)')
    else:
        had = (f'; {len(with_findings)} of {len(runs)} runs had findings' if len(with_findings) < len(runs) else '')
        lines.append(f'precision: {percent(median(100 * run.true_findings / run.findings for run in with_findings))}% '
                     f'({spread([precision(run) for run in with_findings], "%")}{had})')
    lines += pass_lines([run.found for run in runs], total)
    if any(defect.category for defect in fixture.defects):
        lines.append(f'category right: {middle("category_right")} of {total}')
    if answers is not None:
        hits = [(ident, cause) for run in runs for ident, cause in zip(run.found, run.causes)]
        right = sum(cause in answers[ident] for ident, cause in hits)
        lines.append(f'causes: {right} of {len(hits)} match ({percent(100 * right / len(hits))}%)' if hits
                     else 'causes: n/a (0 found defects)')
    return lines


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
        items.append(Item(entry['id'], tuple(parse_place(source, where, place) for place in places)))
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
    return FactsRun(tuple(item.id for item in facts.facts if any(matches(item, answer) for answer in answers)),
                    tuple(item.id for item in facts.decoys if any(matches(item, answer) for answer in answers)))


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
    lines.append(f'found: {middle("found")} of {total} ({spread([len(run.found) for run in runs])})')
    lines.append(f'decoy hits: {middle("decoy_hits")} ({spread([len(run.decoy_hits) for run in runs])})')
    lines += pass_lines([run.found for run in runs], total)
    return lines


@dataclass(frozen=True)
class AbReplay:
    """The A/B part of a replay config: snapshot B and the spike's values."""
    snapshot_b: Path
    snapshot_commit_b: str
    spike_usd: float
    spike_minutes: float
    spike_flag_limits_login: bool
    judge: str = REPLAY_JUDGE_DEFAULT


@dataclass(frozen=True)
class Replay:
    source: Path
    start: str               # the full id of the start commit
    unit: str
    tickets: tuple           # (file name, ready-for-agent text) per ticket
    snapshot: Path
    snapshot_commit: str
    home: Path
    prompt: str
    max_budget_usd: str      # the amount as claude's option takes it
    hidden_tests: tuple      # (repository-relative path, text at the test commit) per hidden test file
    test_commit: str
    test_command: tuple
    ab: AbReplay = None      # None for a one-run config
    stories: tuple = ()      # (file name, text) per stories file of a `stories` config; tickets is () then


def ready_ticket(config, path, copied):
    """(file name, text) of the ticket at `path` as a replay copies it: `Status: ready-for-agent`, without the
    REPLAY_DROPPED_LINES, every AC box unticked, so a done ticket does not read as done, and with only the
    `Blocked by:` entries whose number is in `copied` (the ticket numbers of the copied files; `none` when no
    entry is left; a value ticket.parse reads as unreadable is left as it is). A file that is no ticket raises
    RecordError naming the `tickets` field."""
    path = paths.expand(path)
    if not path.is_file():
        raise RecordError(f'{config}: tickets: no ticket file at {path}')
    try:
        lines = ticket.split_lines(ticket.read_text(path))
        ticket.require_status(lines)
    except RecordError as error:
        raise RecordError(f'{config}: tickets: {path}: {error}') from None
    ticket.put_line(lines, 'Status', TICKET_STATUS_READY)
    for key in REPLAY_DROPPED_LINES:
        ticket.remove_lines(lines, key)
    ticket.untick(lines)
    parsed = ticket.parse(ticket.join_lines(lines))
    kept = [number for number in parsed.blockers if number in copied]
    if not parsed.blockers_unreadable and len(kept) < len(parsed.blockers):
        ticket.put_line(lines, 'Blocked by', ', '.join(kept) or 'none')
    return path.name, ticket.join_lines(lines)


def load_replay(config):
    """The Replay of the config file `config`; a missing or invalid field raises RecordError naming it. A config
    with any key of REPLAY_AB_FIELDS is an A/B config and needs every one of them."""
    text = files.read_input(config)
    try:
        data = json.loads(text)
    except ValueError as error:
        raise RecordError(f'{config}: not JSON ({error})') from None
    if not isinstance(data, dict):
        raise RecordError(f'{config}: the replay config is a JSON object with {", ".join(REPLAY_FIELDS)} '
                          f'and one of {" and ".join(REPLAY_INPUT_FIELDS)}')
    for field in REPLAY_FIELDS:
        if field not in data:
            raise RecordError(f'{config}: the replay config has no {field}')

    def refused(field, why):
        return RecordError(f'{config}: {field} {why}')

    def text_of(field):
        value = data[field]
        if not isinstance(value, str) or not value.strip():
            raise refused(field, 'is a text that is not blank')
        return value

    def texts_of(field):
        value = data[field]
        if not isinstance(value, list) or not value \
                or not all(isinstance(item, str) and item.strip() for item in value):
            raise refused(field, 'is a list of at least one text that is not blank')
        return value

    source = paths.expand(text_of('source')).resolve()
    if gitrepo.find_repo(source) != source:
        raise refused('source', f'is not the root folder of a git repository: {source}')
    start = gitrepo.resolve_commit(source, text_of('start'))
    if start is None:
        raise refused('start', f'is not a commit in {source}: {data["start"]}')
    unit = text_of('unit')
    if not records.is_slug(unit):
        raise refused('unit', f'is lowercase words joined by - (letters and digits), got: {unit}')
    given = [field for field in REPLAY_INPUT_FIELDS if field in data]
    if len(given) != 1:
        raise RecordError(f'{config}: the replay config has exactly one of {" and ".join(REPLAY_INPUT_FIELDS)}')
    input_paths = texts_of(given[0])
    copied = {match[1] for path in input_paths if (match := REPLAY_TICKET_FILE.fullmatch(paths.expand(path).name))}
    tickets = tuple(ready_ticket(config, path, copied) for path in input_paths) if given == ['tickets'] else ()
    stories = ()
    if given == ['stories']:
        expanded = [paths.expand(path) for path in input_paths]
        names = [path.name for path in expanded]
        for path in expanded:
            if not path.is_file():
                raise refused('stories', f'names no file: {path}')
        if len(set(names)) != len(names):
            raise refused('stories', 'names two files alike; each file name is copied once')
        if conduct.SEAMS_FILE in names:
            raise refused('stories', f'names a file {conduct.SEAMS_FILE}, which the seam ledger owns')
        stories = tuple((name, files.read_input(paths.expand(path))) for name, path in zip(names, input_paths))
    snapshot = paths.expand(text_of('snapshot'))
    if not snapshot.is_dir():
        raise refused('snapshot', f'is not a folder: {snapshot}')
    snapshot_commit = text_of('snapshot_commit')
    if not privacy.COMMIT_ID.fullmatch(snapshot_commit):
        raise refused('snapshot_commit', f'is not a commit id in lowercase hex: {snapshot_commit}')
    home = paths.expand(text_of('home'))
    prompt = text_of('prompt')

    def above_zero(field, unit):
        value = data[field]
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise refused(field, f'is a number of {unit} above 0, got: {value!r}')
        return value

    budget = above_zero('max_budget_usd', 'dollars')
    test_commit = gitrepo.resolve_commit(source, text_of('test_commit'))
    if test_commit is None:
        raise refused('test_commit', f'is not a commit in {source}: {data["test_commit"]}')
    hidden = []
    for path in texts_of('hidden_tests'):
        held = gitrepo.file_at(source, test_commit, path)
        if held is None:
            raise refused('hidden_tests',
                          f'names {path}, which is no file at the test commit {gitrepo.short(test_commit)}')
        hidden.append((path, held))
    test_command = tuple(texts_of('test_command'))
    ab = None
    if any(field in data for field in REPLAY_AB_FIELDS):
        for field in REPLAY_AB_FIELDS:
            if field not in data:
                raise RecordError(f'{config}: the A/B replay config has no {field}')
        snapshot_b = paths.expand(text_of('snapshot_b'))
        if not snapshot_b.is_dir():
            raise refused('snapshot_b', f'is not a folder: {snapshot_b}')
        snapshot_commit_b = text_of('snapshot_commit_b')
        if not privacy.COMMIT_ID.fullmatch(snapshot_commit_b):
            raise refused('snapshot_commit_b', f'is not a commit id in lowercase hex: {snapshot_commit_b}')
        spike_usd, spike_minutes = above_zero('spike_usd', 'dollars'), above_zero('spike_minutes', 'minutes')
        limits = data['spike_flag_limits_login']
        if type(limits) is not bool:
            raise refused('spike_flag_limits_login', f'is true or false, got: {limits!r}')
        judge = data.get('judge', REPLAY_JUDGE_DEFAULT)
        if not isinstance(judge, str) or judge not in REPLAY_JUDGES:
            raise refused('judge', f'is {" or ".join(REPLAY_JUDGES)}, got: {judge!r}')
        ab = AbReplay(snapshot_b, snapshot_commit_b, spike_usd, spike_minutes, limits, judge)
    return Replay(source, start, unit, tickets, snapshot, snapshot_commit, home, prompt, str(budget), tuple(hidden),
                  test_commit, test_command, ab, stories)


def require_auto_stops(home):
    """Refuse a home whose resolved user stops are not all `auto`, naming the first such stop, or whose
    `user_stops` key has a problem (as ports.checked refuses it): no claude flag sets them, and a stop on `ask`
    would wait for an answer a headless run never gets."""
    stops, problems = ports.resolve_user_stops(profile.load_profile(home).values)
    if problems:
        raise RecordError(f'{home}: ' + '; '.join(problems))
    for name, setting in stops.items():
        if setting.value != AUTO:
            raise RecordError(f'{home}: user stop {name} is {setting.value}; a replay needs every user stop on '
                              f'{AUTO} (profile key {USER_STOPS_KEY})')


def make_scratch(replay):
    """A new repository on SCRATCH_BRANCH in a new temporary folder whose one commit is a `git archive` of the
    start commit, made with SCRATCH_CONFIG and `core.hooksPath` at a new empty temporary folder, so neither a hook
    of the user's git configuration nor one in the new repository's own hooks folder runs on it."""
    scratch = Path(tempfile.mkdtemp(prefix=dict(EVAL_SCRATCH_PREFIXES)['bench replay']))
    with tempfile.TemporaryDirectory() as folder:
        archive = Path(folder) / 'start.tar'
        gitrepo.run(replay.source, 'archive', '--format=tar', f'--output={archive}', replay.start)
        with tarfile.open(archive) as tar:
            tar.extractall(scratch, filter='data')
    gitrepo.run(scratch, 'init', '-q', '-b', SCRATCH_BRANCH)
    scratch_commit(scratch, SCRATCH_MESSAGE)
    return scratch


def scratch_commit(repo, message):
    """Commit everything in the scratch repository `repo` with SCRATCH_CONFIG and `core.hooksPath` at a new empty
    temporary folder, so no hook runs."""
    gitrepo.run(repo, 'add', '--all', '--force')
    with tempfile.TemporaryDirectory(prefix='anomaly-replay-hooks-') as hooks:
        gitrepo.run(repo, 'commit', '-q', '-m', message, config=(*SCRATCH_CONFIG, f'core.hooksPath={hooks}'))


class TreeKillError(RecordError):
    """A process tree that kill_tree could not kill: its command did start, and may still be running."""


def kill_tree(process):
    """Kill the process and every process it started: `taskkill /F /T` on Windows, its process group elsewhere
    (run_limited starts it in a new session). A plain kill ends only a `claude.cmd` wrapper, and the claude
    process under it outlives the wall-time limit. A failed `taskkill`, or one of these calls refused by the system,
    raises TreeKillError naming the pid; a process or process group already gone (TASKKILL_GONE, ProcessLookupError)
    is not an error."""
    try:
        if sys.platform == 'win32':
            done = subprocess.run(['taskkill', '/F', '/T', '/PID', str(process.pid)], capture_output=True, text=True,
                                  encoding='utf-8', errors='replace')
            if done.returncode not in (0, TASKKILL_GONE):
                raise TreeKillError(f'taskkill could not kill the process tree of pid {process.pid} (exit code '
                                    f'{done.returncode}): {(done.stderr or done.stdout).strip()}')
        else:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError as error:
        raise TreeKillError(f'could not kill the process tree of pid {process.pid}: {error}') from None


def run_limited(command, folder, timeout, env=None, text=None):
    """(completed process, whether the wall-time limit `timeout` (seconds; None: no limit) ended it) of `command` in
    `folder`, started in a new session elsewhere than Windows, with `text` on standard input (None: an empty input,
    so it never reads the operator's terminal). At the limit its process tree is killed (kill_tree) and the output
    it left is collected; when the tree kill fails, the process itself is killed before the error. An OSError of the
    start is raised."""
    process = subprocess.Popen(command, cwd=folder, env=env,
                               stdin=subprocess.DEVNULL if text is None else subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8',
                               errors='replace', start_new_session=sys.platform != 'win32')
    with process:
        try:
            stdout, stderr = process.communicate(text, timeout=timeout)
            timed_out = False
        except subprocess.TimeoutExpired:
            try:
                kill_tree(process)
            except RecordError:
                process.kill()   # else Popen's exit waits for a process the tree kill left running
                raise
            stdout, stderr = process.communicate()
            timed_out = True
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr), timed_out


def session_row(session, projects, ticket_key):
    """The row measure computes for this session's transcripts (`<projects>/<project>/<session>.jsonl`
    and its subagent files), or None when no transcript of it is there or measure gives no row for it."""
    if not isinstance(session, str) or not session or Path(session).name != session:
        return None
    for main in sorted(projects.glob(f'*/{glob.escape(session)}.jsonl')):
        row, _ = metrics.summarize_session(session, main.parent.name, main, metrics.subagent_files(main), ticket_key)
        return row
    return None


def session_cost(session, projects, ticket_key):
    """The `cost_usd` of the session_row of this session, or None when there is none."""
    row = session_row(session, projects, ticket_key)
    return row['cost_usd'] if row else None


def session_dollars(session, projects, ticket_key):
    """The `total` of `session_cost`, or None when that is None."""
    cost = session_cost(session, projects, ticket_key)
    return cost['total'] if cost else None


def unittest_counts(output):
    """(passed, failed) from the last unittest summary in `output` (failed: failures and errors; a skipped test
    is neither), or None when it holds none."""
    ran = UNITTEST_RAN.findall(output)
    summary = UNITTEST_SUMMARY.findall(output)
    if not ran or not summary:
        return None
    counts = {name.strip(): int(value) for name, value in UNITTEST_COUNT.findall(summary[-1])}
    failed = counts.get('failures', 0) + counts.get('errors', 0)
    return int(ran[-1]) - failed - counts.get('skipped', 0), failed


def vitest_counts(output):
    """(passed, failed) from the last vitest `Tests` summary line in `output` (colour codes removed), or None when it
    holds none."""
    summary = VITEST_SUMMARY.findall(ANSI_COLOUR.sub('', output))
    if not summary:
        return None
    counts = {word: int(number) for number, word in VITEST_COUNT.findall(summary[-1])}
    return counts.get('passed', 0), counts.get('failed', 0)


def hidden_test_counts(output):
    """(passed, failed) from the first test-runner parser that reads `output`, or (None, None) when none does."""
    for parser in (unittest_counts, vitest_counts):
        counts = parser(output)
        if counts is not None:
            return counts
    return None, None


def run_hidden_tests(replay, scratch, timeout=None):
    """Write the hidden test files into the scratch repository, run the test command there; (passed, failed),
    (None, None) when the wall-time limit `timeout` (seconds, run_limited) ends it. The command's first word is
    looked up on PATH, so a `.cmd` wrapper starts on Windows; a first word with a path separator is looked up
    under the scratch repository, not the current folder. A hidden test file whose resolved target is outside the
    resolved folder raises RecordError before anything is written."""
    for path, _ in replay.hidden_tests:
        if not (scratch / path).resolve().is_relative_to(scratch.resolve()):
            raise RecordError(f'hidden_tests: {path} resolves outside the folder the tests run in ({scratch})')
    for path, text in replay.hidden_tests:
        files.write_text(scratch / path, text)
    first, *rest = replay.test_command
    if os.sep in first or (os.altsep and os.altsep in first):
        first = str(scratch / first)
    try:
        done, timed_out = run_limited([shutil.which(first) or first, *rest], scratch, timeout)
    except OSError as error:
        raise RecordError(f'cannot run the test command: {error}') from None
    return (None, None) if timed_out else hidden_test_counts(f'{done.stdout}\n{done.stderr}')


def write_record(path, record):
    files.write_text(path, json.dumps(record, indent=2) + '\n')


def build_run(replay, path, environ, timeout=None, runner=None):
    """The one-run steps up to the run record: a scratch repository with the ready tickets (or the `stories`
    files in `.anomaly/<unit>/` under their own names, with no ticket) and an empty seam
    ledger, the headless host replay run, and the run record written to `path` without test counts, so a paid run's
    data survives a test command that cannot start. Returns (scratch, its start commit, the run's session id, record)."""
    if runner is None:
        runner = hosts.get_host(paths.DEFAULT_HOST).replay
    scratch = make_scratch(replay)
    first = gitrepo.resolve_commit(scratch, 'HEAD')
    for name, text in replay.tickets:
        files.write_text(scratch / '.anomaly' / replay.unit / 'tickets' / name, text)
    for name, text in replay.stories:
        files.write_text(scratch / '.anomaly' / replay.unit / name, text)
    files.write_text(scratch / '.anomaly' / replay.unit / conduct.SEAMS_FILE, '')
    run = runner.run(scratch=scratch, snapshot=replay.snapshot, home=replay.home, prompt=replay.prompt,
                     max_budget_usd=replay.max_budget_usd, timeout=timeout, run_limited=run_limited)
    session = run['session_id']
    ticket_key = profile.ticket_key_pattern(profile.load_profile(replay.home))
    record = {'snapshot_commit': replay.snapshot_commit, 'start': run['start'], 'end': run['end'],
              'exit_code': run['exit_code'],
              'list_price_usd': session_dollars(session, paths.resolve_projects(None, environ), ticket_key),
              'capped': run['capped'], 'passed': None, 'failed': None}
    write_record(path, record)
    return scratch, first, session, record


def add_test_counts(replay, scratch, path, record, folder=None, timeout=None):
    """Run the hidden tests in `folder` (default: the scratch repository) under the wall-time limit `timeout` and
    add their counts to the record."""
    record['passed'], record['failed'] = run_hidden_tests(replay, folder or scratch, timeout)
    write_record(path, record)
    print(f'scratch repository: {scratch}')
    print(f'run record: {path}')


def minutes_per_ticket(replay, session):
    """The elapsed minutes per merged ticket of the run session's `build` lines of the config's unit in the home's
    `work-units.jsonl` (worklog.elapsed_per_merged), or None when the session is unknown or merged no ticket."""
    builds = [row for row in records.load_work_units(replay.home)
              if session and row.get('session') == session and row.get('feature') == replay.unit
              and row.get('stage') == WORKLOG_BUILD_STAGE]
    if not builds:
        return None
    return worklog.elapsed_per_merged(worklog.unit_report(replay.unit, builds, {}))


def whole_run_minutes(record):
    """The minutes from the run record's `start` to its `end`, or None when either is missing."""
    if record['start'] is None or record['end'] is None:
        return None
    span = datetime.fromisoformat(record['end']) - datetime.fromisoformat(record['start'])
    return span.total_seconds() / 60


def result_tree(scratch, first):
    """(ref, folder, fallback) of a run's result: of the local branches other than SCRATCH_BRANCH whose tip is ahead
    of the start commit `first`, the one whose tip contains every other ahead tip (`git merge-base --is-ancestor`),
    and the folder `git worktree list` shows it checked out in when that is the scratch folder or the one beside it
    named with REPLAY_RESULT_SUFFIX, and neither it nor that folder is a symlink or junction; else a new detached
    worktree of it in that folder beside the scratch folder; a link that stands there raises RecordError naming it
    and asking for its removal (bench never deletes it).
    Such branches that all stand at one tip count as one, the first by name. With no such branch, or more than one
    tip, HEAD and the scratch folder, and fallback True."""
    names = gitrepo.run(scratch, 'for-each-ref', '--format=%(refname:short)', 'refs/heads/').stdout.splitlines()
    ahead = [name for name in names if name != SCRATCH_BRANCH
             and int(gitrepo.run(scratch, 'rev-list', '--count', f'{first}..refs/heads/{name}').stdout.strip())]

    def contains(outer, inner):
        return gitrepo.is_ancestor(scratch, f'refs/heads/{inner}', f'refs/heads/{outer}')

    results = [name for name in ahead if all(contains(name, other) for other in ahead if other != name)]
    if len({gitrepo.resolve_commit(scratch, f'refs/heads/{name}') for name in results}) != 1:
        return 'HEAD', scratch, True
    result = results[0]
    folder = scratch.parent / f'{scratch.name}{REPLAY_RESULT_SUFFIX}'
    for block in gitrepo.run(scratch, 'worktree', 'list', '--porcelain').stdout.split('\n\n'):
        lines = block.splitlines()
        if f'branch refs/heads/{result}' in lines:
            held = Path(next(line for line in lines if line.startswith('worktree '))[len('worktree '):])
            linked = any(path.is_symlink() or path.is_junction() for path in (held, folder))
            if not linked and held.resolve() in (scratch.resolve(), folder.resolve()):
                return result, held, False
    if folder.is_symlink() or folder.is_junction():   # bench never deletes it: the link may lead to the user's files
        raise RecordError(f'the result folder {folder} is a link, so no worktree can be added there; remove the '
                          f'link and run again')
    # detached, since git refuses a second worktree on a branch that is checked out in another folder
    gitrepo.run(scratch, 'worktree', 'add', '-q', '--detach', str(folder), result)
    return result, folder, False


def run_review(replay, scratch, first, ref, timeout, runner=None):
    """(answer text, whether a limit ended it) of one cumulative review of the run's result, from `first` (the
    scratch repository's start commit) to `ref`, run with `replay`'s snapshot and `--max-budget-usd` and the
    wall-time limit `timeout`."""
    if runner is None:
        runner = hosts.get_host(paths.DEFAULT_HOST).replay
    run = runner.run(scratch=scratch, snapshot=replay.snapshot, home=replay.home,
                     prompt=REVIEW_PROMPT.format(start=first, result=ref),
                     max_budget_usd=replay.max_budget_usd, timeout=timeout, run_limited=run_limited)
    return run['result_text'], run['capped']


def review_counts(text, kept, run_name):
    """(Blocker count, High count) of the finding lines of a review answer `text`. An answer parse_findings refuses
    is written to `kept`, then raises RecordError naming the run `run_name`."""
    try:
        findings = parse_findings(text, f'the review of {run_name}')
    except RecordError as error:
        files.write_text(kept, text)
        raise RecordError(f'{run_name}: the review answer is kept in {kept}: {error}') from None
    return (sum(finding.severity == BLOCKER for finding in findings),
            sum(finding.severity == HIGH for finding in findings))


def known_mean(values):
    """The mean of the values that are not None, or None when every one is."""
    known = [value for value in values if value is not None]
    return sum(known) / len(known) if known else None


def replay_result(a_runs, b_runs, judge=REPLAY_JUDGE_DEFAULT):
    """The result line of an A/B replay over the run records of the A runs and the B runs: `result: void: <reason>`
    when an A run or its review hit its cap (the first one named), no A run has elapsed minutes per merged ticket
    (`judge` `ticket_minutes`; with `run_minutes` the whole-run minutes of the run records' `run_minutes` instead),
    no run of an arm has list-price dollars (A first) or an A run has no hidden tests passed count (the first one
    named); else `result: pass`, or `result: fail: ` and each failed condition, joined by `; `, in the order of the
    rule: each B run's minutes at least REPLAY_MINUTES_CUT_PCT below the mean of the A runs that have a value (a B
    run with none fails), the mean B dollars at most REPLAY_DOLLARS_RISE_PCT above the mean A dollars, B's hidden
    tests passed not fewer and B's Blocker plus High not more than A's (sums over runs), and each B run and its
    review under its cap. A dollars value that is None is left out of its arm's mean; a B passed, Blocker or High
    count that is None adds none."""
    for number, run in enumerate(a_runs, start=1):
        if run['capped']:
            return f'result: void: A run {number} hit its cap'
        if run['review_capped']:
            return f'result: void: A run {number} review hit its cap'
    key, label = REPLAY_JUDGES[judge]
    a_minutes = known_mean(run[key] for run in a_runs)
    if a_minutes is None:
        return f'result: void: no A run has {label}'
    a_dollars = known_mean(run['list_price_usd'] for run in a_runs)
    b_dollars = known_mean(run['list_price_usd'] for run in b_runs)
    for arm, dollars in (('A', a_dollars), ('B', b_dollars)):
        if dollars is None:
            return f'result: void: no {arm} run has list-price dollars'
    for number, run in enumerate(a_runs, start=1):
        if run['passed'] is None:
            return f'result: void: A run {number} has no hidden tests passed count'
    failed = []
    for number, run in enumerate(b_runs, start=1):
        minutes = run[key]
        if minutes is None:
            failed.append(f'B run {number} has no {label}')
        elif minutes * 100 > a_minutes * (100 - REPLAY_MINUTES_CUT_PCT):
            failed.append(f'B run {number} {label} {minutes:.1f} not '
                          f'{REPLAY_MINUTES_CUT_PCT}% below A mean {a_minutes:.1f}')
    if b_dollars * 100 > a_dollars * (100 + REPLAY_DOLLARS_RISE_PCT):
        failed.append(f'B mean dollars {b_dollars:.2f} above {1 + REPLAY_DOLLARS_RISE_PCT / 100:g}x '
                      f'A mean {a_dollars:.2f}')
    a_passed = sum(run['passed'] for run in a_runs)
    b_passed = sum(run['passed'] or 0 for run in b_runs)   # a B run with no count reads as none passed, never better
    if b_passed < a_passed:
        failed.append(f'B hidden tests passed {b_passed} fewer than A {a_passed}')
    a_found = sum(run['blocker'] + run['high'] for run in a_runs)
    b_found = sum((run['blocker'] or 0) + (run['high'] or 0) for run in b_runs)   # null after a capped review
    if b_found > a_found:
        failed.append(f'B Blocker plus High {b_found} more than A {a_found}')
    for number, run in enumerate(b_runs, start=1):
        if run['capped']:
            failed.append(f'B run {number} hit its cap')
        if run['review_capped']:
            failed.append(f'B run {number} review hit its cap')
    return 'result: fail: ' + '; '.join(failed) if failed else 'result: pass'


def register(commands, common):
    command = commands.add_parser('bench', help='score a reviewer or reader agent against a bench fixture, or replay '
                                                'frozen tickets headless under a plugin snapshot, or run plugin sets or a user fixture headless, '
                                                'or run skill eval cases with and without the plugin')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    score = actions.add_parser('score', parents=[common],
                               help='found, found at min severity, missed, false High, recall and precision of 1 to 3 runs '
                                    '(the median)')
    score.add_argument('defects', help="the fixture's defect list (defects.json)")
    score.add_argument('findings', nargs='+',
                       help='one file of finding lines for each run, one to three (- reads standard input)')
    score.set_defaults(handler=run_score)
    facts = actions.add_parser('facts', parents=[common],
                               help='expected facts found and decoys hit by 1 to 3 answer runs (the median)')
    facts.add_argument('facts', help="the fixture's facts list (facts.json)")
    facts.add_argument('answers', nargs='+',
                       help='one file of answer lines for each run, one to three (- reads standard input)')
    facts.set_defaults(handler=run_facts)
    replay = actions.add_parser('replay', parents=[common],
                                help='run frozen tickets once headless in a scratch repository and record the run')
    replay.add_argument('config', help='the replay config (JSON)')
    over_cap = 'start also when the eval spend of this month has reached the eval cap (profile key eval_month_usd)'
    replay.add_argument('--over-cap', action='store_true', help=over_cap)
    replay.set_defaults(handler=run_replay)
    from . import bench_run   # here, not at the top: bench_run imports this module
    run = actions.add_parser('run', parents=[common],
                             help='run plugin bench sets, or a user fixture, headless and print their bench score lines')
    run.add_argument('set', nargs='?', help='the set name (code, security, feature, feature-rules, '
                                            'feature-cumulative, docs, plan-spec or plan-tickets, or with --holdout '
                                            f'{" or ".join(bench_run.HOLDOUT_SETS)}); with no set, no --all and no '
                                            '--holdout the sets are listed and nothing runs')
    run.add_argument('--all', action='store_true',
                     help='run every plugin set that needs no --holdout, in the order of the list')
    run.add_argument('--holdout', action='store_true', help='run the holdout sets: all of them, or the one named')
    run.add_argument('--runs', type=int, default=3,
                     help=f'run the set this many times, up to {BENCH_MAX_RUNS}, and score the median (default: 3)')
    run.add_argument('--agent', help="the agent to run, the file <--plugin folder>/agents/<name>.md "
                                     "(required with --fixture; a plugin set defaults to its own agent)")
    run.add_argument('--fixture', help="a fixture folder to run --agent on; its set name is the fixture value "
                                       "of its defects.json; a fixture with a layout other than base/ and change/ "
                                       "needs --mode")
    run.add_argument('--max-usd', type=float,
                     help=f'the dollar cap of the run (default: {REPLAY_CAP_FACTOR:g} times the dollars of the first '
                          'uncapped priced run of the set, agent and model in bench-runs.jsonl)')
    run.add_argument('--max-minutes', type=float,
                     help=f'the wall-time cap of the run, in minutes (default: {REPLAY_CAP_FACTOR:g} times the '
                          'minutes of that run)')
    run.add_argument('--model', help="the run's model (default: the model role of the agent)")
    run.add_argument('--plugin', help='the plugin folder to run (default: the one the CLI runs from)')
    run.add_argument('--mode', choices=bench_run.MODES, help="the prompt mode (default: the set's folder gives it)")
    run.add_argument('--before', help='the plugin folder from before a change: a holdout run is compared with the '
                                      'latest clean call of its agent file')
    run.add_argument('--over-cap', action='store_true', help=over_cap)
    run.set_defaults(handler=bench_run.run_command)
    from . import bench_skill   # here, not at the top: bench_skill imports this module
    skill = actions.add_parser('skill', parents=[common],
                               help='run skill eval cases headless, each with the plugin and without it')
    skill.add_argument('case', nargs='?', help='the case name; with no case and no --all the cases are listed and '
                                               'nothing runs')
    skill.add_argument('--all', action='store_true', help='run every case, in name order')
    skill.add_argument('--runs', type=int, default=1,
                       help=f'run both arms this many times, up to {BENCH_MAX_RUNS} (default: 1)')
    skill.add_argument('--max-total-usd', type=float,
                       help='the dollar limit of the whole call (required whenever a run would start)')
    skill.add_argument('--max-minutes', type=float, default=BENCH_SKILL_MINUTES,
                       help=f'the wall-time limit of each run, in minutes (default: {BENCH_SKILL_MINUTES})')
    skill.add_argument('--model', default=BENCH_SKILL_MODEL,
                       help=f'the model of both arms (default: {BENCH_SKILL_MODEL})')
    skill.add_argument('--plugin', help='the plugin folder of the with-arm (default: the one the CLI runs from); the '
                                        'cases always come from the latter')
    skill.add_argument('--over-cap', action='store_true', help=over_cap)
    skill.set_defaults(handler=bench_skill.run_command)


def run_score(args, environ):
    if len(args.findings) > BENCH_MAX_RUNS:
        raise RecordError(f'bench score takes 1 to {BENCH_MAX_RUNS} runs, got {len(args.findings)}')
    from . import bench_run   # here, not at the top: bench_run imports this module
    fixture = load_fixture(args.defects)
    answers = bench_run.load_answers(args.defects, fixture)
    runs = [score_run(fixture, parse_findings(files.read_input(source), source)) for source in args.findings]
    for line in render(fixture, runs, answers):
        print(line)
    return 0


def run_facts(args, environ):
    if len(args.answers) > BENCH_MAX_RUNS:
        raise RecordError(f'bench facts takes 1 to {BENCH_MAX_RUNS} runs, got {len(args.answers)}')
    facts = load_facts(args.facts)
    results = [score_facts(facts, parse_answers(files.read_input(source), source)) for source in args.answers]
    for line in render_facts(facts, results):
        print(line)
    return 0


def run_replay(args, environ):
    replay = load_replay(args.config)
    host = hosts.get_host(paths.resolve_host(args.host, environ,
                                             profile.default_host(profile.load_profile(replay.home))))
    if host.replay is None:
        raise RecordError(f'bench replay is not supported for host {host.name}: no headless replay driver')
    require_auto_stops(replay.home)
    home = paths.resolve_home(args.home, environ)   # of the user: the cap and the spend are not the config home's
    eval_spend.check_cap('bench replay', home=home, data=paths.resolve_data(args.data, environ, home),
                         host_name=host.name, now=args.now, over_cap=args.over_cap, environ=environ)
    if replay.ab is None:
        path = replay.home / REPLAY_RECORD_FILE
        scratch, first, _, record = build_run(replay, path, environ, runner=host.replay)
        record['result_ref'], folder, record['result_fallback'] = result_tree(scratch, first)
        write_record(path, record)
        add_test_counts(replay, scratch, path, record, folder, REPLAY_TEST_MINUTES * 60)
        return 0
    ab = replay.ab
    budget = str(REPLAY_CAP_FACTOR * ab.spike_usd)
    timeout = None if ab.spike_flag_limits_login else REPLAY_CAP_FACTOR * ab.spike_minutes * 60
    test_timeout = REPLAY_TEST_MINUTES * 60 if ab.spike_flag_limits_login else timeout
    arms = {'A': replace(replay, max_budget_usd=budget),
            'B': replace(replay, snapshot=ab.snapshot_b, snapshot_commit=ab.snapshot_commit_b, max_budget_usd=budget)}
    runs = {}
    for arm, armed in arms.items():
        for run in range(1, REPLAY_RUNS_PER_ARM + 1):
            path = replay.home / REPLAY_ARM_RECORD_FILE.format(arm=arm, run=run)
            scratch, first, session, record = build_run(armed, path, environ, timeout, runner=host.replay)
            record['minutes_per_ticket'] = minutes_per_ticket(replay, session)
            record['run_minutes'] = whole_run_minutes(record)
            ref, folder, record['result_fallback'] = result_tree(scratch, first)
            record['result_ref'] = ref
            write_record(path, record)
            add_test_counts(replay, scratch, path, record, folder, test_timeout)   # before the review: it cannot edit them
            text, record['review_capped'] = run_review(arms['A'], scratch, first, ref, timeout, runner=host.replay)
            write_record(path, record)
            if record['review_capped'] and not text.strip():   # a capped review that left no answer: counts unknown
                record['blocker'] = record['high'] = None
            else:
                record['blocker'], record['high'] = review_counts(
                    text, replay.home / REPLAY_REVIEW_FILE.format(arm=arm, run=run), f'{arm} run {run}')
            write_record(path, record)
            runs.setdefault(arm, []).append(record)
    print(replay_result(runs['A'], runs['B'], ab.judge))
    return 0
