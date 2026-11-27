"""Host-side tests using stubbed CircuitPython hardware modules.

Run with: python -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_HERE, "mocks"))
sys.path.insert(0, _ROOT)

import board
import digitalio
from usb_hid import Device

from badusb.command import Command
from badusb.expr import evaluate
from badusb.parser import PayloadParser


def fresh():
    board.BUTTON_STATES.clear()
    digitalio.created.clear()
    Device.KEYBOARD.clear()
    Device.MOUSE.clear()
    Device.CONSUMER_CONTROL.clear()


def new_command(dry_run=False):
    fresh()
    command = Command(dry_run=dry_run)
    Device.KEYBOARD.clear()
    Device.MOUSE.clear()
    Device.CONSUMER_CONTROL.clear()
    return command


def led():
    for item in digitalio.created:
        if str(item.pin) == "LED":
            return item
    raise AssertionError("no LED instance created")


class ExpressionTests(unittest.TestCase):
    def test_arithmetic_precedence(self):
        self.assertEqual(evaluate("1 + 2 * 3", {}), 7)
        self.assertEqual(evaluate("(1 + 2) * 3", {}), 9)
        self.assertEqual(evaluate("7 / 2", {}), 3)
        self.assertEqual(evaluate("7 % 4", {}), 3)

    def test_booleans_and_strings(self):
        self.assertIs(evaluate("$a > 2 && $b < 5", {"a": 3, "b": 4}), True)
        self.assertIs(evaluate("!0", {}), True)
        self.assertIs(evaluate("NOT 0 || 0", {}), True)
        self.assertEqual(evaluate('"a" + "b"', {}), "ab")

    def test_undefined_variable_raises(self):
        with self.assertRaises(Exception):
            evaluate("$missing + 1", {})


class ParserTests(unittest.TestCase):
    def test_quotes_comments_and_nesting(self):
        text = (
            'REM ignored\n'
            'STRING hello "big world"\n'
            'IF $x == 1\n'
            '  LED ON\n'
            'ELSE\n'
            '  LED OFF\n'
            'END_IF\n'
        )
        parser = PayloadParser()
        tree = parser.parse(text)
        self.assertEqual(parser.errors, [])
        self.assertEqual([s["cmd"] for s in tree], ["STRING", "IF"])
        self.assertEqual(tree[0]["args"], ["hello", "big world"])
        self.assertEqual([s["cmd"] for s in tree[1]["body"]], ["LED"])
        self.assertEqual([s["cmd"] for s in tree[1]["else_body"]], ["LED"])

    def test_mismatched_and_unclosed_blocks(self):
        parser = PayloadParser()
        parser.parse("WHILE 1\n  LED ON\nEND_IF\n")
        self.assertTrue(any("does not close" in e for _, _, e in parser.errors))
        self.assertTrue(any("unclosed WHILE" in e for _, _, e in parser.errors))

    def test_lint_unknown_command_and_call(self):
        parser = PayloadParser()
        tree = parser.parse("BOGUS 1\nCALL nope\n")
        parser.lint(tree)
        self.assertTrue(any("unknown command BOGUS" in e for _, _, e in parser.errors))
        self.assertTrue(any("undefined function nope" in e for _, _, e in parser.errors))


class CommandTests(unittest.TestCase):
    def test_shifted_hotkey_no_crash(self):
        command = new_command()
        command.run("HOTKEY !")
        reports = Device.KEYBOARD.reports
        self.assertTrue(any(r[0] == (1 << 1) and r[2] == 0x1E for r in reports))

    def test_combo_hotkey_and_string_spacing(self):
        command = new_command()
        command.run('HOTKEY CTRL+ALT+DELETE\nSTRING hello "big world"')
        reports = Device.KEYBOARD.reports
        self.assertTrue(any(r[0] == 0x05 and 0x4C in r[2:] for r in reports))
        self.assertTrue(any(0x2C in r[2:] for r in reports))  # space typed

    def test_if_else_and_variables(self):
        command = new_command()
        command.run(
            "SET $x 2 + 3 * 4\n"
            "IF $x == 14\n"
            "  LED ON\n"
            "ELSE\n"
            "  LED OFF\n"
            "END_IF\n"
        )
        self.assertEqual(command.variables["x"], 14)
        self.assertTrue(led().value)

    def test_for_loop(self):
        command = new_command()
        command.run("SET $sum 0\nFOR $i 1 4\n INC $sum $i\nNEXT\n")
        self.assertEqual(command.variables["sum"], 10)

    def test_while_with_break(self):
        command = new_command()
        command.run(
            "SET $i 0\n"
            "WHILE $i < 10\n"
            "  INC $i\n"
            "  IF $i == 3\n"
            "    BREAK\n"
            "  END_IF\n"
            "END_WHILE\n"
        )
        self.assertEqual(command.variables["i"], 3)

    def test_repeat_backward_compatibility(self):
        command = new_command()
        command.run("SET $n 0\nREPEAT 4\n INC $n\nEND_REPEAT\n")
        self.assertEqual(command.variables["n"], 4)

    def test_function_params_and_return_scope(self):
        command = new_command()
        command.run(
            "FUNCTION add $a $b\n"
            "  SET $r $a + $b\n"
            "  RETURN\n"
            "END_FUNCTION\n"
            "CALL add 3 4\n"
            "SET $after 1\n"
        )
        self.assertEqual(command.variables["r"], 7)
        self.assertEqual(command.variables["after"], 1)

    def test_if_button(self):
        command = new_command()
        board.BUTTON_STATES["GP5"] = False  # pressed (pull-up reads low)
        command.run("IF_BUTTON GP5\n SET $hit 1\nELSE\n SET $hit 0\nEND_IF\n")
        self.assertEqual(command.variables["hit"], 1)

    def test_include(self):
        command = new_command()
        with tempfile.TemporaryDirectory() as folder:
            main = os.path.join(folder, "main.dd")
            sub = os.path.join(folder, "sub.dd")
            with open(sub, "w", encoding="utf-8") as handle:
                handle.write("INC $x 2\n")
            with open(main, "w", encoding="utf-8") as handle:
                handle.write("SET $x 5\nINCLUDE sub.dd\nSET $y $x + 1\n")
            command.execute(main)
        self.assertEqual(command.variables["x"], 7)
        self.assertEqual(command.variables["y"], 8)

    def test_lint_and_dry_run_are_hardware_free(self):
        command = new_command(dry_run=True)
        errors = command.run("SET $x 1\nIF $x == 1\n LED ON\n")
        self.assertTrue(any("unclosed IF" in e for e in errors))
        self.assertEqual(Device.KEYBOARD.reports, [])
        self.assertEqual(digitalio.created, [])

    def test_unicode_alt_entry(self):
        command = new_command()
        command.run("UNICODE 233")
        reports = Device.KEYBOARD.reports
        self.assertTrue(any(r[0] == 4 and 0x5A in r[2:] for r in reports))

    def test_consumer_control(self):
        command = new_command()
        command.run("CONSUMER VOLUME_UP")
        self.assertIn(bytes([0xE9, 0x00]), Device.CONSUMER_CONTROL.reports)

    def test_key_overflow_is_detected(self):
        command = new_command()
        keyboard = command._keyboard
        keyboard.press(0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B)
        self.assertEqual(keyboard.dropped_keys, 2)

    def test_runtime_layout_switch(self):
        command = new_command()
        command.run("LAYOUT AZERTY\nKEY A")
        self.assertTrue(any(0x14 in r[2:] for r in Device.KEYBOARD.reports))

    def test_mouse_move_chunking_and_to(self):
        command = new_command()
        command.run("MOUSE MOVE 200 0\nMOUSE TO -50 -50")
        self.assertEqual(len(Device.MOUSE.moves), 4)
        self.assertEqual(command._mouse.position, (-50, -50))

    def test_existing_payloads_still_lint_clean(self):
        for name in ("payload.dd", "payload_2.dd"):
            command = new_command(dry_run=True)
            path = os.path.join(_ROOT, "payloads", name)
            self.assertEqual(command.lint(path), [])

    def test_abort_stops_remaining_commands(self):
        command = new_command()
        command.run("SET $a 1\nABORT\nSET $b 2\n")
        self.assertEqual(command.variables["a"], 1)
        self.assertNotIn("b", command.variables)

    def test_typespeed_and_jitter_commands(self):
        command = new_command()
        command.run("TYPESPEED 5\nJITTER 2\nSTRING hi")
        self.assertEqual(command._typespeed, 5)
        self.assertEqual(command._jitter, 2)

    def test_unicode_hex_via_win_u(self):
        command = new_command()
        command._unicode_method = "win_u"
        command.run("UNICODE 0x1F600")
        reports = Device.KEYBOARD.reports
        self.assertTrue(any(r[0] == (1 << 3) and 0x18 in r[2:] for r in reports))
        self.assertTrue(any(0x1E in r[2:] for r in reports))  # hex digit 1
        self.assertTrue(any(0x28 in r[2:] for r in reports))  # Enter confirms
        self.assertEqual(command.errors, [])


if __name__ == "__main__":
    unittest.main()
