"""The media keys on Windows: play/pause, next, previous and stop as global
hot keys (RegisterHotKey), so they reach the player in the tray or behind
other windows. Linux has MPRIS for this (mpris.py).

The keys are held only while a song is playing or paused (follow, which
the backend calls as the status changes), and given back on STOP. A hot
key is the key's for every program at once: held for as long as the
player ran, stopped or in the tray, they were taken from every other
program, and Play/Pause started bitComposer over another player.

The keys come in as WM_HOTKEY thread messages, which Qt's event loop hands
to a native event filter. A key another program has already registered
(some players do) is left to it, and the log says which, once a session.
"""
import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter

WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000
KEYS = {                     # hot key id: (virtual key, backend slot)
    0xB17: (0xB3, "playPause"),
    0xB18: (0xB0, "next"),
    0xB19: (0xB1, "previous"),
    0xB1A: (0xB2, "stop"),
}
LOADED = ("Playing", "Paused")


class MediaKeys(QAbstractNativeEventFilter):
    def __init__(self, backend, log=print):
        super().__init__()
        self.b = backend
        self.log = log
        self.user32 = ctypes.windll.user32
        self.ids = []
        self.holding = False
        self.said = set()        # the keys said to be taken: said once a session, not at every song played

    def follow(self, status: str) -> None:
        """Hold the keys while a song is playing or paused, give them back otherwise. RegisterHotKey ties a key to the
        thread that asked, whose messages bring it: this is called on the window's thread."""
        if status in LOADED:
            self.hold()
        else:
            self.release()

    def hold(self) -> None:
        if self.holding:
            return
        self.holding = True
        for hid, (vk, slot) in KEYS.items():
            if self.user32.RegisterHotKey(None, hid, MOD_NOREPEAT, vk):
                self.ids.append(hid)
            elif slot not in self.said:
                self.said.add(slot)
                self.log(f"[KEYS] {slot}: taken by another program")

    def describe(self) -> str:
        """What SET says of the keys."""
        if self.holding and not self.ids:
            return "taken by another program"
        held = f"{len(self.ids)} of {len(KEYS)} keys, " if self.holding else ""
        return f"{held}held while a song is playing or paused"

    def nativeEventFilter(self, event_type, message):
        if bytes(event_type) in (b"windows_dispatcher_MSG", b"windows_generic_MSG"):
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam in self.ids:
                getattr(self.b, KEYS[msg.wParam][1])()
                return True, 0
        return False, 0

    def release(self) -> None:
        for hid in self.ids:
            self.user32.UnregisterHotKey(None, hid)
        self.ids = []
        self.holding = False
