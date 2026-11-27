"""HID keyboard handler: 8-byte boot keyboard report, 6KRO.

Adds overflow detection, held-key tracking, runtime layout switching,
consumer-control (media) keys, and Unicode entry for non-ASCII characters.
"""

from time import sleep
from random import randint
from usb_hid import Device

from . import config
from .layouts import QWERTY, QWERTZ, AZERTY

LAYOUTS = {"QWERTY": QWERTY, "QWERTZ": QWERTZ, "AZERTY": AZERTY}

# Keycodes
UP = 0x52
DOWN = 0x51
LEFT = 0x50
RIGHT = 0x4F
PAGEUP = 0x4B
PAGEDOWN = 0x4E
HOME = 0x4A
END = 0x4D
INSERT = 0x49
DELETE = 0x4C
BACKSPACE = 0x2A
TAB = 0x2B
SPACE = 0x2C
ENTER = 0x28
ESCAPE = 0x29
PAUSE = 0x48
PRINTSCREEN = 0x46
MENU = 0x65
F1 = 0x3A
F2 = 0x3B
F3 = 0x3C
F4 = 0x3D
F5 = 0x3E
F6 = 0x3F
F7 = 0x40
F8 = 0x41
F9 = 0x42
F10 = 0x43
F11 = 0x44
F12 = 0x45
SHIFT = 0xE1
ALT = 0xE2
ALTGR = 0xE6
CONTROL = 0xE0
CTRL = CONTROL
GUI = 0xE3
COMMAND = GUI
WINDOWS = GUI
CAPSLOCK = 0x39
NUMLOCK = 0x53
SCROLLOCK = 0x47

KEYPAD_0 = 0x62
KEYPAD_1 = 0x59
KEYPAD_2 = 0x5A
KEYPAD_3 = 0x5B
KEYPAD_4 = 0x5C
KEYPAD_5 = 0x5D
KEYPAD_6 = 0x5E
KEYPAD_7 = 0x5F
KEYPAD_8 = 0x60
KEYPAD_9 = 0x61
KEYPAD_DOT = 0x63
KEYPAD_ENTER = 0x58

_NUMPAD = (KEYPAD_0, KEYPAD_1, KEYPAD_2, KEYPAD_3, KEYPAD_4,
           KEYPAD_5, KEYPAD_6, KEYPAD_7, KEYPAD_8, KEYPAD_9)

_HEX_DIGITS = "0123456789ABCDEF"


def _hex_upper(value):
    """Minimal uppercase hex conversion (CircuitPython-safe)."""
    if value == 0:
        return "0"
    out = ""
    while value > 0:
        out = _HEX_DIGITS[value & 0xF] + out
        value >>= 4
    return out

# Consumer Control page usages (16-bit, little endian in the report)
CONSUMER_KEYS = {
    "MUTE": 0xE2,
    "VOLUME_UP": 0xE9,
    "VOLUME_DOWN": 0xEA,
    "PLAY_PAUSE": 0xCD,
    "PLAY": 0xB0,
    "PAUSE": 0xB1,
    "STOP": 0xB7,
    "NEXT_TRACK": 0xB5,
    "PREV_TRACK": 0xB6,
    "EJECT": 0xB8,
    "BRIGHTNESS_UP": 0x6F,
    "BRIGHTNESS_DOWN": 0x70,
    "POWER": 0x30,
    "SLEEP": 0x32,
    "HOME": 0x223,
    "SEARCH": 0x221,
}


