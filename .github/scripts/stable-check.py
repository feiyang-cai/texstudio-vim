"""Read-only stable preflight. Never create a branch, tag, issue or PR."""
import json
import os
from pathlib import Path
import re
import runpy
import subprocess

detect = runpy.run_path('.github/scripts/detect-upstream-releases.py')
repo = detect['UPSTREAM']


def version(value):
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', value):
        raise ValueError('Expected a numeric stable release')
    return tuple(map(int, value.split('.')))


def check():
    release = detect['api']('GET', f'/repos/{repo}/releases/latest')
    state = json.loads(Path('.github/upstream-release-state.json').read_text())
    tag = release['tag_name']
    if detect['classify_release'](release) != 'stable' or not release['published_at']:
        raise ValueError('Not a published stable release')
    if version(tag) <= version(state['stable']['upstream_tag']):
        print('No new stable release')
        return
    sha = detect['resolve_tag'](repo, tag)
    print(f'Checking {tag} at {sha}', flush=True)
    subprocess.run(['git', 'fetch', '--no-tags', f'https://github.com/{repo}.git',
                    f'refs/tags/{tag}'], check=True)
    if subprocess.check_output(['git', 'rev-parse', 'FETCH_HEAD^{}'], text=True).strip() != sha:
        raise ValueError('Upstream tag moved')
    result = subprocess.run(['git', 'merge-base', '--is-ancestor', sha, 'HEAD'])
    if result.returncode == 1:
        subprocess.run(['git', 'merge-tree', '--write-tree', 'HEAD', sha], check=True)
        print('Clean merge possible. Awaiting reviewed integration before validation.')
        return
    result.check_returncode()
    revision = Path('VIM_REVISION').read_text().strip()
    if not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', revision):
        raise ValueError('Invalid Vim revision')
    if f'#define TXSVERSION "{tag}"' not in Path('src/utilsVersion.h').read_text().splitlines():
        raise ValueError('Integrated source version mismatch')
    return f'texstudio-vim-{tag}-r{revision}'


if __name__ == '__main__':
    candidate = check()
    if candidate:
        print(candidate)
        if 'GITHUB_OUTPUT' in os.environ:
            with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
                print(f'tag={candidate}', file=output)
