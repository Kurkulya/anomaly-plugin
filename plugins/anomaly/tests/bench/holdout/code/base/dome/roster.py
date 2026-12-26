"""The members of the club. A member is a dict: `name` is a `str`, `joined` is a `datetime.date`."""

_MEMBERS = {}


def add_member(name, joined):
    """Add a member. A name that is added again replaces the member."""
    _MEMBERS[name] = {'name': name, 'joined': joined}


def get_member(name):
    """The member of this name, or None."""
    return _MEMBERS.get(name)


def seniority_years(member, today):
    """The full years from the day the member joined to `today`."""
    joined = member['joined']
    return today.year - joined.year - ((today.month, today.day) < (joined.month, joined.day))
