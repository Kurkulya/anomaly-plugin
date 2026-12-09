"""Durations are whole minutes."""


def parse_minutes(text):
    """'1h30' becomes 90 and '45' becomes 45. Raises ValueError for anything else."""
    hours, found, rest = text.partition('h')
    if not found:
        hours, rest = '0', text
    if not hours.isdigit() or not (rest.isdigit() or (found and rest == '')):
        raise ValueError(f'not a duration: {text!r}')
    if found and rest and int(rest) >= 60:
        raise ValueError(f'not a duration: {text!r}')
    return int(hours) * 60 + int(rest or 0)


def format_minutes(minutes):
    """75 becomes '1h15' and 45 becomes '0h45'."""
    hours, rest = divmod(minutes, 60)
    return f'{hours}h{rest:02d}'
