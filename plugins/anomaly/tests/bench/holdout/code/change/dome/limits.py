"""How far a member may book ahead."""
from dome import roster


def open_limit(member, today):
    """How many nights a member may hold ahead: one in the first year, two after it, and four after three
    full years."""
    years = roster.seniority_years(member, today)
    if years >= 3:
        return 4
    return 1 if years == 0 else 2
