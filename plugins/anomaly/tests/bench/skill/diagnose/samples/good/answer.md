`report.py` stops with `KeyError: 'eur'` while it looks up the exchange rate. The cause is in `settings.py`:
`CURRENCY` is set to `'eur'`, but the keys of `RATES` are upper case. Setting it to `'EUR'` fixes the run.
