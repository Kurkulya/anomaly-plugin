"""The CLI calls of a shell command: the words after the CLI name, and the (command, subcommand) and options of each
call. `backfill` and the session-name hook read the Bash calls of a transcript with them."""
import shlex

CLI_NAMES = ('anomaly', 'anomaly.py')   # `anomaly <cmd>` and `python "<root>/scripts/anomaly.py" <cmd>` (D-24)
OPERATOR_CHARS = set(';&|()<>\n')   # shlex's default punctuation_chars and the newline: a word made of these ends a simple command


def command_words(command):
    """The words of a shell command, one list per simple command (split at ; & | and the like, and at a newline
    outside quotes); [] when the text does not parse."""
    def tokens(posix):
        lexer = shlex.shlex(command, posix=posix, punctuation_chars=''.join(sorted(OPERATOR_CHARS)))
        lexer.whitespace = ' \t\r'
        lexer.whitespace_split = True
        lexer.commenters = ''   # shlex would eat the newline that ends a comment line
        return list(lexer)
    try:
        words = tokens(True)
    except ValueError:
        return []
    try:
        quoted = tokens(False)   # the second pass keeps the quotes of a word
    except ValueError:   # it reads no backslash escape
        quoted = []
    if len(quoted) != len(words):   # the passes do not line up: no word is taken as a comment
        quoted = [''] * len(words)
    segments, current, commented = [], [], False
    for word, source in zip(words, quoted):
        operator = set(word) <= OPERATOR_CHARS
        if commented and not (operator and '\n' in word):
            continue
        commented = False
        if operator:
            segments.append(current)
            current = []
        elif source.startswith('#'):   # an unquoted `#` word; a `#` inside a word is no comment
            commented = True
        else:
            current.append(word)
    return segments + [current]


class Options(dict):
    """The options of one call, by name (the last value of a repeated option); `repeated` holds every value of each."""

    def __init__(self):
        super().__init__()
        self.repeated = {}


def options_of(words):
    """The `--name value` and `--name=value` options among `words` (a flag has the value True), as Options."""
    found, index = Options(), 0
    while index < len(words):
        word = words[index]
        index += 1
        if not word.startswith('--'):
            continue
        name, equals, value = word[2:].partition('=')
        if not equals and index < len(words) and not words[index].startswith('--'):
            value, index = words[index], index + 1
        found[name] = value if (equals or value) else True
        found.repeated.setdefault(name, []).append(found[name])
    return found


def cli_words(command):
    """The words after the CLI name of each CLI call in the shell command `command`, in both forms (D-24)."""
    for words in command_words(command) if isinstance(command, str) else []:
        for index, word in enumerate(words):
            if word.rsplit('/', 1)[-1] in CLI_NAMES and index + 2 < len(words):
                yield words[index + 1:]


def cli_calls(command):
    """((command, subcommand), options) of each CLI call in the shell command `command`, in both forms (D-24)."""
    for rest in cli_words(command):
        yield (rest[0], rest[1]), options_of(rest[2:])
