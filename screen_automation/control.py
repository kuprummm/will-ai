"""Pause/stop gates shared by the GUI and its background pipeline."""
import threading
import time


class Stopped(Exception):
    pass


class Control:
    def __init__(self, emit=lambda *a, **kw: None):
        self.stopped = threading.Event()
        self.paused = threading.Event()
        self.emit = emit
        self._keys = {0x77: False, 0x78: False}
        self._lock = threading.RLock()

    def stop(self):
        self.stopped.set()
        self.paused.clear()

    def toggle_pause(self):
        if self.paused.is_set():
            self.paused.clear(); self.emit('status', text='Продолжение работы')
        else:
            self.paused.set(); self.emit('status', text='Пауза. F8 — продолжить, F9 — остановить')

    def poll_keys(self):
        from .win_input import down
        with self._lock:
            for vk in self._keys:
                pressed = down(vk)
                if pressed and not self._keys[vk]:
                    if vk == 0x78:
                        self.stop()
                    else:
                        self.toggle_pause()
                self._keys[vk] = pressed

    def check(self):
        self.poll_keys()
        if self.stopped.is_set():
            raise Stopped('Остановлено пользователем')
        while self.paused.is_set():
            self.poll_keys()
            if self.stopped.wait(.08):
                raise Stopped('Остановлено пользователем')

    def sleep(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.check()
            self.stopped.wait(min(.05, max(0, end - time.monotonic())))
