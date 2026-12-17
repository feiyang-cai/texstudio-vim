import runpy
import subprocess
import unittest
from unittest.mock import patch


class StableCheck(unittest.TestCase):
    def setUp(self):
        module = runpy.run_path('.github/scripts/stable-check.py')
        self.check = module['check']
        self.release = dict(tag_name='5.0.0', published_at='2030-01-01', prerelease=False)
        module['detect'].update(api=lambda *args: self.release, resolve_tag=lambda *args: 'a'*40)

    def test_skip_previous(self):
        self.release['tag_name'] = '4.9.8'
        self.assertIsNone(self.check())

    def test_reject_previews(self):
        self.release['prerelease'] = True
        with self.assertRaises(ValueError):
            self.check()

    @patch('subprocess.check_output', return_value='a'*40)
    @patch('subprocess.run')
    def test_unmerged(self, run, output):
        run.return_value.returncode = 1
        self.assertIsNone(self.check())
        run.assert_called_with(['git', 'merge-tree', '--write-tree', 'HEAD', 'a'*40], check=True)
        run.side_effect = [None, subprocess.CompletedProcess([], 1),
                           subprocess.CalledProcessError(1, 'git merge-tree')]
        with self.assertRaises(subprocess.CalledProcessError):
            self.check()

    @patch('subprocess.check_output', return_value='b'*40)
    @patch('subprocess.run')
    def test_moved_tag(self, run, output):
        with self.assertRaisesRegex(ValueError, 'moved'):
            self.check()
