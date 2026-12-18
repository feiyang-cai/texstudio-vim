"""Fail-closed safety tests; real WinEvent behavior also requires the native probe."""
import ast
import ctypes
import importlib.util
import io
from pathlib import Path
import sys
import threading
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from windows_gui_guard import (FocusState, GuardError, GuardedInput,
                               WindowsFocusGuard, wait_for_desktop,
                               startup_caption_focus,
                               fence_event_matches, verify_probe_window, wait_probe_ready)
from windows_desktop_input import WindowsDesktopInput
class FocusTests(unittest.TestCase):
    def state(self):
        state = FocusState(42)
        state.armed = True
        return state

    def test_expected_owner(self):
        self.state().check(42)

    def test_unknown_owner_fatal(self):
        with self.assertRaises(GuardError):
            self.state().check(0)

    def test_leave_and_return_stays_fatal(self):
        state = self.state()
        state.event(99)
        state.event(42)
        with self.assertRaises(GuardError):
            state.check(42)

    def test_destroyed_window_owner_stays_fatal(self):
        state = self.state()
        state.event(0)
        with self.assertRaises(GuardError):
            state.check(42)

    def test_monitor_failure_stays_fatal(self):
        state = self.state()
        state.fail('observer exited')
        state.event(42)
        with self.assertRaisesRegex(GuardError, 'observer exited'):
            state.check(42)

    def test_initial_obstruction_does_not_send_keys(self):
        driver = Mock()
        guard = Mock(state=FocusState(42))
        guard.owner.return_value = 99
        with self.assertRaisesRegex(GuardError, 'obstructed'):
            startup_caption_focus(driver, 42, (0, 0, 800, 600), guard, lambda point: 99)
        driver.click.assert_not_called()

    def test_startup_click_requires_target_caption(self):
        driver = Mock()
        guard = Mock(state=FocusState(42))
        guard.owner.return_value = 99
        startup_caption_focus(driver, 42, (0, 0, 800, 600), guard, lambda point: 42)
        driver.click.assert_called_once_with(400, 12)
        guard.check.assert_called_once()

    def test_no_startup_recovery_after_arming(self):
        driver = Mock()
        guard = Mock(state=self.state())
        with self.assertRaises(GuardError):
            startup_caption_focus(driver, 42, (0, 0, 800, 600), guard, lambda point: 42)
        driver.click.assert_not_called()

    def test_all_wrappers_prevent_input_with_wrong_focus(self):
        for method, args in [('write', ('x',)), ('press', ('enter',)),
                             ('hotkey', ('ctrl', 'r')), ('click', (2, 3))]:
            with self.subTest(method=method):
                driver = Mock()
                guard = Mock()
                guard.check.side_effect = GuardError('wrong focus')
                with self.assertRaises(GuardError):
                    getattr(GuardedInput(driver, guard), method)(*args)
                getattr(driver, method).assert_not_called()

    def test_all_wrappers_postcheck_and_never_replay(self):
        for method, args in [('write', ('x',)), ('press', ('enter',)),
                             ('hotkey', ('ctrl', 'r')), ('click', (2, 3))]:
            with self.subTest(method=method):
                driver, guard = Mock(), Mock()
                guard.check.side_effect = [None, GuardError('lost focus')]
                with self.assertRaises(GuardError):
                    getattr(GuardedInput(driver, guard), method)(*args)
                self.assertEqual(getattr(driver, method).call_count, 1)

    def test_mid_text_theft_sends_no_next_character(self):
        driver, guard = Mock(), Mock()
        guard.check.side_effect = [None, None, GuardError('lost focus')]
        with self.assertRaises(GuardError):
            GuardedInput(driver, guard).write(':w')
        driver.write.assert_called_once_with(':', interval=0)

    def test_native_sendinput_has_pre_and_post_guards(self):
        driver = object.__new__(WindowsDesktopInput)
        driver.api = Mock()
        driver.api.SendInput.return_value = 1
        driver.input_guard = Mock(side_effect=[None, GuardError('lost focus')])
        with self.assertRaises(GuardError):
            driver.send(ctypes.c_int(0))
        self.assertEqual(driver.api.SendInput.call_count, 1)
        self.assertEqual(driver.input_guard.call_count, 2)

    def test_native_sendinput_blocked_before_os_call(self):
        driver = object.__new__(WindowsDesktopInput)
        driver.api = Mock()
        driver.input_guard = Mock(side_effect=GuardError('lost focus'))
        with self.assertRaises(GuardError):
            driver.send(ctypes.c_int(0))
        driver.api.SendInput.assert_not_called()

    def test_late_event_before_finish_prevents_pass(self):
        guard = object.__new__(WindowsFocusGuard)
        guard.state = self.state()
        guard.monitor_fault = None
        guard.flush = lambda: guard.state.event(99)
        guard.check = lambda: guard.state.check(42)
        guard.close = Mock()
        with self.assertRaises(GuardError):
            guard.finish()
        guard.close.assert_not_called()

    def test_stopped_monitor_fails_closed(self):
        guard = object.__new__(WindowsFocusGuard)
        guard.state = self.state()
        guard.monitor_fault = None
        guard.stopped = threading.Event()
        guard.stopped.set()
        guard.flush = Mock()
        guard.owner = lambda: 42
        with self.assertRaises(GuardError):
            guard.check()


