"""The columns of the board."""


def slug(position):
    """The anchor of a column, from its position: 3 becomes 'col-3'."""
    return f'col-{position}'
