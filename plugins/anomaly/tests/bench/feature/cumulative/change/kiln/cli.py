"""The kiln command line."""
import argparse
import sys

from . import duration, plan


def build_parser():
    parser = argparse.ArgumentParser(prog='kiln')
    commands = parser.add_subparsers(dest='command', required=True)
    planning = commands.add_parser('plan', help='print the firings of a piece list')
    planning.add_argument('file', metavar='FILE')
    planning.add_argument('--save', metavar='PLAN', help='also write the plan to PLAN')
    timing = commands.add_parser('time', help='print the hours of each firing of a saved plan')
    timing.add_argument('plan', metavar='PLAN')
    return parser


def main(argv=None):
    """Run one kiln command and return its exit code."""
    args = build_parser().parse_args(argv)
    try:
        if args.command == 'time':
            lines = [f'Firing {number}: {hours:.1f} h' for number, hours in enumerate(duration.hours(args.plan), 1)]
        else:
            firings = plan.firings(args.file)
            if args.save is not None:
                plan.save(firings, args.save)
            lines = [f'{temperature} C, hold {hold} min: {", ".join(names)}' for temperature, hold, names in firings]
    except (OSError, ValueError) as error:
        print(f'kiln: {error}', file=sys.stderr)
        return 2
    for line in lines:
        print(line)
    return 0
