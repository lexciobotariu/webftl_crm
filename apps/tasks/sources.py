"""Where a change to a task came from: the app's own screens, or an AI agent through the MCP endpoint.

The MCP endpoint wraps each call in ``acting_via(CLAUDE, name)``; activity rows
and time entries made meanwhile take those values as their ``source`` and
``source_name`` defaults, so every service keeps working unchanged and the
drawer can say "via Claude" or "via Grok Bot".
"""
import contextvars
from contextlib import contextmanager

SCREENS = ''
# Any MCP client, not only Claude; the value predates other agents.
CLAUDE = 'claude'
CHOICES = [(SCREENS, 'App'), (CLAUDE, 'Agent')]
NAME_MAX_LENGTH = 80

_current = contextvars.ContextVar('task_change_source', default=SCREENS)
_current_name = contextvars.ContextVar('task_change_source_name', default='')


def current():
    return _current.get()


def current_name():
    return _current_name.get()


@contextmanager
def acting_via(source, name=''):
    token = _current.set(source)
    name_token = _current_name.set((name or '')[:NAME_MAX_LENGTH])
    try:
        yield
    finally:
        _current_name.reset(name_token)
        _current.reset(token)
