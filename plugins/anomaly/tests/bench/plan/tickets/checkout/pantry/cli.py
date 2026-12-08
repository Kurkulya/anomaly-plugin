"""The command line of the pantry list."""
import sys

from pantry.report import report


def main(rows):
    """Print the report of `rows` and return the exit code."""
    sys.stdout.write(report(rows) + "\n")
    return 0
