"""Write the CHANGELOG.md section of one release tag to a file, for the release job (ADR-0068).

Usage: python3 .github/scripts/release_notes.py <tag> <output file>
"""
import re
import sys


def section(changelog, tag):
    """The body of the `## <tag>` section, up to the next `## v` heading; None when the tag has no section."""
    match = re.search(r'^## ' + re.escape(tag) + r'(?![\w.]).*?\n(.*?)(?=^## v|\Z)', changelog, re.MULTILINE | re.DOTALL)
    return match.group(1).strip() + '\n' if match else None


def main(argv):
    tag, output = argv
    with open('CHANGELOG.md', encoding='utf-8') as handle:
        notes = section(handle.read(), tag)
    if notes is None:
        sys.exit(f'CHANGELOG.md has no section for {tag}')
    with open(output, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(notes)


if __name__ == '__main__':
    main(sys.argv[1:])
