"""Windows desktop input using SendInput, including native ARM64 runners."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import time

class KeyboardInput(ctypes.Structure):
    _fields_ = [('vk', wintypes.WORD), ('scan', wintypes.WORD),
                ('flags', wintypes.DWORD), ('time', wintypes.DWORD),
                ('extra', ctypes.c_size_t)]

class MouseInput(ctypes.Structure):
    _fields_ = [('dx', wintypes.LONG), ('dy', wintypes.LONG),
                ('data', wintypes.DWORD), ('flags', wintypes.DWORD),
                ('time', wintypes.DWORD), ('extra', ctypes.c_size_t)]

class HardwareInput(ctypes.Structure):
    _fields_ = [('message', wintypes.DWORD), ('low', wintypes.WORD), ('high', wintypes.WORD)]

class InputUnion(ctypes.Union):
    _fields_ = [('keyboard', KeyboardInput), ('mouse', MouseInput), ('hardware', HardwareInput)]

class Input(ctypes.Structure):
    _fields_ = [('type', wintypes.DWORD), ('value', InputUnion)]

class WindowsDesktopInput:
    keys = {'esc': 0x1b, 'enter': 0x0d, 'ctrl': 0x11, 'shift': 0x10, 'alt': 0x12, 'tab': 0x09}

    def __init__(self):
        self.api = ctypes.WinDLL('user32', use_last_error=True)
        self.input_guard = None
        self.api.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(Input), ctypes.c_int]
        self.api.SendInput.restype = wintypes.UINT
        self.api.VkKeyScanW.argtypes = [wintypes.WCHAR]
        self.api.VkKeyScanW.restype = ctypes.c_short
        expected_size = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        if ctypes.sizeof(Input) != expected_size:
            raise RuntimeError('Unexpected Win32 input structure layout')

    def _inject(self, item):
        if self.api.SendInput(1, ctypes.byref(item), ctypes.sizeof(Input)) != 1:
            raise RuntimeError('Windows rejected SendInput; check the interactive desktop and integrity level')

    def send(self, item, accepted=None):
        if self.input_guard:
            self.input_guard()
        self._inject(item)
        if accepted is not None:
            accepted()
        if self.input_guard:
            self.input_guard()

    @contextmanager
    def _gesture(self):
        pending = []

        def hold(down, up):
            self.send(down, lambda: pending.append(up))

        try:
            yield hold
            while pending:
                self.send(pending[-1], pending.pop)
        except BaseException as failure:
            # A latched fault forbids further actions. Only undo accepted downs.
            while pending:
                try:
                    self._inject(pending.pop())
                except Exception as cleanup:
                    failure.add_note(f'Input release failed: {cleanup}')
            raise

    @staticmethod
    def _hold_key(hold, vk):
        def event(flags):
            return Input(type=1, value=InputUnion(keyboard=KeyboardInput(vk=vk, flags=flags)))
        hold(event(0), event(2))

    def scan(self, char):
        result = self.api.VkKeyScanW(char)
        if result == -1:
            raise RuntimeError(f'Keyboard layout cannot type {char!r}')
        return result & 0xff, (result >> 8) & 0xff

    def press(self, name):
        vk = self.keys[name] if name in self.keys else self.scan(name)[0]
        with self._gesture() as hold:
            self._hold_key(hold, vk)

    def write(self, text, interval=0):
        for char in text:
            vk, mask = self.scan(char)
            modifiers = [code for bit, code in [(1, 0x10), (2, 0x11), (4, 0x12)] if mask & bit]
            with self._gesture() as hold:
                for code in modifiers:
                    self._hold_key(hold, code)
                self._hold_key(hold, vk)
            time.sleep(interval)

    def hotkey(self, *names):
        codes = [self.keys[name] if name in self.keys else self.scan(name)[0] for name in names]
        with self._gesture() as hold:
            for code in codes:
                self._hold_key(hold, code)

    def click(self, x, y):
        if not self.api.SetCursorPos(int(x), int(y)):
            raise RuntimeError('Windows rejected the desktop mouse position')
        with self._gesture() as hold:
            hold(Input(type=0, value=InputUnion(mouse=MouseInput(flags=2))),
                 Input(type=0, value=InputUnion(mouse=MouseInput(flags=4))))

    def activate(self, hwnd):
        api = self.api
        api.GetForegroundWindow.restype = ctypes.c_void_p
        api.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        api.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        api.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
        api.GetWindowThreadProcessId.restype = wintypes.DWORD
        api.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        api.SetFocus.argtypes = [ctypes.c_void_p]
        api.SetFocus.restype = ctypes.c_void_p
        api.BringWindowToTop.argtypes = [ctypes.c_void_p]
        message = wintypes.MSG()
        api.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)
        current = ctypes.windll.kernel32.GetCurrentThreadId()
        target = api.GetWindowThreadProcessId(hwnd, None)
        foreground = api.GetWindowThreadProcessId(api.GetForegroundWindow(), None)
        attached = []
        self.activation = {'target_thread': target, 'foreground_thread': foreground, 'current_thread': current, 'attachments': []}
        try:
            for thread in {target, foreground} - {current, 0}:
                ctypes.set_last_error(0)
                success = bool(api.AttachThreadInput(current, thread, True))
                self.activation['attachments'].append({'thread': thread, 'success': success, 'error': 0 if success else ctypes.get_last_error()})
                if success:
                    attached.append(thread)
            api.ShowWindow(hwnd, 9)
            api.BringWindowToTop(hwnd)
            self.activation['foreground_set'] = bool(api.SetForegroundWindow(hwnd))
            api.SetFocus(hwnd)
        finally:
            for thread in reversed(attached):
                api.AttachThreadInput(current, thread, False)
