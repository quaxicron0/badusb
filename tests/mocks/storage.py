"""Stub CircuitPython `storage` module for host-side tests."""

disabled = False


def disable_usb_drive():
    global disabled
    disabled = True
