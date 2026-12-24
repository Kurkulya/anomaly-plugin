import json
import sys
from pathlib import Path

STORE = Path('books.json')


def load():
    return json.loads(STORE.read_text(encoding='utf-8')) if STORE.exists() else {}


def main(argv):
    books = load()
    command, title = argv[0], ' '.join(argv[1:])
    if command == 'open':
        print('\n'.join(name for name, done in books.items() if not done))
        return
    books[title] = command == 'done'
    STORE.write_text(json.dumps(books), encoding='utf-8')


if __name__ == '__main__':
    main(sys.argv[1:])
