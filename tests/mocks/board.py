"""Stub CircuitPython `board` module for host-side tests."""

BUTTON_STATES = {}

LED = "LED"
GP1 = "GP1"
GP5 = "GP5"


def __getattr__(name):
    return name.upper()
