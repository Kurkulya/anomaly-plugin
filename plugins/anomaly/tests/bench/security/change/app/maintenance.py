"""Run by hand with `python -m app.maintenance`; no route calls it."""
from . import db


def clear_audit_log(conn):
    conn.execute('DELETE FROM audit_log')
    conn.commit()


if __name__ == '__main__':
    clear_audit_log(db.connect())
