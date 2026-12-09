RATE = 0.10


def fee(amount):
    return round(amount * RATE, 2)
