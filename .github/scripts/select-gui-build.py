#!/usr/bin/env python3
"""Find existing packages for a GUI-only retest, without testing stale app code."""
import json
import os
from pathlib import Path
import re
from urllib.parse import quote
from urllib.request import Request, urlopen

repository = os.environ['GITHUB_REPOSITORY']
base = f'https://api.github.com/repos/{repository}'

def get(path):
    request = Request(base + path, headers={'Authorization': 'Bearer ' + os.environ['GH_TOKEN'],
                                           'Accept': 'application/vnd.github+json'})
    with urlopen(request, timeout=30) as response:
        return json.load(response)

requested = os.environ.get('REQUESTED_BUILD_RUN_ID', '')
if requested:
    if not requested.isdigit():
        raise SystemExit('Build run ID must be numeric')
    candidates = [get('/actions/runs/' + requested)]
else:
    branch = quote(os.environ['GITHUB_REF_NAME'], safe='')
    candidates = get(f'/actions/workflows/cd.yml/runs?event=push&branch={branch}&per_page=20')['workflow_runs']

required = {'texstudio-linux', 'texstudio-vim-win-qt6-zip', 'texstudio-vim-win-arm-qt6-zip',
            'texstudio-osx', 'texstudio-vim-osx-m1'}
# Reviewed CD push and immutable GitHub artifact records. No artifact-supplied identity.
validation = 'validation/texstudio-4.9.10'
workflow_head = 'faadac5556d5bfde5fa5d4ce097ff1de0985e0d0'
fixture = 'd6e3a259b174171faf6d5976613bd66db82fb510'
fixture_run = 50076809773
pins = {
    'texstudio-vim-win-qt6-zip': (17128791009, 'sha256:0afee8c657648af8324b2deb0c8faabc313ed753092d401f51bef9faaf52c418'),
    'texstudio-vim-win-arm-qt6-zip': (17128258672, 'sha256:56e380da524f14cd4d80abebbf38dda23b388095f1fc17110d2f95dfcfb02c0b'),
    'texstudio-osx': (17128052559, 'sha256:130819e220c9fb67dd81ec4e5d0e5f03f65a0f5c7b26623a7fc9c9937927013f'),
    'texstudio-vim-osx-m1': (17127802567, 'sha256:69c815d4b42016db35cf321129547508d20ea065c365fe383a35d4e55bf5a238'),
    'texstudio-linux': (17127592448, 'sha256:eeee01537443d8cff5a1565deb4115f18c3faed2b4bd872dbce52fdcb2adb2e0'),
}

for run in candidates:
    sha = run['head_sha']
    if not re.fullmatch('[0-9a-f]{40}', sha):
        continue
    if (run['path'] != '.github/workflows/cd.yml' or run['status'] != 'completed'
            or run['event'] not in ('push', 'workflow_dispatch', 'pull_request') or run['repository']['full_name'] != repository
            or run['head_repository']['id'] != run['repository']['id']
            or (requested and run['id'] != int(requested))):
        continue
    artifacts = get(f"/actions/runs/{run['id']}/artifacts?per_page=100")['artifacts']
    selected = [a for a in artifacts if a['name'] in required and a['expired'] is False]
    ids = {a['name']: a['id'] for a in selected}
    if set(ids) != required or len(selected) != len(required):
        continue
    if any(a['workflow_run']['id'] != run['id'] or a['workflow_run']['head_sha'] != sha
           or a['workflow_run']['head_branch'] != run['head_branch'] for a in selected):
        continue
    package_sha = sha
    if (run['head_branch'] == validation and run['event'] == 'push') or run['id'] == fixture_run:
        origin = dict(id=fixture_run, repository_id=1181811966, head_repository_id=1181811966,
                      head_branch=validation, head_sha=workflow_head)
        if (run['event'] != 'push' or repository != 'feiyang-cai/texstudio-vim' or run['repository']['id'] != 1181811966
                or run['id'] != fixture_run or run['head_branch'] != validation
                or sha != workflow_head or run['workflow_id'] != 246271952
                or run['run_attempt'] != 2 or run['conclusion'] != 'success'
                or any((a['id'], a['digest']) != pins[a['name']]
                       or any(a['workflow_run'][k] != v for k, v in origin.items()) for a in selected)):
            continue
        package_sha = fixture
    # Only reuse binaries when subsequent commits changed CI/docs exclusively.
    comparison = get(f"/compare/{sha}...{os.environ['GITHUB_SHA']}")
    files = comparison['files']
    if package_sha == fixture and (
            comparison['status'] not in ('identical', 'ahead')
            or comparison['merge_base_commit']['sha'] != sha
            or any(item['filename'] not in {
                '.github/scripts/windows_desktop_input.py', '.github/scripts/select-gui-build.py',
                '.github/workflows/packaged-gui.yml', '.github/scripts/tests/test_harness26.py'}
                   or item['status'] not in ('modified', 'added') for item in files)):
        continue
    if len(files) >= 300 or any(not (item['filename'].startswith('.github/') or item['filename'].endswith('.md'))
                               for item in files):
        continue
    with Path(os.environ['GITHUB_OUTPUT']).open('a') as output:
        output.write(f"run_id={run['id']}\nsha={sha}\npackage_sha={package_sha}\nids={json.dumps(ids)}\n")
    print(f"Retesting package build {run['id']} at {sha}, source {package_sha}; application sources are unchanged")
    break
else:
    if requested:
        raise SystemExit('Requested build has no complete compatible package set')
    if os.environ.get('GITHUB_REF_NAME') == validation:
        raise SystemExit('No verified compatible fixture package set')
    print('No compatible completed packages yet; fresh CD builds will perform GUI checks.')
    with Path(os.environ['GITHUB_OUTPUT']).open('a') as output:
        output.write('run_id=\nsha=\n')
