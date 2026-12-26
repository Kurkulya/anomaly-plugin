"""The database of the society."""
import contextlib
import sqlite3

DATABASE = 'allotment.db'


@contextlib.contextmanager
def connect():
    """A connection that commits when the block ends without an error, and is closed after it."""
    conn = sqlite3.connect(DATABASE)
    try:
        conn.row_factory = sqlite3.Row
        with conn:
            yield conn
    finally:
        conn.close()
