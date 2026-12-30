"""raised_cli: the parser of `anomaly raised`; the handlers are in `raised_rows`, `raised_label` and `raised_report`."""
from . import constants, paths, raised, raised_label, raised_report, raised_rows


def register(commands, common):
    parser = commands.add_parser('raised', help='collect raised findings, store their labels in home and batch them for a labeller and sample and apply hand labels and print counts of the rows, labels and tickets and remove the stored finding text')
    actions = parser.add_subparsers(dest='action', required=True, metavar='action')
    collect = actions.add_parser('collect', parents=[common],
                                 help='add one row per finding line of the reviewer reports to raised-findings.jsonl '
                                      'and, with finding_text: on, its text to raised-text.jsonl; prints counts only')
    collect.add_argument('--projects', help='transcript root (default: env ANOMALY_PROJECTS, '
                                            f'then $CLAUDE_CONFIG_DIR/projects, then {paths.DEFAULT_PROJECTS})')
    collect.add_argument('--quiet', action='store_true', help='print nothing')
    collect.set_defaults(handler=raised_rows.run_collect)
    label = actions.add_parser('label', parents=[common],
                               help='store the label lines of a file as model rows in finding-labels.jsonl (the '
                                    'pending file of the project when home is read-only); prints counts only')
    label.add_argument('--file', required=True, help='the label lines, one per finding (`-` for standard input)')
    label.add_argument('--model', required=True, help='the name of the model that gave the labels')
    label.add_argument('--relabel-other', action='store_true',
                       help='let a cause label replace a stored model cause of `other`')
    label.set_defaults(handler=raised_label.run_label)
    batch = actions.add_parser('batch', parents=[common],
                               help='write the stored findings that have no model label of a kind as a file of rows '
                                    '(cause) or a folder of ticket packets (origin) for a labeller; cause leaves out a '
                                    'finding with a reviewer cause and no hand label of it; prints the count')
    batch.add_argument('kind', choices=sorted(raised.LABEL_VALUES), help='the kind of label the batch is for')
    batch.add_argument('--out', required=True, help='the file (cause) or the new or empty folder (origin) to write')
    batch.add_argument('--limit', help='rows or packets at most (a whole number of 1 or more; default: '
                                       f'{constants.RAISED_CAUSE_BATCH_LIMIT} for cause, '
                                       f'{constants.RAISED_ORIGIN_BATCH_LIMIT} for origin)')
    batch.set_defaults(handler=raised_label.run_batch)
    sample = actions.add_parser('hand-sample', parents=[common],
                                help=f'write {raised_label.HAND_FILE} with at most {raised_label.HAND_SAMPLE_LIMIT} stored '
                                     'findings that have a ticket file and no hand label, those with a reviewer cause '
                                     'first, for the owner to fill in; prints the count')
    sample.set_defaults(handler=raised_label.run_hand_sample)
    apply = actions.add_parser('hand-apply', parents=[common],
                               help=f'store the filled {raised_label.HAND_FILE} as hand rows in finding-labels.jsonl (the '
                                    'pending file of the project when home is read-only); prints counts only')
    apply.set_defaults(handler=raised_label.run_hand_apply)
    report = actions.add_parser('report', parents=[common],
                                help='print counts of the stored findings, their labels, their tickets and the '
                                     'subagent seconds; a hand label beats the reviewer\'s cause, which beats a label '
                                     'agent label; while finding_text is not on, also how many findings still have '
                                     'stored text')
    report.set_defaults(handler=raised_report.run_report)
    forget = actions.add_parser('forget-text', parents=[common],
                                help='count the stored finding texts (path, line, problem and fix), and with --write '
                                     'remove them; refused while finding_text is on')
    forget.add_argument('--write', action='store_true',
                        help='remove the texts; the rows without text and the labels stay')
    forget.set_defaults(handler=raised_report.run_forget_text)
