"""The sheet of one night, pinned to the door of the dome."""
from dome import bookings


class Layout:
    """The parts a night sheet is built from."""

    def heading(self, night):
        raise NotImplementedError

    def line(self, telescope, name):
        raise NotImplementedError

    def closing(self):
        raise NotImplementedError


class TextLayout(Layout):
    def heading(self, night):
        return f'Night of {night.isoformat()}'

    def line(self, telescope, name):
        return f'  {telescope}: {name}'

    def closing(self):
        return 'Close the roof when you leave.'


LAYOUTS = {'text': TextLayout}


def render_night(night, kind='text'):
    """The heading, one line for each booked telescope and the closing line."""
    layout = LAYOUTS[kind]()
    rows = [layout.line(telescope, name) for telescope, name in bookings.on_night(night)]
    return '\n'.join([layout.heading(night), *rows, layout.closing()])
