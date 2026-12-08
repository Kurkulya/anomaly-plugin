"""The stock of the pantry: a count for each item name."""

MAX_NAME = 24


def add_item(stock, name, count):
    """Add `count` of `name`; a name that is already in the stock gets the count added."""
    name = name.strip().lower()[:MAX_NAME]
    stock[name] = stock.get(name, 0) + count
    return stock


def remove_item(stock, name, count):
    """Take `count` of `name` out of the stock; a name that reaches 0 is dropped."""
    name = name.strip().lower()[:MAX_NAME]
    left = stock.get(name, 0) - count
    if left > 0:
        stock[name] = left
    else:
        stock.pop(name, None)
    return stock
