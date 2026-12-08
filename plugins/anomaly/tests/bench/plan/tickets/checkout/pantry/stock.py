"""The stock of the pantry: a count for each item name."""

LOW_COUNT = 2


def add_item(stock, name, count):
    """Add `count` of `name`; a name that is already in the stock gets the count added."""
    stock[name] = stock.get(name, 0) + count
    return stock


def low_items(stock):
    """The names that have `LOW_COUNT` or fewer left."""
    return sorted(name for name, count in stock.items() if count <= LOW_COUNT)