class ProbeHandshakeTests(unittest.TestCase):
    def native(self, owner=123, alive=True):
        api = Mock()
        api.IsWindow.return_value = alive
        api.GetWindowThreadProcessId.side_effect = lambda window, pid: setattr(pid._obj, 'value', owner) or 4
        child = Mock(pid=123, returncode=None)
        child.poll.return_value = None
        return api, child

    def test_ready_window_must_belong_to_exact_owned_child(self):
        api, child = self.native()
        self.assertEqual(verify_probe_window(api, child, {'pid': 123, 'window': 456}), 456)

    def test_exited_child_is_rejected_before_any_window_action(self):
        api, child = self.native()
        child.poll.return_value = 1
        with self.assertRaises(GuardError):
            verify_probe_window(api, child, {'pid': 123, 'window': 456})
        api.IsWindow.assert_not_called()

    def test_handshake_other_pid_is_rejected(self):
        api, child = self.native()
        with self.assertRaises(GuardError):
            verify_probe_window(api, child, {'pid': 999, 'window': 456})

    def test_reused_hwnd_other_owner_is_rejected(self):
        api, child = self.native(owner=999)
        with self.assertRaises(GuardError):
            verify_probe_window(api, child, {'pid': 123, 'window': 456})

    def test_destroyed_hwnd_is_rejected(self):
        api, child = self.native(alive=False)
        with self.assertRaises(GuardError):
            verify_probe_window(api, child, {'pid': 123, 'window': 456})

    def test_missing_or_invalid_hwnd_is_rejected(self):
        for window in (None, 0, -1, '456'):
            api, child = self.native()
            with self.subTest(window=window), self.assertRaises(GuardError):
                verify_probe_window(api, child, {'pid': 123, 'window': window})

    def test_readiness_accepts_only_published_verified_window(self):
        api, child = self.native()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'ready.json'
            path.write_text('{"pid":123,"window":456}', encoding='utf-8')
            self.assertEqual(wait_probe_ready(api, child, path), {'pid': 123, 'window': 456})

    def test_child_exit_before_ready_is_fatal(self):
        api, child = self.native()
        child.returncode = 7
        child.poll.return_value = 7
        with self.assertRaisesRegex(GuardError, 'before GUI readiness: 7'):
            wait_probe_ready(api, child, Path('missing-probe-record'))

    def test_missing_readiness_times_out_without_window_actions(self):
        api, child = self.native()
        with self.assertRaisesRegex(GuardError, 'deadline'):
            wait_probe_ready(api, child, Path('missing-probe-record'), timeout=0)
        api.IsWindow.assert_not_called()

    def test_self_test_does_not_depend_on_foreground_permission_handoff(self):
        source = (SCRIPTS / 'windows_gui_guard.py').read_text()
        self.assertNotIn('api.AllowSetForegroundWindow(', source)
        self.assertNotIn('sys.stdin.readline()', source)
        self.assertLess(source.index('probe = wait_probe_ready('), source.index('driver.activate(probe_window)'))
        self.assertIn('probe_window = verify_probe_window(api, child, probe)', source)
        self.assertIn('api.PostMessageW(probe_window, 0x0010, 0, 0)', source)


