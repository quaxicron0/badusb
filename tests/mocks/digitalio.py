"""Stub CircuitPython `digitalio` module for host-side tests."""

import board

created = []


class Direction:
    OUTPUT = 1
    INPUT = 2


class Pull:
    UP = 1
    DOWN = 2


class DigitalInOut:
    def __init__(self, pin):
        self.pin = pin
        self.value = board.BUTTON_STATES.get(str(pin), True)
        self.direction = None
        self.pull = None
        created.append(self)

    def switch_to_input(self, pull=None):
        self.direction = Direction.INPUT
        self.pull = pull

    def deinit(self):
        pass

    def __repr__(self):
        return "<DigitalInOut " + str(self.pin) + ">"
