"""Screen pixels, window geometry and SendInput only. No UIA, HTTP or database access."""
from __future__ import annotations
import ctypes as C
from ctypes import wintypes as W
import os
import time

if os.name != 'nt':
    raise RuntimeError('Экранное заполнение работает только в Windows.')

user = C.WinDLL('user32', use_last_error=True)
kernel = C.WinDLL('kernel32', use_last_error=True)
kernel.CreateMutexW.argtypes = [C.c_void_p, W.BOOL, W.LPCWSTR]
kernel.CreateMutexW.restype = W.HANDLE
kernel.ReleaseMutex.argtypes = [W.HANDLE]
kernel.CloseHandle.argtypes = [W.HANDLE]


class RunLock:
    def __init__(self):
        self.handle = None

    def acquire(self):
        handle = kernel.CreateMutexW(None, True, 'Local\\WillAIScreenAutomationRun')
        if not handle:
            raise C.WinError(C.get_last_error())
        if C.get_last_error() == 183:
            kernel.CloseHandle(handle)
            raise RuntimeError('Другая копия нашей программы уже обрабатывает документы. Дождитесь её остановки.')
        self.handle = handle

    def release(self):
        if self.handle:
            kernel.ReleaseMutex(self.handle); kernel.CloseHandle(self.handle); self.handle = None


class MOUSEINPUT(C.Structure):
    _fields_ = [('dx', W.LONG), ('dy', W.LONG), ('mouseData', W.DWORD), ('dwFlags', W.DWORD), ('time', W.DWORD), ('dwExtraInfo', W.WPARAM)]


class KEYBDINPUT(C.Structure):
    _fields_ = [('wVk', W.WORD), ('wScan', W.WORD), ('dwFlags', W.DWORD), ('time', W.DWORD), ('dwExtraInfo', W.WPARAM)]


class HARDWAREINPUT(C.Structure):
    _fields_ = [('uMsg', W.DWORD), ('wParamL', W.WORD), ('wParamH', W.WORD)]


class INPUTUNION(C.Union):
    _fields_ = [('mi', MOUSEINPUT), ('ki', KEYBDINPUT), ('hi', HARDWAREINPUT)]


class INPUT(C.Structure):
    _anonymous_ = ('data',)
    _fields_ = [('type', W.DWORD), ('data', INPUTUNION)]


user.SendInput.argtypes = [W.UINT, C.POINTER(INPUT), C.c_int]
user.SendInput.restype = W.UINT
user.GetForegroundWindow.restype = W.HWND
user.GetWindow.argtypes = [W.HWND, W.UINT]
user.GetWindow.restype = W.HWND
user.GetWindowTextLengthW.argtypes = [W.HWND]
user.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, C.c_int]
user.GetWindowThreadProcessId.argtypes = [W.HWND, C.POINTER(W.DWORD)]
user.GetClientRect.argtypes = [W.HWND, C.POINTER(W.RECT)]
user.ClientToScreen.argtypes = [W.HWND, C.POINTER(W.POINT)]
user.IsWindowVisible.argtypes = [W.HWND]
user.IsWindow.argtypes = [W.HWND]
user.ShowWindow.argtypes = [W.HWND, C.c_int]
user.SetForegroundWindow.argtypes = [W.HWND]
user.SetCursorPos.argtypes = [C.c_int, C.c_int]
user.GetAsyncKeyState.argtypes = [C.c_int]
user.GetAsyncKeyState.restype = W.SHORT
if hasattr(user, 'GetDpiForWindow'):
    user.GetDpiForWindow.argtypes = [W.HWND]
    user.GetDpiForWindow.restype = W.UINT


def dpi_aware():
    try:
        user.SetProcessDpiAwarenessContext.argtypes = [C.c_void_p]
        user.SetProcessDpiAwarenessContext(C.c_void_p(-4))
    except AttributeError:
        user.SetProcessDPIAware()


def title(hwnd):
    buffer = C.create_unicode_buffer(user.GetWindowTextLengthW(hwnd) + 1)
    user.GetWindowTextW(hwnd, buffer, len(buffer))
    return buffer.value


def windows(wanted, pid=None):
    found = []
    callback_type = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    @callback_type
    def visit(hwnd, _):
        process = W.DWORD()
        user.GetWindowThreadProcessId(hwnd, C.byref(process))
        if user.IsWindowVisible(hwnd) and title(hwnd) == wanted and (pid is None or process.value == pid):
            found.append({'hwnd': int(hwnd), 'pid': process.value, 'title': title(hwnd)})
        return True
    user.EnumWindows.argtypes = [callback_type, W.LPARAM]
    user.EnumWindows(visit, 0)
    return found


def geometry(hwnd):
    if not user.IsWindow(hwnd):
        raise RuntimeError('Окно архива закрыто.')
    rect, point = W.RECT(), W.POINT()
    if not user.GetClientRect(hwnd, C.byref(rect)) or not user.ClientToScreen(hwnd, C.byref(point)):
        raise C.WinError(C.get_last_error())
    return {'client_size': [rect.right, rect.bottom], 'origin': [point.x, point.y],
            'dpi': int(user.GetDpiForWindow(hwnd)) if hasattr(user, 'GetDpiForWindow') else 96}


def activate(hwnd):
    user.ShowWindow(hwnd, 9)
    user.SetForegroundWindow(hwnd)
    time.sleep(.18)
    if user.GetForegroundWindow() != hwnd:
        raise RuntimeError('Архив не получил фокус. Выведите его на передний план и продолжите.')


def require_focus(hwnd):
    if user.GetForegroundWindow() != hwnd:
        raise RuntimeError('Фокус ушёл из архива. Ввод остановлен.')


def capture(hwnd):
    from PIL import ImageGrab
    require_focus(hwnd)
    info = geometry(hwnd)
    x, y = info['origin']; width, height = info['client_size']
    return ImageGrab.grab(bbox=(x, y, x + width, y + height), all_screens=True)


def send(inputs):
    array = (INPUT * len(inputs))(*inputs)
    count = user.SendInput(len(array), array, C.sizeof(INPUT))
    if count != len(array):
        raise RuntimeError('Windows не приняла весь ввод. Проверьте фокус и одинаковые права запуска программ.')


def key(vk, up=False, scan=0, unicode=False):
    result = INPUT(type=1)
    result.ki = KEYBDINPUT(0 if unicode else vk, scan, (2 if up else 0) | (4 if unicode else 0), 0, 0)
    return result


def hotkey(hwnd, *keys):
    require_focus(hwnd)
    send([key(vk) for vk in keys] + [key(vk, True) for vk in reversed(keys)])


def type_text(hwnd, text):
    require_focus(hwnd)
    encoded = text.encode('utf-16-le')
    for offset in range(0, len(encoded), 64):
        events = []
        for index in range(offset, min(offset + 64, len(encoded)), 2):
            unit = int.from_bytes(encoded[index:index + 2], 'little')
            events.extend((key(0, scan=unit, unicode=True), key(0, True, scan=unit, unicode=True)))
        require_focus(hwnd)
        send(events)


def click(hwnd, point, double=False):
    require_focus(hwnd)
    x, y = geometry(hwnd)['origin']
    user.SetCursorPos(x + int(point[0]), y + int(point[1]))
    down, up = INPUT(type=0), INPUT(type=0)
    down.mi.dwFlags = 2; up.mi.dwFlags = 4
    send([down, up])
    if double:
        time.sleep(.08)
        send([down, up])


def down(vk):
    return bool(user.GetAsyncKeyState(vk) & 0x8000)
