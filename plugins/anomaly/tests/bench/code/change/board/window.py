"""Pages of a task list. Page 1 is the first page."""


def page_of(items, number, size):
    """The items of page `number`, `size` to a page."""
    start = number * size
    return items[start:start + size]


def page_count(total, size):
    """How many pages `total` items fill."""
    return -(-total // size)
