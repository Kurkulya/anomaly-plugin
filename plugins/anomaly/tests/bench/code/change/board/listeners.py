"""Listeners that are told when a task changes."""

import logging

log = logging.getLogger(__name__)


def notify(listeners, task):
    """Tell every listener about the task. One failing listener must not stop the others."""
    for listener in listeners:
        try:
            listener(task)
        except Exception:  # a listener is someone else's code: log it and go on
            log.exception('listener failed for task %s', task['id'])
