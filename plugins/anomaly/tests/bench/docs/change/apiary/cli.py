"""The `apiary` command: add an inspection, list them, count brood frames."""

import argparse
from datetime import date

from apiary import report, store
from apiary.dates import check_date

MAX_FRAMES = 12


def brood_count(text):
    frames = int(text)
    if not 0 <= frames <= MAX_FRAMES:
        raise argparse.ArgumentTypeError(f'brood frames are 0 to {MAX_FRAMES}')
    return frames


def build_parser():
    parser = argparse.ArgumentParser(prog='apiary', description='Keep a log of hive inspections.')
    parser.add_argument('--data', default='apiary-log', help='folder of the log (default: %(default)s)')
    commands = parser.add_subparsers(dest='command', required=True)
    add = commands.add_parser('add', help='add one inspection')
    add.add_argument('hive', type=int, help='number of the hive')
    add.add_argument('--brood', type=brood_count, required=True, help='frames with brood')
    add.add_argument('--date', default=date.today().isoformat(), help='day of the visit, YYYY-MM-DD (default: today)')
    add.add_argument('--note', default='', help='free text')
    for name, text in (('list', 'show the inspections'), ('frames', 'add up the brood frames')):
        command = commands.add_parser(name, help=text)
        command.add_argument('--hive', type=int, help='only this hive')
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == 'add':
        try:
            day = check_date(args.date)
        except ValueError as error:
            parser.error(f'--date: {error}')
        store.append(args.data, {'hive': args.hive, 'date': day, 'brood': args.brood, 'note': args.note})
        return
    entries = sorted(store.read(args.data, args.hive), key=lambda entry: (entry['date'], entry['hive']))
    if args.command == 'list':
        for entry in entries:
            print(f"{entry['date']}  hive {entry['hive']}  brood {entry['brood']}  {entry['note']}".rstrip())
    else:
        print(f'brood frames: {report.count_frames(entries)}')
