"""lens tally: count what each lens (a reviewer, the interview, build's model pick) came to, run by run,
and hand one batch per session to `observe apply`.

  lens tally add --session S --lens L --accepted N --rejected N [--revised N] [--serious N]   store one lens's counts over its rounds
  lens tally add --session S --item L:N:N[:N[:N]] [--item L:N:N[:N[:N]] ...]                  store several lenses' counts in one call
  lens tally add ... [--severity L:first|fix:B,H,M,L,N ...]                                   add the findings by severity and round
  lens tally sum --session S                                                                  sum a session's runs into one batch

`observe` keeps one lens line per lens per session (observe.record_lenses), so a review that runs
several times in a session cannot hand it each run: the runs are stored apart and each sum holds
the session's totals so far, which replace the session's line in home (ADR-0021).
`add` appends {session, lens, accepted, rejected[, severity][, review]} to `lens-tally.jsonl` in the data folder, never in
home (the tally is throwaway until it is summed); `review`, passed by `--review`, names the review the line
belongs to (review_mark, ADR-0082) and a line without it has no mark; `revised` (accepted findings whose fix differed
from the one the reviewer proposed, never more than accepted) and `serious` (accepted findings that were
Blocker or High, never more than accepted) are each added only when passed. A `--severity` (repeatable, one per
lens and round) adds `severity`: {"first": [B,H,M,L,N], "fix": [B,H,M,L,N]} to the line of its lens, a round not
passed as five zeros; it is for a lens that has exactly one item and is no `interview`, `model_pick` or
`model_pick_wide`, and the ten counts equal accepted plus rejected (severity_by_lens; ADR-0087;
severity_well_formed checks a stored key). With
several `--item`s it writes one such line per item, in the given order, after every item is checked, so
one bad item writes none; `--item` and the `--lens` form are never mixed in one call, and a lens name
with ":" uses the `--lens` form (an item splits on every ":"). `sum`
adds up the runs of one session per lens, in the order the lenses first appeared (of the lines of one lens with the same
`review` mark only the last counts, so a second close of one review does not count its lens twice), and writes
{"lenses": [...]} (the lens entries observe.py reads: session, lens, accepted, rejected, and revised or
serious when at least one run of that lens had it; a run without it counts 0 there; `severity`, its lists added per
round, only when at least one kept line of that lens has a well-formed key and every other is well-formed or keyless with no findings (ten zeros), so a malformed key is ignored and its counts still add) to
`lens-batch-<session>.json` in the data folder; it prints that path and nothing else, and the review
skill then runs `observe apply --file <path>`. A session with no runs is an error (a mistyped session
id must not look like an empty review). The tally is never rewritten, so summing again gives the
same batch after the same lines; a new line of a new review gives larger totals, and a second line of
a review already in the tally replaces that review's earlier line in the sum, so the totals can also
shrink. observe writes nothing for the same totals, replaces the session's line with larger ones, and
refuses a batch with a smaller one unless `--lower` is passed.

Session and lens names are single tokens (privacy.check_identifier, ADR-0003). The session also names
the batch file, so it holds no ":" either (privacy.check_file_token), in `add` as in `sum`. A lens is
one of the known lenses (allowed_names): each core reviewer under its short name (`anomaly:code` is
`code`), each environment reviewer under its adapter name, and a lens adapter (a `reviewers.<lens>` line)
under its lens, `code` or `security`, never its adapter name, read from the `reviewers` port (ports.resolve),
`plan`, the plan-gate reviewer, `interview`, the interview's own recommendations, and `model_pick` and
`model_pick_wide`, build's verdict on an `implement` and an `implement_wide` ticket's model pick.
"""
import argparse

from . import denied, files, paths, ports, privacy, records, records_lines
from .constants import FINDING_SEVERITIES, LENS_BATCH_FILE, LENS_TALLY_FILE, REVIEWERS_KEY
from .files import RecordError