class NativeDiagnosticsTests(unittest.TestCase):
    def test_activation_success_does_not_report_stale_error(self):
        self.activation_error_case(True, 0)

    def test_activation_failure_retains_real_error(self):
        self.activation_error_case(False, 5)

    def activation_error_case(self, success, error):
        driver = object.__new__(WindowsDesktopInput)
        driver.api = Mock()
        driver.api.GetWindowThreadProcessId.side_effect = [1, 2]
        driver.api.AttachThreadInput.return_value = success
        kernel = Mock()
        kernel.GetCurrentThreadId.return_value = 3
        with patch.object(ctypes, 'windll', SimpleNamespace(kernel32=kernel), create=True), \
                patch.object(ctypes, 'set_last_error', create=True), \
                patch.object(ctypes, 'get_last_error', return_value=5, create=True):
            driver.activate(11)
        self.assertEqual(len(driver.activation['attachments']), 2)
        self.assertTrue(all(item['error'] == error for item in driver.activation['attachments']))


class FenceTests(unittest.TestCase):
    def run_fence(self, notify, item=1):
        guard = object.__new__(WindowsFocusGuard)
        guard.state = FocusState(42)
        guard.state.armed = True
        guard.monitor_fault = None
        guard.sentinel = 100
        guard.fence_lock = threading.Lock()
        guard.ack_condition = threading.Condition()
        guard.fence_nonce = guard.ack_nonce = 1
        self.guard = guard
        api = Mock()

        def delayed(*args):
            # Prior callback arrives inside LB_ADDSTRING on the next fence.
            self.assertTrue(guard._acknowledge(100, 0x800C, -4, 1))
            args[-1]._obj.value = item
            return 1

        api.SendMessageTimeoutW.side_effect = delayed
        api.NotifyWinEvent.side_effect = lambda *args: notify(guard)
        with patch.object(ctypes, 'WinDLL', create=True, return_value=api):
            guard.flush()

    def test_duplicate_during_add_cannot_release_next_fence(self):
        with self.assertRaisesRegex(GuardError, 'did not acknowledge'):
            self.run_fence(lambda g: g._acknowledge(100, 0x800C, -4, 1))
        self.assertEqual(self.guard.ack_nonce, 1)
        self.assertTrue(self.guard.monitor_fault)

    def test_exact_ack_before_wait(self):
        def notify(g):
            self.assertFalse(g._acknowledge(100, 0x800C, -4, 3))
            self.assertTrue(g._acknowledge(100, 0x800C, -4, 2))
            self.assertFalse(g._acknowledge(100, 0x800C, -4, 1))
        self.run_fence(notify)
        self.assertEqual(self.guard.ack_nonce, 2)

    def test_reused_child_fails(self):
        with self.assertRaisesRegex(GuardError, 'reused'):
            self.run_fence(lambda g: self.fail('unexpected notification'), item=0)

    def test_focus_fault_survives_exact_ack(self):
        def notify(g):
            g.state.event(99)
            g._acknowledge(100, 0x800C, -4, 2)
        with self.assertRaisesRegex(GuardError, 'Desktop focus changed'):
            self.run_fence(notify)

    def test_current_unique_fence(self):
        self.assertTrue(fence_event_matches(100, 2, 100, 0x800C, -4, 2))

    def test_old_duplicate_fence_cannot_acknowledge_next(self):
        self.assertFalse(fence_event_matches(100, 2, 100, 0x800C, -4, 1))

    def test_ordinary_name_change_cannot_acknowledge(self):
        self.assertFalse(fence_event_matches(100, 2, 100, 0x800C, -4, 0))

    def test_other_window_or_object_cannot_acknowledge(self):
        self.assertFalse(fence_event_matches(100, 2, 101, 0x800C, -4, 2))
        self.assertFalse(fence_event_matches(100, 2, 100, 0x800C, 0, 2))
        self.assertFalse(fence_event_matches(100, 2, 100, 3, -4, 2))

    def test_health_failure_not_masked_by_expected_probe_focus_loss(self):
        guard = object.__new__(WindowsFocusGuard)
        guard.state = FocusState(42)
        guard.state.armed = True
        guard.state.event(99)
        guard.monitor_fault = None
        guard.fail_monitor('fence timeout')
        self.assertIn('Desktop focus changed', guard.state.fault)
        self.assertEqual(guard.monitor_fault, 'fence timeout')
        guard.fence_lock = threading.Lock()
        with self.assertRaisesRegex(GuardError, 'fence timeout'):
            guard.fence()


