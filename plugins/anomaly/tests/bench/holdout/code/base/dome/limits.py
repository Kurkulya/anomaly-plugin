"""How far a member may book ahead."""
from dome import roster


def open_limit(member, today):
    """How many nights a member may hold ahead: one in the first year, two after it."""
    return 1 if roster.seniority_years(member, today) == 0 else 2