LABEL = 'lens tally'
REVIEWERS_PORT = REVIEWERS_KEY
PLAN_LENS = 'plan'   # the plan-gate reviewer (`anomaly:plan`) is no port reviewer, so its lens is always allowed
INTERVIEW_LENS = 'interview'   # the interview's recommendations (accepted, rejected, revised) are no port reviewer's, so this lens is always allowed too
MODEL_PICK_LENS = 'model_pick'   # build's verdict on an `implement` ticket's model pick (accepted, rejected) is no port reviewer's either
MODEL_PICK_WIDE_LENS = 'model_pick_wide'   # the same verdict on an `implement_wide` ticket, kept apart from `model_pick`
OPTIONAL_COUNTS = tuple(records_lines.PART_OF_ACCEPTED)   # revised, serious: subsets of accepted, stored only when passed
SEVERITY_ROUNDS = ('first', 'fix')   # the two rounds of a line's `severity` key, in the order stored
NO_SEVERITY_LENSES = (INTERVIEW_LENS, MODEL_PICK_LENS, MODEL_PICK_WIDE_LENS)   # only reviewer lenses rank findings by severity (ADR-0087)


def is_run(row):
    """True for a tally line that holds a lens name, two counts of 0 or more, and for each of revised and
    serious no count or a count of 0 or more."""
    return isinstance(row.get('lens'), str) and records.is_count(row.get('accepted')) \
        and records.is_count(row.get('rejected')) \
        and all(key not in row or records.is_count(row[key]) for key in OPTIONAL_COUNTS)


def sum_runs(rows, session):
    """One {session, lens, accepted, rejected[, revised][, serious]} per lens: the counts of the runs of
    `session` added up, in the order the lenses first appear; `revised` and `serious` are each there when a
    kept run of that lens had it. Of the lines of one lens that carry the same `review` mark only the last
    is kept (a second close of one review replaces its first); a line with no mark, or a mark that is not
    text, is always kept. Lines of other sessions, and lines that are no run, are skipped. A `severity` key is no
    part of is_run: a malformed one never rejects a line. `severity` is added only when at least one kept line of the
    lens has a well-formed key (severity_well_formed) and every other kept line is well-formed or has no key with
    accepted plus rejected 0, which counts as ten zeros: the lists add per round, position by position; a lens with
    a kept line that has a malformed key, or no key and findings, or with no well-formed key at all, gets none, as a
    partial sum would not equal accepted plus rejected (D-22)."""
    kept = {}
    for row in rows:
        if row.get('session') == session and is_run(row):
            mark = row.get('review')
            kept.setdefault(row['lens'], {})[mark if isinstance(mark, str) else object()] = row
    totals = []
    for name, runs in kept.items():
        total = {'session': session, 'lens': name, 'accepted': 0, 'rejected': 0}
        for row in runs.values():
            total['accepted'] += row['accepted']
            total['rejected'] += row['rejected']
            for key in OPTIONAL_COUNTS:
                if key in row:
                    total[key] = total.get(key, 0) + row[key]
        if all(severity_well_formed(row) or keyless_zero(row) for row in runs.values()) \
                and any(severity_well_formed(row) for row in runs.values()):
            total['severity'] = {round_name: [sum(counts) for counts in zip(*(
                row['severity'][round_name] if 'severity' in row else [0] * len(FINDING_SEVERITIES)
                for row in runs.values()))]
                                 for round_name in SEVERITY_ROUNDS}
        totals.append(total)
    return totals


def lens_name(reviewer):
    """The lens of one reviewer of the base `reviewers` line: a core reviewer under its short name
    (`anomaly:code` is `code`), an environment reviewer under its adapter name. The agent of a
    `reviewers.<lens>` line is no such reviewer: it counts under its lens (allowed_names)."""
    return reviewer.split(':', 1)[1] if reviewer in ports.core_default(REVIEWERS_PORT) else reviewer


def core_lenses():
    """The lenses of the core reviewers, with no profile read."""
    return tuple(lens_name(reviewer) for reviewer in ports.core_default(REVIEWERS_PORT))


def allowed_names(home):
    """The lens names the `reviewers` port gives from `home` (the override file of the current folder's repository
    over the profile), plus `plan`, `interview`, `model_pick` and `model_pick_wide`: each reviewer of the base
    line under lens_name, and each `reviewers.<lens>` line under its lens (`code` or `security`), never under the
    adapter's own name. The single owner of the review lens names."""
    resolution = ports.resolve(home)
    reviewers = ports.port(resolution, REVIEWERS_PORT).values
    lenses = (line.stack for line in resolution.ports if line.name == REVIEWERS_PORT and line.stack)
    return tuple(dict.fromkeys((*(lens_name(reviewer) for reviewer in reviewers), *lenses, PLAN_LENS, INTERVIEW_LENS,
                                MODEL_PICK_LENS, MODEL_PICK_WIDE_LENS)))


