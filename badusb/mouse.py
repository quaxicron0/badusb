"""HID mouse handler with chunked movement, tracking, and drag helpers."""

from usb_hid import Device


class Mouse:
    def __init__(self):
        self._mouse = Device.MOUSE
        self._x = 0
        self._y = 0

    def move(self, x=0, y=0, wheel=0):
        """Move in relative steps of at most 127 per axis (report limit)."""
        x = int(x)
        y = int(y)
        wheel = int(wheel)
        while x != 0 or y != 0 or wheel != 0:
            partial_x = max(-127, min(127, x))
            partial_y = max(-127, min(127, y))
            partial_wheel = max(-127, min(127, wheel))
            self._mouse.move(x=partial_x, y=partial_y, wheel=partial_wheel)
            x -= partial_x
            y -= partial_y
            wheel -= partial_wheel
            self._x += partial_x
            self._y += partial_y

    def move_to(self, x, y):
        """Move to an absolute screen position using tracked relative deltas."""
        target_x = int(x)
        target_y = int(y)
        self.move(target_x - self._x, target_y - self._y)

    def scroll(self, amount):
        self.move(wheel=int(amount))

    def click(self, buttons):
        self._mouse.click(int(buttons))

    def press(self, buttons):
        self._mouse.press(int(buttons))

    def release(self, buttons):
        self._mouse.release(int(buttons))

    def release_all(self):
        self._mouse.release_all()

    def drag(self, x, y, button=1):
        self.press(button)
        self.move_to(x, y)
        self.release(button)

    @property
    def position(self):
        return self._x, self._y
