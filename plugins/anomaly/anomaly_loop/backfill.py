"""backfill: the command. It keeps the arguments and all the printing; the work is in hosts/claude/: backfill_rows.py
reads the Claude session transcripts and builds the rows, backfill.py rebuilds the records and keeps the status, and
backfill_repair.py repairs the rows stored under a random session id. The last two add their output to the list
`lines` as (stream, line) pairs, and none of the three prints (ADR-0061, ADR-0055)."""
import sys

from . import cli, denied, paths
from .hosts.claude import backfill as claude_backfill
from .hosts.claude import backfill_repair as claude_repair


def register(commands, common):
    command = commands.add_parser('backfill', parents=[common],
                                  help='rebuild work-unit rows and observe batches that a sandboxed call could '
                                       'not write, from the session transcripts')
    command.add_argument('--projects', help='transcript root (default: env ANOMALY_PROJECTS, '
                                            f'then $CLAUDE_CONFIG_DIR/projects, then {paths.DEFAULT_PROJECTS})')
    command.add_argument('--quiet', action='store_true',
                         help='print nothing on success; errors still go to stderr')
    command.add_argument('--status', action='store_true',
                         help='print the status of the last runs and mark its failed records as seen')
    command.add_argument('--repair-sessions', action='store_true',
                         help='move the work-unit rows stored under a random session id to the session whose '
                              'transcript holds the call with that --session; a dry run unless --write')
    command.add_argument('--write', action='store_true',
                         help='with --repair-sessions: write a backup copy of work-units.jsonl, then the repair')
    command.set_defaults(handler=run_backfill)


def flush(lines):
    """Print the collected (stream, line) pairs in order; a run that raised prints what it had gathered."""
    for stream, text in lines:
        print(text, file=sys.stderr if stream == 'err' else sys.stdout)


def run_status(args, environ):
    lines = []
    try:
        return claude_backfill.run_status(args, environ, lines)
    finally:
        flush(lines)


def run_backfill(args, environ):
    if args.write and not args.repair_sessions:
        raise cli.UsageError('backfill: --write needs --repair-sessions')
    if args.status:
        return denied.routed(run_status)(args, environ)
    lines = []
    try:
        if args.repair_sessions:
            return claude_repair.run_repair(args, environ, lines)
        return claude_backfill.run_backfill(args, environ, lines)
    finally:
        flush(lines)