def check_names(session, lens=None):
    privacy.check_file_token(LABEL, 'session', session)
    if lens is not None:
        privacy.check_identifier(LABEL, 'lens', lens)


def check_lens(home, lens):
    """Refuse a lens that is not one of allowed_names(home), naming the allowed ones."""
    allowed = allowed_names(home)
    if lens not in allowed:
        raise RecordError(f'{LABEL}: lens {lens} is not a known lens; use one of: {", ".join(allowed)}')


def data_folder(args, environ):
    return paths.resolve_data(args.data, environ, paths.resolve_home(args.home, environ))


def item_option(text):
    """The argparse type of `--item`: (lens, accepted, rejected, revised or None, serious or None) from
    `lens:accepted:rejected[:revised[:serious]]`, each count read by records.count_option; run_add checks the
    lens. It splits on every ":" (a right split cannot tell a lens name with ":" from the optional counts), so a
    lens name with ":" uses the --lens form."""
    parts = text.split(':')
    if len(parts) not in (3, 4, 5):
        raise argparse.ArgumentTypeError('lens:accepted:rejected, lens:accepted:rejected:revised or '
                                         f'lens:accepted:rejected:revised:serious, got: {text}')
    try:
        counts = [records.count_option(count) for count in parts[1:]]
    except argparse.ArgumentTypeError as error:
        raise argparse.ArgumentTypeError(f'{text}: {error}') from None
    counts += [None] * (4 - len(counts))
    return (parts[0], *counts)


def severity_option(text):
    """The argparse type of `--severity`: (lens, round, counts) from `lens:<first|fix>:B,H,M,L,N`, the five counts in
    the order of FINDING_SEVERITIES, each read by records.count_option; the lens is checked by severity_by_lens."""
    parts = text.split(':')
    if len(parts) != 3:
        raise argparse.ArgumentTypeError(f'lens:{"|".join(SEVERITY_ROUNDS)}:B,H,M,L,N, got: {text}')
    name, round_name, counts = parts
    if round_name not in SEVERITY_ROUNDS:
        raise argparse.ArgumentTypeError(f'{text}: the round is {" or ".join(SEVERITY_ROUNDS)}, got: {round_name}')
    counts = counts.split(',')
    if len(counts) != len(FINDING_SEVERITIES):
        raise argparse.ArgumentTypeError(f'{text}: {len(FINDING_SEVERITIES)} counts in the order '
                                         f'{", ".join(FINDING_SEVERITIES)}, got {len(counts)}')
    try:
        return name, round_name, [records.count_option(count) for count in counts]
    except argparse.ArgumentTypeError as error:
        raise argparse.ArgumentTypeError(f'{text}: {error}') from None


def severity_by_lens(label, runs, severity):
    """{lens: {first: [...], fix: [...]}} of the parsed `--severity` values (severity_option), checked against `runs`
    (each (lens, accepted, rejected, ...)): a lens with exactly one run, not `interview`, `model_pick` or `model_pick_wide`, one
    value per lens and round, and the ten counts of a lens summing to its accepted plus rejected (RecordError naming
    both sums). A round not passed is five zeros. `label` starts each message."""
    totals = {name: accepted + rejected for name, accepted, rejected, *_ in runs}
    found = {}
    for name, round_name, counts in severity:
        if name in NO_SEVERITY_LENSES:
            raise RecordError(f'{label}: --severity {name}:{round_name}: {name} has no severities')
        if name not in totals:
            raise RecordError(f'{label}: --severity names lens {name}, which has no item')
        if [run[0] for run in runs].count(name) > 1:
            raise RecordError(f'{label}: --severity names lens {name}, which has more than one item')
        rounds = found.setdefault(name, {})
        if round_name in rounds:
            raise RecordError(f'{label}: --severity names lens {name} twice for round {round_name}')
        rounds[round_name] = counts
    for name, rounds in found.items():
        have = sum(sum(counts) for counts in rounds.values())
        if have != totals[name]:
            raise RecordError(f'{label}: --severity counts of lens {name} sum to {have}, not accepted plus rejected '
                              f'{totals[name]}')
    return {name: {round_name: rounds.get(round_name, [0] * len(FINDING_SEVERITIES)) for round_name in SEVERITY_ROUNDS}
            for name, rounds in found.items()}


