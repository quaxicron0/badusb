"""Device-independent configuration for the badusb framework.

All pin names are strings so this module imports cleanly on a PC for tests.
CircuitPython modules (board, usb_hid, ...) are imported only where used.
"""

# --- Hardware -----------------------------------------------------------
ARM_BUTTON_PIN = "GP5"       # Command.__pause waits while this is held
HIDE_DRIVE_PIN = "GP1"       # boot.py hides mass storage while held
LED_PIN = "LED"

# --- Payload defaults ----------------------------------------------------
DEFAULT_PAYLOAD = "payloads/payload.dd"
DEFAULT_DELAY_MS = 500
DEFAULT_TYPESPEED_MS = 0
DEFAULT_JITTER_MS = 0        # random +/- spread added to key hold time
LAYOUT = "QWERTY"            # QWERTY | QWERTZ | AZERTY

# --- Unicode input -------------------------------------------------------
# alt    : Windows Alt + numpad decimal (BMP / Windows-1252 only)
# win_u  : Windows Win+U then hex digits then Enter
# linux  : Linux Ctrl+Shift+U then hex digits then Enter
# none   : skip non-ASCII characters
UNICODE_METHOD = "alt"
UNICODE_IN_STRING = True

# --- Limits (safety rails, prevent a hung device with keys held) ---------
MAX_REPEAT = 10000
MAX_LOOP_ITERATIONS = 100000
MAX_CALL_DEPTH = 32
MAX_INCLUDE_DEPTH = 8
BUTTON_POLL_SECONDS = 0.01
DEFAULT_BUTTON_TIMEOUT_MS = 0   # 0 means wait forever

# --- Diagnostics ---------------------------------------------------------
VERBOSE_ERRORS = True        # print payload errors to serial
