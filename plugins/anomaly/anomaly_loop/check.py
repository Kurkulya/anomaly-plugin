"""check: the invariants the pipeline enforces from ticket files and git, as one command.

  pre-merge   whether a ticket may be merged (check_merge)
  pre-push    whether the head being pushed was reviewed and verified (check_merge)
  stories     whether stories.md, decisions.md and references.md of a work unit keep their shapes and
              the reference files they name exist (check_stories)
  slice       whether the tickets of a work unit can be run by build (check_slice)
  subagent-bash  the PreToolUse hook check (ADR-0022): reads the hook JSON on standard input and
              prints a deny when a subagent's Bash command writes a file through the shell; exit 0
              always, and no output for anything else (it fails open)

`stories` and `slice` print each error as one line, then each warning as `warning: ...`; they exit 1 on any error,
0 otherwise, and 2 with one `anomaly:` line for a folder that is not there or a unit file that is not UTF-8 text.
With no error the last line is `<action> check passed for <folder name>`, and `slice` prints its plan lines before it.
"""
import argparse
import json
import sys
from pathlib import Path

from . import check_merge, check_slice, check_stories, gitrepo, paths, ports, profile
from .constants import GLOSSARY_FILE_CORE
from .hosts.claude.hooks import subagent_bash


# ---------- the command line ----------

def register(commands, common):
    command = commands.add_parser('check', help='check the invariants the pipeline enforces')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    merge = actions.add_parser(
        'pre-merge', parents=[common], formatter_class=argparse.RawDescriptionHelpFormatter,
        help='exit 0 only when the ticket may be merged; name each failed invariant (exit 1)',
        description=('Exit 0 only when Reviewed: and one of Green: or Verified: name the head being merged and the\n'
                     'acceptance test is unchanged since its Red: commit, or a Red-changed: line says why.\n'
                     'Reviewed: may name an older commit when every first-parent commit after it is a two-parent\n'
                     'merge of the integration branch (--onto) that git repeats without a conflict to the same\n'
                     'tree, and that branch does not already hold the head; the test file is then compared at\n'
                     'the Reviewed: commit. Green: or Verified: must still name the head.\n'
                     'Each failed invariant is one line on stdout and the exit code is 1; an error is exit 2.\n'
                     'A Red-changed: line also excuses a missing Red: line (a docs-only ticket); the reason\n'
                     'is printed as a note: line. ticket red removes earlier Red-changed: lines when it\n'
                     'records the first Red: line or a different sha. A ticket with no behaviour AC needs no\n'
                     'Red: line. Every ticket needs a Proof: line (ticket proof) for each of look and measure\n'
                     'its ACs use, a Red: line or not; an old Proof: look wave <n> line counts. Nothing is written except the index\'s\n'
                     'file stats (git update-index --refresh runs first) and the objects git may add when it\n'
                     'repeats a merge; run it in the checkout that will merge.'))
    merge.add_argument('ticket', help='path of the ticket file')
    merge.add_argument('--head', default='HEAD',
                       help='the commit being merged: a commit id or a branch (default: HEAD of --repo)')
    merge.add_argument('--onto', metavar='BRANCH',
                       help='the integration branch whose clean merges keep an older review (default: HEAD of --repo)')
    merge.add_argument('--repo', help=gitrepo.REPO_HELP)
    merge.set_defaults(handler=check_merge.run_pre_merge)
    push = actions.add_parser(
        'pre-push', parents=[common], formatter_class=argparse.RawDescriptionHelpFormatter,
        help='exit 0 only when the unit or ad-hoc ticket was reviewed and verified on the head; '
             'name each stale line (exit 1)',
        description=('Exit 0 only when Reviewed: and Verified: both name the current head of --repo. A work-unit\n'
                     'folder keeps them in its mr.md (mr reviewed, mr verified), an ad-hoc ticket in the ticket\n'
                     'itself (ticket reviewed, ticket verified). Each failed line is one line on stdout and the\n'
                     'exit code is 1: a missing line, a value that is not a commit, or a head that moved. A\n'
                     'missing or unreadable mr.md, or a target that is neither a work-unit folder nor an\n'
                     'ad-hoc ticket, is one anomaly: line and exit 2. Nothing is written.'))
    push.add_argument('target', help='a work-unit folder (reads mr.md in it) or an ad-hoc ticket file')
    push.add_argument('--repo', help=gitrepo.REPO_HELP)
    push.set_defaults(handler=check_merge.run_pre_push)
    stories_parser = actions.add_parser(
        'stories', parents=[common], formatter_class=argparse.RawDescriptionHelpFormatter,
        help='exit 1 when stories.md or decisions.md of a work unit breaks its shape',
        description=('Check a work-unit folder against the shapes in docs/formats.md. Errors: a duplicate AC id,\n'
                     'an AC id that a specify: line of log.md named and stories.md no longer holds, a D-n line\n'
                     'with no Source:, an Out of scope line with no — owner: marker, an owner after — owner:\n'
                     'that names a D-n outside brackets, an owner (an Out of scope line, or a D-n line with\n'
                     '— owner:) that is not in the checkout (a unit folder other than the checked one, ticket NN\n'
                     'or ticket NN of `<unit>` (never "in"),\n'
                     'ADR-NNNN or a ticket or ADR file path; an ADR is looked up in the folder the adr_folder\n'
                     'port names (the override file in --home of the checked folder\'s repo, over the profile)\n'
                     'and in the adr/ of every unit folder)\n'
                     'and carries no TODO(<owner>, revisit YYYY-MM-DD) key with a real date, a work-unit folder\n'
                     'that is not <root>/.anomaly/<unit> (one error, no owner lookup), an AC that names a reference/<file> or\n'
                     'explore/<file> path in backticks that is not a file of the folder, and a references.md of a wrong\n'
                     'shape (an Origin: or Reference: line that lacks a field of its shape is refused too), order or file (a missing file or values: file, a Reference: line no AC or Out of scope owner names).\n'
                     'Warnings: stories.md over 6 KB, decisions.md over 8 KB, and in a D-n line a path:NN cite\n'
                     'whose file is not under <root> or whose line is past the end or is 0, or a `quote` right before\n'
                     'a cite that is not within 2 lines of it (a bare :NN follows the last path cite; a line\n'
                     'that names a commit hash is skipped). Each is one line on stdout;\n'
                     'exit 1 on any error, 0 otherwise; an error (a folder that is not there) is one\n'
                     'anomaly: line and exit 2.'))
    stories_parser.add_argument('folder', help='the work-unit folder (holds stories.md)')
    stories_parser.set_defaults(handler=run_stories)
    slice_parser = actions.add_parser(
        'slice', parents=[common], formatter_class=argparse.RawDescriptionHelpFormatter,
        help='exit 1 when the tickets of a work unit cannot be run by build',
        description=('Check the tickets/ of a work-unit folder against stories.md and docs/formats.md. Errors: an AC\n'
                     'in no ticket\'s Covers:, a ticket with no Status:, Blocked by:, Covers:, Tests: or key line\n'
                     '(the line the key_line port names: the override file in --home of the folder\'s repo,\n'
                     'over the profile),\n'
                     'a Status: that is no status word, a blocker with no ticket file or in a cycle, a blocker\n'
                     'with no reason in parentheses right after it, or with a blank one or one that holds a\n'
                     'parenthesis, a path:NN\n'
                     'line anchor (not in a fenced block or a copied - D-n: or - T-n: line and the indented Amended lines under it; a host:port after :// or @\n'
                     'is not one, a bare example.com:8080 is; a path right after @ such as @check.py:42, or in a\n'
                     'URL path right after the host (no port) such as https://host/x/check.py:42, is skipped\n'
                     'too), an AC that names a reference/<file> or explore/<file> path in backticks that is not a file of the folder.\n'
                     'Warnings: a ticket over 5 KB, copied lines not counted; a ticket whose Touches: names\n'
                     'README.md or the glossary file (the profile\'s glossary_file, CONTEXT.md when unset) and covers no docs AC; a ticket whose Size: line is missing, not ~<n> lines, or outside 100-400 with no reason.\n'
                     'Each is one line on stdout; exit 1 on any error, 0 otherwise; an error (a folder that is\n'
                     'not there) is one anomaly: line and exit 2. With no error it then prints the plan: at the\n'
                     'start: (no blocker), one after <blockers>: line per set of blockers, one <NN> waits for <NN>\n'
                     '(same helper: <names>) line per pair that shares a seams.md helper with no direct or indirect\n'
                     'blocker between them, and a critical path: line (the longest Blocked by: chain), before the\n'
                     'passed line.'))
    slice_parser.add_argument('folder', help='the work-unit folder (holds stories.md and tickets/)')
    slice_parser.set_defaults(handler=run_slice)
    actions.add_parser(
        'subagent-bash', parents=[common], formatter_class=argparse.RawDescriptionHelpFormatter,
        help='the PreToolUse hook: deny a subagent\'s Bash command that writes a file (reads the hook JSON on stdin)',
        description=('Read the PreToolUse hook JSON on standard input. For a subagent (the input has agent_id),\n'
                     'print a deny that names Write and Edit when tool_input.command holds a\n'
                     'heredoc, sed -i, tee, a >, >>, >| or &> redirect to a file, curl -o or wget -O; 2>&1,\n'
                     '>/dev/null, a stream copy such as >&2, a here-string, quoted text, inline code, pipes, and\n'
                     'curl -o or wget -O with the target - or /dev/null are allowed. Anything else prints nothing.\n'
                     'Always exit 0: input that is not JSON, no tool_input.command and any error are an allow. An\n'
                     'unclosed quote ends the scan but a write before it still counts (echo x > f \'oops is denied,\n'
                     'echo "a > b is allowed).'
                     )).set_defaults(handler=run_subagent_bash)


