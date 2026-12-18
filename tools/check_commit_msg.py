"""Check commit messages (or a pull request title) against the Conventional Commits rules in docs/ENGINEERING.md.

    python tools/check_commit_msg.py "perf(levels): read the file back one block at a time"
    python tools/check_commit_msg.py --range origin/main..HEAD      # every commit on a branch
As a local hook:  printf '#!/bin/sh\\npython tools/check_commit_msg.py --file "$1"\\n' > .git/hooks/commit-msg && chmod +x .git/hooks/commit-msg
"""
import re, subprocess, sys
TYPES = 'feat fix perf refactor test docs bench research build ci chore revert'.split()
PAT = re.compile(r'^(%s)(\([a-z0-9-]+\))?(!)?: [a-z0-9`].{0,70}[^.]$' % '|'.join(TYPES))

def problems(subject):
    if subject.startswith(('Merge ', 'Revert "')): return []
    out = []
    if not PAT.match(subject): out.append('subject must look like "type(scope): what it does", lower case, at most 72 characters, no full stop; types: ' + ', '.join(TYPES))
    if re.search(r'\bround \d+', subject, re.I): out.append('do not mention work-session numbers ("round N")')
    return out

def main(argv):
    if argv[:1] == ['--range']: subjects = subprocess.run(['git', 'log', '--format=%s', argv[1]], capture_output=True, text=True, check=True).stdout.splitlines()
    elif argv[:1] == ['--file']: subjects = [open(argv[1]).read().splitlines()[0]]
    else: subjects = argv
    bad = 0
    for s in subjects:
        for p in problems(s): print(f'{s!r}: {p}'); bad += 1
    return 1 if bad else 0

if __name__ == '__main__': sys.exit(main(sys.argv[1:]))
