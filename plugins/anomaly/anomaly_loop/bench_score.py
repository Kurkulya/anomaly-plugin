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
"""
import json
import math
import re
from dataclasses import dataclass
from statistics import median

from . import files, flags, trends
from .constants import (BENCH_FALSE_HIGH, BENCH_FOUND_FLOOR, BENCH_WINDOW, FINDING, FINDING_SEVERITIES,
                        LOOKS_LIKE_FINDING, OWASP_2021)
from .files import RecordError

RANK = {name: number for number, name in enumerate(FINDING_SEVERITIES)}
LABEL = re.compile(   # A03 and A10 stand bare; a one-digit A3 needs the OWASP prefix or the :2021 suffix (A1 is a cell)
    r'(?<!\w)(?:OWASP[- ]?A(?P<prefixed>0?[1-9]|10)|A(?P<bare>0[1-9]|10)|A(?P<suffixed>[1-9])(?=:2021))(?!\w)')
LABELS = tuple(label for label, _ in OWASP_2021)
CATEGORY_NAME = re.compile(r'(?<!\w)(?:' + '|'.join(re.escape(name) for _, name in OWASP_2021) + r')(?!\w)',
                           re.IGNORECASE)
LABEL_OF_NAME = {name.casefold(): label for label, name in OWASP_2021}
SHAPE = ('- [<severity>] <path>:<line> <dash> <problem> <dash> fix: <fix> <dash> <observed|unverified>, '
         'optionally followed by · cause: <cause>, where <dash> is an em dash (U+2014)')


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
