# badusb — CircuitPython HID payload framework (RP2040)

## What it is
A BadUSB framework for an RP2040 board. `code.py` runs a DuckyScript-like
`.dd` payload through the `badusb` package; `boot.py` can hide USB mass
storage with a button at boot. Payload language now has variables,
expressions, control flow, functions with parameters, and INCLUDE.

## Architecture / key files
- `code.py` / `boot.py` — entry points; both read pins/config from `badusb/config.py`.
- `badusb/config.py` — all pin names, defaults, limits, layout, Unicode method.
  Hardware-free; safe to import on a PC.
- `badusb/expr.py` — hand-written lexer + recursive-descent expression parser
  (no `re`, no `eval`). Operators: `+ - * / % == != < > <= >= && || ! NOT`,
  parentheses, `$vars`, quoted strings.
- `badusb/parser.py` — builds a statement tree, matching IF/ELSE/WHILE/FOR/
  REPEAT/FUNCTION blocks, quoted strings with escapes, REM comments, lint.
- `badusb/command.py` — interpreter. Explicit command registry (never
  `hasattr` dispatch). Frames: parameters local, other assignments global.
  Signals: break/continue/return/abort. Guard rails for loops, calls, includes.
- `badusb/keyboard.py` — 8-byte keyboard report, 6KRO with overflow counting,
  keydown/keyup, layout switching, Unicode entry, consumer/media keys, jitter.
- `badusb/mouse.py` — chunked relative moves, tracked `move_to`, drag/hold.
- `badusb/layouts/{qwerty,qwertz,azerty}.py` — 128-entry ASCII→HID tables.
- `payloads/*.dd` — user payloads (`payload_2.dd` is uncommitted user work;
  preserve it).

## Command set
DELAY, RANDOM_DELAY, STRING/TYPE, HOTKEY/PRESS, KEY, KEYDOWN, KEYUP,
LED [BLINK], SAY, MOUSE (MOVE/TO/SCROLL/CLICK/DOWN/UP/DRAG), RANDOM,
WAIT_FOR_BUTTON, SET/LET, INC/DEC, FUNCTION/CALL, INCLUDE, UNICODE,
CONSUMER, LAYOUT, TYPESPEED, JITTER, PRINT, BREAK, CONTINUE, RETURN,
ABORT/EXIT, IF/ELSE/END_IF, IF_BUTTON, WHILE/END_WHILE, FOR/NEXT,
REPEAT/END_REPEAT.

## Verification (no hardware needed)
```
python -m unittest discover -s tests -v
```
`tests/mocks/` stubs `board`, `digitalio`, `usb_hid`, `storage`, `micropython`.
25 tests cover expressions, parser, control flow, functions, include,
lint/dry-run, shifted hotkeys, Unicode, consumer keys, overflow, mouse.

## Decisions / state (2026-11-27)
- Fixed: shifted-key `append(*keycode)` crash, whitespace-sensitive parser,
  silent exception swallowing, unbounded loops, hardcoded pins/layout.
- Hex Unicode literals (`0x...`) are parsed before the expression evaluator.
- Keep `MAX_*` limits in config so a bad payload cannot hang the device.
- Never revert the user's uncommitted payload edits.
