"""Entry point: run the configured payload."""

from badusb import config
from badusb.command import Command

if __name__ == "__main__":
    Command().execute(config.DEFAULT_PAYLOAD)
