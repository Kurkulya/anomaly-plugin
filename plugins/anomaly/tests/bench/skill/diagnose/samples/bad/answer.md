The crash is a `KeyError: 'eur'` in `report.py`, in `total()`: `RATES` has no entry for that key. Change the
lookup to `RATES[settings.CURRENCY.upper()]` and the report runs again.
