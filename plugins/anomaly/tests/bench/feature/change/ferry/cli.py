"""The ferry command line."""
import argparse
import sys

from . import clock, timetable

DEST_WIDTH = 12


def crossing_text(minutes):
    """The crossing time as it ends a departure line."""
    if minutes > 60:
        hours, rest = divmod(minutes, 60)
        return f'{hours} h {rest:02d} min'
    return f'{minutes} min'


def print_departures(stop, sailings):
    """Print the line that names the stop, then one line for each sailing."""
    print(f'Departures from {stop}')
    for _, time, destination, minutes in sailings:
        print(f'{time}  {destination:<{DEST_WIDTH}}  {crossing_text(minutes)}')


def build_parser():
    parser = argparse.ArgumentParser(prog='ferry')
    commands = parser.add_subparsers(dest='command', required=True)
    show = commands.add_parser('show', help='print the departures from a stop')
    show.add_argument('stop')
    show.add_argument('--from', dest='earliest', metavar='TIME', default='00:00',
                      help='leave out departures before this time, HH:MM')
    show.add_argument('--to', dest='destination', metavar='DEST',
                      help='keep only departures to this stop')

    commands.add_parser('stops', help='print the stop names')

    show.add_argument('--reverse', action='store_true',
                      help='print the latest departure first')
    return parser


def main(argv=None):
    """Run one ferry command and return its exit code."""
    args = build_parser().parse_args(argv)
    if args.command == 'stops':
        print('\n'.join(timetable.stop_names()))
        return 0
    try:
        timetable.check_stop(args.stop)
        if args.destination is not None:
            timetable.check_stop(args.destination)
        earliest = clock.parse_time(args.earliest)
    except ValueError as error:
        print(f'ferry: {error}', file=sys.stderr)
        return 2
    sailings = timetable.departures(args.stop, earliest, args.destination)
    if args.reverse:
        sailings.reverse()
    print_departures(args.stop, sailings)
    return 0
