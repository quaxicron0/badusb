"""Boot setup.

Hold the configured button (HIDE_DRIVE_PIN) while powering on to hide the
USB mass-storage drive for deployment. Boot without the button to keep the
drive visible, which is the recovery path for editing payload files.
"""

import board
from digitalio import DigitalInOut, Pull
from storage import disable_usb_drive

from badusb import config

pin = getattr(board, config.HIDE_DRIVE_PIN, None)
if pin is not None:
    button = DigitalInOut(pin)
    button.switch_to_input(pull=Pull.UP)
    if not button.value:
        disable_usb_drive()
    button.deinit()