def severity_well_formed(line):
    """True when the `severity` key of the stored line has both rounds and no other, five counts of 0 or more in each,
    and ten counts that sum to the line's accepted plus rejected (D-22, ADR-0087); the one check every reader calls."""
    severity = line.get('severity')
    if not isinstance(severity, dict) or set(severity) != set(SEVERITY_ROUNDS):
        return False
    if not (records.is_count(line.get('accepted')) and records.is_count(line.get('rejected'))):
        return False
    if not all(isinstance(counts, list) and len(counts) == len(FINDING_SEVERITIES)
               and all(records.is_count(count) for count in counts) for counts in severity.values()):
        return False
    return sum(sum(counts) for counts in severity.values()) == line['accepted'] + line['rejected']


def keyless_zero(line):
    """True for a run line with no `severity` key and no findings (accepted plus rejected 0): sum_runs counts it as ten zeros."""
    return 'severity' not in line and line['accepted'] + line['rejected'] == 0


def runs_to_add(args):
    """(lens, accepted, rejected, revised or None, serious or None) per lens of one `add` call: each `--item`, or
    the one lens of `--lens`, `--accepted`, `--rejected`, `--revised` and `--serious`. Both forms in one call, or
    a `--lens` form with a missing option, is refused."""
    single = {'--lens': args.lens, '--accepted': args.accepted, '--rejected': args.rejected, '--revised': args.revised,
              '--serious': args.serious}
    if args.items:
        given = [option for option, value in single.items() if value is not None]
        if given:
            raise RecordError(f'{LABEL}: give --item for each lens, or --lens with --accepted and --rejected for one '
                              f'lens, not both (got --item and {", ".join(given)})')
        return args.items
    missing = [option for option in ('--lens', '--accepted', '--rejected') if single[option] is None]
    if missing:
        raise RecordError(f'{LABEL}: {", ".join(missing)} missing; give --lens, --accepted and --rejected for one '
                          'lens, or --item lens:accepted:rejected[:revised[:serious]] for each lens')
    return [(args.lens, args.accepted, args.rejected, args.revised, args.serious)]


def register(commands, common):
    command = commands.add_parser('lens', help='count review findings per lens (see `lens tally`)')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    tally = actions.add_parser('tally', help='store the counts of each review run, then sum a session')
    steps = tally.add_subparsers(dest='step', required=True, metavar='step')
    add = steps.add_parser('add', parents=[common],
                           help="store each lens's accepted and rejected counts over its rounds")
    add.add_argument('--session', help='the session id (one word; defaults to session env var)')
    add.add_argument('--lens',
                     help=f"the lens name: {', '.join(core_lenses())}, {PLAN_LENS}, {INTERVIEW_LENS}, {MODEL_PICK_LENS}, {MODEL_PICK_WIDE_LENS}, an environment reviewer's adapter name, or the lens of a lens adapter, never its adapter name (required without --item)")
    add.add_argument('--accepted', type=records.count_option,
                     help='findings accepted (fixed or kept as open) (required without --item)')
    add.add_argument('--rejected', type=records.count_option,
                     help='findings rejected (judged wrong) (required without --item)')
    add.add_argument('--revised', type=records.count_option,
                     help='accepted findings whose fix differed from the proposed one (at most --accepted)')
    add.add_argument('--serious', type=records.count_option,
                     help='accepted findings that were Blocker or High (at most --accepted)')
    add.add_argument('--item', dest='items', action='append', type=item_option,
                     metavar='LENS:ACCEPTED:REJECTED[:REVISED[:SERIOUS]]',
                     help='one lens and its counts, instead of --lens, --accepted, --rejected, --revised and '
                          '--serious (repeatable); one bad item writes none; a lens name with ":" uses the --lens form')
    add.add_argument('--severity', action='append', type=severity_option,
                     metavar='LENS:first|fix:BLOCKER,HIGH,MEDIUM,LOW,NIT',
                     help='the raised findings of one lens in one round by severity (repeatable, one per lens and '
                          'round; stored as `severity` with the other round as five zeros); the ten counts of a lens '
                          'sum to its accepted plus rejected; not for interview, model_pick or model_pick_wide')
    add.add_argument('--review', help='the review the lines belong to, as review_mark: <feature>#<ticket> or '
                                      '<feature>:<mode> (stored as `review`; without it the lines carry no mark)')
    add.set_defaults(handler=run_add)
    total = steps.add_parser('sum', parents=[common],
                             help="sum a session's runs into one batch file for `observe apply`; prints its path")
    total.add_argument('--session', help='the session id (one word; defaults to session env var)')
    total.set_defaults(handler=run_sum)


