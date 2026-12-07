"""The installed version and the table of what each version changed (ADR-0072).

VERSION equals the plugin.json version; a test in tests/test_pipeline_files.py keeps them equal and keeps each
VERSION_TABLE key a `## v<version>` section of CHANGELOG.md.
"""

VERSION = '0.2.0'

VERSION_TABLE = {
    '0.2.0': 'removed `worklog report`, `conduct status`, the `upstream` command and port, and the `/anomaly:pilot` skill',
}
