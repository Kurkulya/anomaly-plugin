"""The ferry command line."""
import argparse
import sys

from . import clock, timetable


def build_parser():
    parser = argparse.ArgumentParser(prog='ferry')
    commands = parser.add_subparsers(dest='command', required=True)
    show = commands.add_parser('show', help='print the departures from a stop')
    show.add_argument('stop')
    show.add_argument('--after', default='00:00', help='leave out departures before this time, HH:MM')
    return parser


def main(argv=None):
    """Run one ferry command and return its exit code."""
    args = build_parser().parse_args(argv)
    try:
        timetable.check_stop(args.stop)
        earliest = clock.parse_time(args.after)
    except ValueError as error:
        print(f'ferry: {error}', file=sys.stderr)
        return 2
    for _, time, destination, _ in timetable.departures(args.stop, earliest):
        print(f'{time}  {destination}')
    return 0