def review_mark(feature, ticket=None, mode=None, of=None):
    """The review a lens line belongs to (ADR-0082): `<feature>#<ticket>` with a ticket, else `<feature>:<mode>`, where a
    `delta` mode takes its `of` value (spec, tickets, cumulative or combined) as the mode; None when there is no ticket
    and no mode, or a delta mode without `of`. The one owner of the mark; `review close`, `build close` and
    `backfill` call it."""
    if ticket is not None:
        return f'{feature}#{ticket}'
    mode = of if mode == 'delta' else mode
    return None if mode is None else f'{feature}:{mode}'


def tally_runs(home, session, runs, review=None, severity=None):
    """(lines, said) of `runs`, each (lens, accepted, rejected, revised or None, serious or None): the tally line to
    store and the text to print for each, every run checked before any is returned (RecordError). A `review` mark
    (review_mark) is stored on each line; None stores no mark. `severity`, the parsed `--severity` values
    (severity_option), adds a `severity` key (severity_by_lens) to the line of each lens it names; None adds none. The
    one owner of what `add` stores; `backfill` calls it to rebuild a denied call."""
    if review is not None:
        privacy.check_text(LABEL, 'review', review, privacy.IDENTIFIER_MAX_CHARS * 2)
    by_lens = severity_by_lens(LABEL, runs, severity or ())
    lines, said = [], []
    for name, accepted, rejected, *optional in runs:
        check_names(session, name)
        check_lens(home, name)
        line = {'session': session, 'lens': name, 'accepted': accepted, 'rejected': rejected}
        text = f'tally: {name} accepted {accepted}, rejected {rejected}'
        for key, count in zip(OPTIONAL_COUNTS, optional):
            if count is not None:
                records_lines.check_part_of_accepted(LABEL, accepted, count, key)
                line[key] = count
                text += f', {key} {count}'
        if name in by_lens:
            line['severity'] = by_lens[name]
            first, fix = (by_lens[name][round_name] for round_name in SEVERITY_ROUNDS)
            text += f', severity first {first} fix {fix}'
        if review is not None:
            line['review'] = review
        lines.append(line)
        said.append(text)
    return lines, said


def append_tally(data, lines):
    """Append the tally `lines` to `lens-tally.jsonl` in the data folder, in order: the one writer of that file."""
    files.append_lines(data / LENS_TALLY_FILE, lines)


def run_add(args, environ):
    home = paths.resolve_home(args.home, environ)
    session = records.require_session(LABEL, args.session, environ)
    lines, said = tally_runs(home, session, runs_to_add(args), args.review, args.severity)   # every run is checked before the one write
    data = data_folder(args, environ)
    try:
        append_tally(data, lines)
    except OSError as error:
        denied.saved_later(error, denied.SAVED_LENS_TALLY, lines)
        return 0
    for text in said:
        print(text)
    return 0


def run_sum(args, environ):
    session = records.require_session(LABEL, args.session, environ)
    check_names(session)
    data = data_folder(args, environ)
    path = data / LENS_BATCH_FILE.format(session=session)
    try:
        denied.require_writable([path])   # before the empty check: a denied folder holds no tally line of the session
    except OSError as error:
        denied.saved_later(error, denied.SAVED_LENS_SUM, [session])
        return 0
    lenses = sum_runs(files.load_lines(data / LENS_TALLY_FILE), session)
    if not lenses:
        raise RecordError(f'no lens runs for session {session} in {data / LENS_TALLY_FILE}: '
                          'run lens tally add after each review run')
    try:
        files.write_text(path, files.dump({'lenses': lenses}) + '\n')
    except OSError as error:
        denied.saved_later(error, denied.SAVED_LENS_SUM, [session])
        return 0
    print(path)
    return 0