class Keyboard:
    def __init__(self) -> None:
        self._keyboard = Device.KEYBOARD
        self._report = bytearray(8)
        self._report_modifier = memoryview(self._report)[0:1]
        self._report_keys = memoryview(self._report)[2:]
        self._consumer = getattr(Device, "CONSUMER_CONTROL", None)
        self._pending = []
        self.dropped_keys = 0
        self._layout = config.LAYOUT
        self.ASCII = LAYOUTS.get(self._layout, QWERTY)
        self.release()

    # --- Layout ----------------------------------------------------------
    def set_layout(self, name):
        key = str(name).upper()
        if key not in LAYOUTS:
            return False
        self._layout = key
        self.ASCII = LAYOUTS[key]
        return True

    def keycode_for(self, name):
        """Resolve a payload key name to an HID code, or None."""
        upper = str(name).upper()
        value = globals().get(upper)
        if isinstance(value, int):
            return value
        if len(name) == 1:
            ordinal = ord(name.lower())
            if ordinal < 0x80:
                return self.ASCII[ordinal]
        return None

    # --- Reporting -------------------------------------------------------
    def press(self, *keycodes):
        """Add keycodes to the report. Overflow keys are queued, not lost."""
        placed = 0
        for keycode in keycodes:
            if 0xE0 <= keycode <= 0xE7:
                self._report_modifier[0] |= 1 << (keycode - 0xE0)
                placed += 1
                continue
            for i in range(6):
                current = self._report_keys[i]
                if current == 0:
                    self._report_keys[i] = keycode
                    placed += 1
                    break
                if current == keycode:
                    placed += 1
                    break
            else:
                self._pending.append(keycode)
                self.dropped_keys += 1
        self._keyboard.send_report(self._report)
        return placed

    def release(self):
        """Release every key and discard any queued overflow."""
        for i in range(8):
            self._report[i] = 0
        self._pending = []
        self._keyboard.send_report(self._report)

    def flush_pending(self):
        """Send queued overflow keys as a fresh report, if any."""
        if not self._pending:
            return 0
        batch = self._pending[:6]
        del self._pending[:6]
        self.release()
        return self.press(*batch)

    def keydown(self, *keycodes):
        return self.press(*keycodes)

    def keyup(self, *keycodes):
        for keycode in keycodes:
            if 0xE0 <= keycode <= 0xE7:
                self._report_modifier[0] &= ~(1 << (keycode - 0xE0))
            else:
                for i in range(6):
                    if self._report_keys[i] == keycode:
                        self._report_keys[i] = 0
                        break
        self._keyboard.send_report(self._report)

    def hotkey(self, *keycodes):
        self.press(*keycodes)
        self.release()

    def key(self, name):
        code = self.keycode_for(name)
        if code is None:
            return False
        codes = code if isinstance(code, (list, tuple)) else (code,)
        self.hotkey(*codes)
        return True

    # --- Typing ----------------------------------------------------------
    def string(self, text, typespeed_ms=0, jitter_ms=0, unicode_method=None):
        method = config.UNICODE_METHOD if unicode_method is None else unicode_method
        for char in text:
            ordinal = ord(char)
            if ordinal < 0x80:
                codes = self.ASCII[ordinal]
                self.press(*codes)
                self.release()
            elif config.UNICODE_IN_STRING:
                self.unicode_char(char, method)
            delay = typespeed_ms
            if jitter_ms:
                delay += randint(-jitter_ms, jitter_ms)
            if delay > 0:
                sleep(delay / 1000)

    def unicode_char(self, char, method=None):
        """Type a non-ASCII code point using the configured OS method."""
        code = ord(char)
        method = (config.UNICODE_METHOD if method is None else method).lower()

        if method == "alt":
            if code > 255:
                return False
            self.press(ALT)
            for digit in str(code):
                code_digit = _NUMPAD[int(digit)]
                self.press(code_digit)
                self.keyup(code_digit)
            self.release()
            return True

        if method in ("win_u", "linux"):
            if method == "win_u":
                self.hotkey(GUI, 0x18)  # GUI + U
            else:
                self.hotkey(CTRL, SHIFT, 0x18)  # Ctrl + Shift + U
            for digit in _hex_upper(code):
                if digit.isdigit():
                    self.key(digit)
                elif "A" <= digit <= "F":
                    self.press(SHIFT)
                    self.hotkey(ord(digit.lower()) - 0x60)
                    self.release()
            self.key("ENTER")
            return True

        return False

    # --- Consumer control ------------------------------------------------
    def consumer(self, name):
        """Tap a media/consumer key. Returns False if unsupported."""
        key = str(name).upper()
        if key not in CONSUMER_KEYS or self._consumer is None:
            return False
        code = CONSUMER_KEYS[key]
        report = bytearray([code & 0xFF, code >> 8])
        self._consumer.send_report(report)
        sleep(0.02)
        self._consumer.send_report(bytearray(2))
        return True
