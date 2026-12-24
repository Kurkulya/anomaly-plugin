import settings

RATES = {'EUR': 1.0, 'USD': 1.08, 'GBP': 0.85}
EXPENSES = [('rent', 640.0), ('food', 212.5), ('travel', 48.2)]


def total(expenses):
    rate = RATES[settings.CURRENCY]
    return sum(amount * rate for _, amount in expenses)


if __name__ == '__main__':
    print(f'Total: {total(EXPENSES):.{settings.DECIMALS}f} {settings.CURRENCY}')
