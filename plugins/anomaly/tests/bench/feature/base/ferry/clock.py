"""Times of day, written HH:MM."""
import re

TIME_TEXT = re.compile(r'([01][0-9]|2[0-3]):[0-5][0-9]')


def parse_time(text):
    """text unchanged when it is a time written HH:MM, else ValueError."""
    if not TIME_TEXT.fullmatch(text):
        raise ValueError(f'not a time: {text}')
    return text