class IntegrationTests(unittest.TestCase):
    def test_smoke_never_closes_terminal_by_title(self):
        source = (SCRIPTS / 'smoke-native-package.py').read_text()
        self.assertNotIn('PostMessageW', source)
        self.assertNotIn('recover=', source)
        self.assertLess(source.index('focus_guard.arm()'), source.index("input_driver.press('esc')"))
        self.assertLess(source.index('focus_guard.finish()'), source.index("'status':'passed'"))

    def test_winevent_fence_is_not_posted_message_heartbeat(self):
        source = (SCRIPTS / 'windows_gui_guard.py').read_text()
        self.assertIn('api.NotifyWinEvent(0x800C, self.sentinel, -4, self.fence_nonce)', source)
        self.assertIn('api.SetWinEventHook(3, 0x800C', source)
        self.assertNotIn('PostThreadMessageW(self.thread_id, 0x8001', source)

    def test_wait_resets_on_prompt(self):
        now = [0]
        def advance(dt):
            now[0] += dt
        wait_for_desktop(lambda: 'WSL.EXE' if 10 <= now[0] <= 60 else '',
                         lambda: now[0], advance)
        self.assertEqual(now[0], 75)

    def test_persistent_prompt_or_missing_desktop_blocks(self):
        for title in ('wsl.exe', None):
            now = [0]
            with self.assertRaises(GuardError):
                wait_for_desktop(lambda: title, lambda: now[0],
                                 lambda dt: now.__setitem__(0, now[0] + dt))
            self.assertEqual(now[0], 150)


class ArmDiagnosticTests(unittest.TestCase):
    def observe(self, owner=544, opened=True, queried=True, pid=544, enabled=True):
        import json
        import os
        kernel, api = Mock(), Mock()
        kernel.OpenProcess.return_value = 91 if opened else 0
        def query(handle, flags, buf, size):
            buf.value = r'C:\Private\NotForLogs\Example.exe'
            return queried
        def lookup(hwnd, out):
            out._obj.value = owner
            return 7
        kernel.QueryFullProcessImageNameW.side_effect = query
        api.GetWindowThreadProcessId.side_effect = lookup
        guard = WindowsFocusGuard.__new__(WindowsFocusGuard)
        guard.state = FocusState(640)
        guard.state.armed = True
        guard.foreground_events = []
        with tempfile.TemporaryDirectory() as out, patch.dict(os.environ, {
                'TXS_ARM_DESKTOP_WAIT': '1' if enabled else '0'}), patch.object(
                ctypes, 'WinDLL', create=True, return_value=kernel), patch.object(
                ctypes, 'get_last_error', create=True, return_value=5):
            guard.output = Path(out)
            guard._record_foreground(api, 656056, pid, 469484)
            log = (guard.output / 'foreground-events.jsonl').read_text()
            self.assertNotIn('Private', log)
            self.assertEqual(guard.foreground_events, [(656056, pid)])
            with self.assertRaises(GuardError):
                guard.state.check(640)
            if enabled and pid:
                kernel.OpenProcess.assert_called_once_with(0x1000, False, pid)
            else:
                kernel.OpenProcess.assert_not_called()
            if opened and pid and enabled:
                kernel.CloseHandle.assert_called_once_with(91)
            else:
                kernel.CloseHandle.assert_not_called()
            return json.loads(log)

    def test_observed_image_basename(self):
        self.assertEqual(self.observe()['image'], 'Example.exe')

    def test_unknown_or_changed_owner(self):
        self.assertEqual(self.observe(pid=0)['image_status'], 'unknown-owner')
        self.assertEqual(self.observe(owner=123)['image_status'], 'owner-changed')

    def test_denied_query_keeps_failure(self):
        self.assertEqual(self.observe(opened=False)['image_status'], 'open-failed')
        self.assertEqual(self.observe(queried=False)['image_status'], 'query-failed')

    def test_no_lookup_without_arm_opt_in(self):
        self.assertNotIn('image', self.observe(enabled=False))
