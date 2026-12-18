"""`raised collect`: one row in `raised-findings.jsonl` (home) for each finding line of each report the reviewer
transcripts hold. It stores finding text, so it runs only with the profile key `finding_text: on`; the host's
transcript importer reads the reports and the collector never guesses the fields of a line that breaks the shape."""
from . import files, hosts, metrics, paths, privacy, profile
from .bench import FINDING, LOOKS_LIKE_FINDING
from .constants import RAISED_FINDINGS_FILE

OFF_LINE = 'raised: off (set finding_text: on in the profile)'
TEXT_FIELDS = ('path', 'problem', 'fix')


def register(commands, common):
    raised = commands.add_parser('raised', help='collect the findings that reviewers raised into home')
    actions = raised.add_subparsers(dest='action', required=True, metavar='action')
    collect = actions.add_parser('collect', parents=[common],
                                 help='add one row per finding line of the reviewer reports to raised-findings.jsonl; '
                                      'prints counts only')
    collect.add_argument('--projects', help='transcript root (default: env ANOMALY_PROJECTS, '
                                            f'then {paths.DEFAULT_PROJECTS})')
    collect.set_defaults(handler=run_collect)


def row_id(session_id, agent_id, round_number, place):
    return f'{session_id}:{agent_id}:{round_number}:{place}'


def refused(match):
    """True when the privacy check refuses the path, the problem or the fix of a finding line."""
    for field in TEXT_FIELDS:
        try:
            privacy.check_text('raised collect', field, match[field])
        except files.RecordError:
            return True
    return False


def collect_rows(transcripts, known):
    """`(rows, unparsed, refused)` for the reports of these transcripts: a row for each full-shape line whose id is
    not in `known` yet. A line that looks like a finding and breaks the shape is counted, never stored."""
    rows, unparsed, refusals = [], 0, 0
    for transcript in transcripts:
        lens = transcript['agent_type'].rpartition(':')[2]
        for round_number, report in enumerate(transcript['reports'], start=1):
            for place, line in enumerate(report.splitlines()):
                match = FINDING.match(line)
                if not match:
                    unparsed += bool(LOOKS_LIKE_FINDING.match(line))
                    continue
                if refused(match):
                    refusals += 1
                    continue
                found = row_id(transcript['session_id'], transcript['agent_id'], round_number, place)
                if found in known:
                    continue
                known.add(found)
                rows.append({'id': found, 'session': transcript['session_id'],
                             'date': metrics.day(transcript['started']), 'lens': lens,
                             'severity': match['severity'], 'round': round_number, 'path': match['path'],
                             'line': int(match['line']), 'problem': match['problem'], 'fix': match['fix'],
                             'state': match['state'], 'unit': '', 'ticket': '', 'outcome': 'unknown'})
    return rows, unparsed, refusals


def run_collect(args, environ):
    home = paths.resolve_home(args.home, environ)
    loaded = profile.load_profile(home)
    if profile.finding_text(loaded) != 'on':
        print(OFF_LINE)
        return 0
    host_obj = hosts.get_host(paths.resolve_host(getattr(args, 'host', None), environ, profile.default_host(loaded)))
    if host_obj.transcript is None:
        print(f'raised collect: skipped, host {host_obj.name} has no transcript importer')
        return 0
    transcripts, _ = host_obj.transcript.reviewer_reports(paths.resolve_projects(args.projects, environ))
    out_path = home / RAISED_FINDINGS_FILE
    rows, unparsed, refusals = collect_rows(transcripts, {row.get('id') for row in files.load_lines(out_path)})
    if rows:
        files.append_lines(out_path, rows)
    print(f'transcripts read: {len(transcripts)}')
    print(f'rows added: {len(rows)}')
    print(f'lines unparsed: {unparsed}')
    print(f'lines refused: {refusals}')
    print('pending labels moved: 0')
    return 0
