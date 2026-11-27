"""Stub CircuitPython `usb_hid` module for host-side tests."""


class _Device:
    def __init__(self, name):
        self.name = name
        self.reports = []
        self.moves = []
        self.buttons = []

    def send_report(self, report):
        self.reports.append(bytes(report))

    def move(self, x=0, y=0, wheel=0):
        self.moves.append((x, y, wheel))

    def click(self, buttons):
        self.buttons.append(("click", buttons))

    def press(self, buttons):
        self.buttons.append(("press", buttons))

    def release(self, buttons):
        self.buttons.append(("release", buttons))

    def release_all(self):
        self.buttons.append(("release_all",))

    def clear(self):
        self.reports = []
        self.moves = []
        self.buttons = []


class Device:
    KEYBOARD = _Device("keyboard")
    MOUSE = _Device("mouse")
    CONSUMER_CONTROL = _Device("consumer")
