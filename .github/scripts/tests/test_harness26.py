import io
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from windows_desktop_input import WindowsDesktopInput


class InputTests(unittest.TestCase):
    def exercise(self, method, args, stop, rejected=()):
        driver = object.__new__(WindowsDesktopInput)
        driver.api = Mock()
        driver.api.VkKeyScanW.return_value = 321
        self.events = []

        def send(n, ptr, size):
            item = ptr._obj
            key = item.value.keyboard
            self.events.append((key.vk, key.flags) if item.type else (0, item.value.mouse.flags))
            return int(len(self.events) not in rejected)

        def guard():
            if len(self.events) >= stop:
                raise RuntimeError('focus lost')

        driver.api.SendInput.side_effect = send
        driver.input_guard = guard
        getattr(driver, method)(*args)

    def test_every_boundary(self):
        for method, args, downs in [('press', ['esc'], [27]), ('write', ['A'], [16, 65]),
                                    ('hotkey', ['ctrl', 'esc'], [17, 27]), ('click', [1, 2], [0])]:
            def balanced(keys):
                return ([(k, 0 if k else 2) for k in keys] +
                        [(k, 2 if k else 4) for k in reversed(keys)])
            self.exercise(method, args, 99)
            self.assertEqual(self.events, balanced(downs))
            for stop in range(2 * len(downs) + 1):
                with self.assertRaisesRegex(RuntimeError, 'focus lost'):
                    self.exercise(method, args, stop)
                self.assertEqual(self.events, balanced(downs[:stop]))

    def test_rejected_down(self):
        with self.assertRaisesRegex(RuntimeError, 'rejected'):
            self.exercise('hotkey', ['ctrl', 'esc'], 99, [2])
        self.assertEqual(self.events, [(17, 0), (27, 0), (17, 2)])

    def test_failed_cleanup(self):
        with self.assertRaisesRegex(RuntimeError, 'focus lost') as error:
            self.exercise('hotkey', ['ctrl', 'esc'], 2, [3])
        self.assertIn('Input release failed', error.exception.__notes__[0])
        self.assertEqual(self.events[-1], (17, 2))


class SelectorTests(unittest.TestCase):
    def setUp(self):
        self.head = 'faadac5556d5bfde5fa5d4ce097ff1de0985e0d0'
        repo = dict(id=1181811966, full_name='feiyang-cai/texstudio-vim')
        self.run = dict(id=50076809773, workflow_id=246271952, path='.github/workflows/cd.yml',
                        event='push', status='completed', conclusion='success', run_attempt=2,
                        head_branch='validation/texstudio-4.9.10', head_sha=self.head,
                        repository=repo, head_repository=repo)
        self.compare = dict(status='ahead', merge_base_commit=dict(sha=self.head), files=[
            dict(filename='.github/scripts/windows_desktop_input.py', status='modified')])
        self.artifacts = [
            dict(name='texstudio-vim-win-qt6-zip', id=17128791009, digest='sha256:0afee8c657648af8324b2deb0c8faabc313ed753092d401f51bef9faaf52c418'),
            dict(name='texstudio-vim-win-arm-qt6-zip', id=17128258672, digest='sha256:56e380da524f14cd4d80abebbf38dda23b388095f1fc17110d2f95dfcfb02c0b'),
            dict(name='texstudio-osx', id=17128052559, digest='sha256:130819e220c9fb67dd81ec4e5d0e5f03f65a0f5c7b26623a7fc9c9937927013f'),
            dict(name='texstudio-vim-osx-m1', id=17127802567, digest='sha256:69c815d4b42016db35cf321129547508d20ea065c365fe383a35d4e55bf5a238'),
            dict(name='texstudio-linux', id=17127592448, digest='sha256:eeee01537443d8cff5a1565deb4115f18c3faed2b4bd872dbce52fdcb2adb2e0'),
        ]
        for item in self.artifacts:
            item.update(expired=False, workflow_run=dict(id=self.run['id'], repository_id=repo['id'],
                        head_repository_id=repo['id'], head_branch=self.run['head_branch'], head_sha=self.head))

    def select(self, auto=False):
        def respond(request, **kw):
            result = self.run
            if '/compare/' in request.full_url:
                result = self.compare
            elif '/artifacts?' in request.full_url:
                result = dict(artifacts=self.artifacts)
            elif '/workflows/' in request.full_url:
                result = dict(workflow_runs=[self.run])
            return io.BytesIO(json.dumps(result).encode())

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'result'
            with patch.dict(os.environ, GITHUB_REPOSITORY='feiyang-cai/texstudio-vim',
                            REQUESTED_BUILD_RUN_ID='' if auto else str(self.run['id']),
                            GITHUB_SHA='a'*40, GITHUB_OUTPUT=str(out), GH_TOKEN='mock',
                            GITHUB_REF_NAME=self.run['head_branch']), patch('urllib.request.urlopen', respond):
                runpy.run_path(str(ROOT / 'select-gui-build.py'))
            return dict(line.split('=', 1) for line in out.read_text().splitlines())

    def test_both_entry_points(self):
        for auto in (False, True):
            result = self.select(auto)
            self.assertEqual(result['sha'], self.head)
            self.assertEqual(result['package_sha'], 'd6e3a259b174171faf6d5976613bd66db82fb510')
            self.assertEqual(len(json.loads(result['ids'])), 5)

    def test_bad_evidence(self):
        for changes in [dict(run_attempt=3), dict(conclusion='failure'), dict(head_sha='b'*40),
                        dict(workflow_id=1), dict(id=5), dict(head_branch='master')]:
            with patch.dict(self.run, changes), self.assertRaises(SystemExit):
                self.select()
        for changes in [dict(id=0), dict(digest='fake'), dict(expired=True)]:
            with patch.dict(self.artifacts[0], changes), self.assertRaises(SystemExit):
                self.select(True)
        self.compare['files'][0]['filename'] = '.github/scripts/validate-4910.sh'
        with self.assertRaises(SystemExit):
            self.select()
        self.compare['files'] = []
        self.artifacts.pop()
        with self.assertRaises(SystemExit):
            self.select()

    def test_regular(self):
        self.run.update(id=50, head_branch='master')
        for item in self.artifacts:
            item['workflow_run'].update(id=50, head_branch='master')
        result = self.select()
        self.assertEqual(result['package_sha'], self.head)
