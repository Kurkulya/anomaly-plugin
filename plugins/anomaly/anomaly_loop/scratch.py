"""scratch: the path where a skill writes a per-session input file before a command reads it.

  scratch NAME    print <temp>/anomaly/NAME, making the folder; NAME must be a bare file name

<temp> is env TMPDIR, then TEMP, then TMP, then the system temp folder. A skill writes its batch or text
file there with the Write tool and passes the printed path to the command (`observe apply --file`,
`assess --source-file` or `--body-file`). The data folder is not used for this: it lies under the
plugins folder, where a guard hook may refuse every Write tool call.
"""
import tempfile
from pathlib import Path

from . import paths
from .files import RecordError

LABEL = 'scratch'
FOLDER = 'anomaly'
TEMP_ENVS = ('TMPDIR', 'TEMP', 'TMP')


def register(commands, common):
    command = commands.add_parser('scratch', parents=[common],
                                  help='print the temp path where a skill writes a per-session input file')
    command.add_argument('name', help='a bare file name, such as observe-batch-<session>.json')
    command.set_defaults(handler=run_scratch)


def scratch_folder(environ):
    return paths.expand(paths.first_value(*(environ.get(name) for name in TEMP_ENVS), tempfile.gettempdir())) / FOLDER


def run_scratch(args, environ):
    name = args.name
    if not name or Path(name).name != name or name in ('.', '..') or '\\' in name or '/' in name:
        raise RecordError(f'{LABEL}: not a bare file name: {name}')
    folder = scratch_folder(environ)
    folder.mkdir(parents=True, exist_ok=True)
    print(folder.resolve() / name)
    return 0