def print_check(word, errors, warnings, folder, view=()):
    """Print the errors, then the warnings, then the `view` lines and a `<word> check passed` line when there is
    no error; the exit code: 1 on any error, 0 otherwise."""
    for line in errors:
        print(line)
    for line in warnings:
        print(f'warning: {line}')
    if errors:
        return 1
    for line in view:
        print(line)
    print(f'{word} check passed for {Path(folder).name}')
    return 0


def run_stories(args, environ):
    adr_folder = ports.adr_folder(paths.resolve_home(args.home, environ), check_stories.unit_folder(args.folder))
    return print_check('stories', *check_stories.stories(args.folder, adr_folder), args.folder)


def run_slice(args, environ):
    home = paths.resolve_home(args.home, environ)
    key_line = ports.key_line(home, check_stories.unit_folder(args.folder))
    glossary = profile.load_profile(home).values.get('glossary_file')
    glossary_file = profile.one_line(glossary) if profile.is_set(glossary) else GLOSSARY_FILE_CORE
    errors, warnings = check_slice.slice(args.folder, key_line, glossary_file)
    return print_check('slice', errors, warnings, args.folder, [] if errors else check_slice.plan_view(args.folder))


def run_subagent_bash(args, environ):
    try:
        verdict = subagent_bash(json.loads(sys.stdin.read()))
    except Exception:   # fail open on any error: the check never blocks a session on its own failure (ADR-0022)
        return 0
    if verdict:
        print(json.dumps(verdict))
    return 0
