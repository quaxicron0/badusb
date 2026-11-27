"""Payload interpreter.

Commands are dispatched through an explicit registry (never via hasattr),
and payloads are parsed into a statement tree before execution. Supports
variables, expressions, IF/ELSE, WHILE, FOR, REPEAT, parameterized
functions, INCLUDE, dry-run/lint, and an emergency abort signal.
"""

from . import config
from .expr import ExprError, evaluate
from .parser import PayloadParser

SIGNAL_BREAK = "break"
SIGNAL_CONTINUE = "continue"
SIGNAL_RETURN = "return"
SIGNAL_ABORT = "abort"

_SAY_MAP = {
    0: "9", 1: "5", 2: "8", 3: "0", 4: "2",
    5: "7", 6: "1", 7: "3", 8: "6", 9: "4",
}

_CONTROL_COMMANDS = {
    "IF", "IF_BUTTON", "WHILE", "FOR", "REPEAT", "FUNCTION",
    "SET", "LET", "INC", "DEC", "PRINT",
}


class Frame:
    """One scope. Globals are shared; function calls get their own locals."""

    def __init__(self, variables, locals_=None, local_names=None):
        self.variables = variables
        self.locals = variables if locals_ is None else locals_
        self.local_names = local_names or set()

    def get(self, name):
        if name in self.locals:
            return self.locals[name]
        if name in self.variables:
            return self.variables[name]
        return 0

    def set(self, name, value):
        # Parameters stay local; any other assignment updates global state.
        target = self.locals if name in self.local_names else self.variables
        target[name] = value

    def __contains__(self, name):
        return name in self.locals or name in self.variables

    def __getitem__(self, name):
        return self.get(name)


class Command:
    def __init__(self, dry_run=False) -> None:
        self._dry_run = dry_run
        self.variables = {}
        self._functions = {}
        self._include_depth = 0
        self._call_depth = 0
        self._typespeed = config.DEFAULT_TYPESPEED_MS
        self._jitter = config.DEFAULT_JITTER_MS
        self._unicode_method = config.UNICODE_METHOD
        self._keyboard = None
        self._mouse = None
        self._led = None
        self._commands = {}
        self.errors = []

        if not dry_run:
            from time import monotonic
            from digitalio import DigitalInOut, Direction, Pull
            import board

            from .keyboard import Keyboard
            from .mouse import Mouse

            self._board = board
            self._DigitalInOut = DigitalInOut
            self._Pull = Pull
            self._monotonic = monotonic
            self._keyboard = Keyboard()
            self._mouse = Mouse()
            self._led = DigitalInOut(getattr(board, config.LED_PIN))
            self._led.direction = Direction.OUTPUT
            self._commands = self._build_registry()
            self.__pause()

    # --- Registry --------------------------------------------------------
    def _build_registry(self):
        return {
            "DELAY": self._cmd_delay,
            "RANDOM_DELAY": self._cmd_random_delay,
            "STRING": self._cmd_string,
            "TYPE": self._cmd_string,
            "HOTKEY": self._cmd_hotkey,
            "PRESS": self._cmd_hotkey,
            "KEY": self._cmd_key,
            "KEYDOWN": self._cmd_keydown,
            "KEYUP": self._cmd_keyup,
            "LED": self._cmd_led,
            "SAY": self._cmd_say,
            "MOUSE": self._cmd_mouse,
            "RANDOM": self._cmd_random,
            "WAIT_FOR_BUTTON": self._cmd_wait_for_button,
            "SET": self._cmd_set,
            "LET": self._cmd_set,
            "INC": self._cmd_inc,
            "DEC": self._cmd_dec,
            "CALL": self._cmd_call,
            "INCLUDE": self._cmd_include,
            "UNICODE": self._cmd_unicode,
            "CONSUMER": self._cmd_consumer,
            "LAYOUT": self._cmd_layout,
            "TYPESPEED": self._cmd_typespeed,
            "JITTER": self._cmd_jitter,
            "PRINT": self._cmd_print,
            "BREAK": self._cmd_break,
            "CONTINUE": self._cmd_continue,
            "RETURN": self._cmd_return,
            "ABORT": self._cmd_abort,
            "EXIT": self._cmd_abort,
        }

    def __pause(self) -> None:
        """Wait while the arming button is held, then start."""
        pin = self._pin(config.ARM_BUTTON_PIN)
        if pin is None:
            return
        button = self._DigitalInOut(pin)
        button.switch_to_input(pull=self._Pull.UP)
        deadline = 0
        if config.DEFAULT_BUTTON_TIMEOUT_MS:
            deadline = self._monotonic() + config.DEFAULT_BUTTON_TIMEOUT_MS / 1000
        try:
            while not button.value:
                from time import sleep
                sleep(config.BUTTON_POLL_SECONDS)
                if deadline and self._monotonic() >= deadline:
                    break
        finally:
            button.deinit()

    # --- Entry points -----------------------------------------------------
    def execute(self, path: str):
        with open(path, "r", encoding="utf-8") as payload:
            self.run(payload.read(), path)

    def lint(self, path: str):
        """Parse and statically check a payload without touching hardware."""
        with open(path, "r", encoding="utf-8") as payload:
            text = payload.read()
        parser = PayloadParser()
        statements = parser.parse(text, path)
        parser.lint(statements)
        self.errors = []
        for source_name, line, message in parser.errors:
            self._report(source_name, line, message)
        return self.errors

    def run(self, text: str, source="<payload>"):
        parser = PayloadParser()
        statements = parser.parse(text, source)
        parser.lint(statements)
        self.errors = []
        for source_name, line, message in parser.errors:
            self._report(source_name, line, message)
        if self._dry_run:
            return self.errors

        self._index_functions(statements)
        frame = Frame(self.variables, self.variables)
        try:
            self._execute_block(statements, frame)
        except Exception as exc:
            self._report(source, 0, "runtime error: " + str(exc))
        finally:
            if self._keyboard:
                self._keyboard.release()
            if self._mouse:
                self._mouse.release_all()
        return self.errors

    # --- Execution engine -------------------------------------------------
    def _index_functions(self, statements):
        for stmt in statements:
            if stmt["cmd"] == "FUNCTION":
                self._functions[stmt["name"]] = stmt
            self._index_functions(stmt["body"])
            self._index_functions(stmt["else_body"])

    def _execute_block(self, statements, frame):
        for stmt in statements:
            signal = self._execute_statement(stmt, frame)
            if signal is not None:
                return signal
        return None

    def _execute_statement(self, stmt, frame):
        cmd = stmt["cmd"]
        args = stmt["args"]

        if cmd == "IF":
            return self._execute_branch(stmt, self._condition(args, frame, stmt), frame)
        if cmd == "IF_BUTTON":
            name = args[0] if args else ""
            return self._execute_branch(stmt, self._button_pressed(name), frame)
        if cmd == "WHILE":
            return self._execute_while(stmt, frame)
        if cmd == "FOR":
            return self._execute_for(stmt, frame)
        if cmd == "REPEAT":
            return self._execute_repeat(stmt, frame)
        if cmd == "FUNCTION":
            return None  # function bodies only run through CALL

        if self._dry_run and cmd not in _CONTROL_COMMANDS:
            return None

        handler = self._commands.get(cmd)
        if handler is None:
            self._report(stmt["source"], stmt["line"], "unknown command " + cmd)
            return None
        return handler(args, stmt, frame)

    def _execute_branch(self, stmt, condition, frame):
        body = stmt["body"] if condition else stmt["else_body"]
        return self._execute_block(body, frame)

    def _execute_while(self, stmt, frame):
        iterations = 0
        while self._condition(stmt["args"], frame, stmt):
            signal = self._execute_block(stmt["body"], frame)
            if signal == SIGNAL_ABORT:
                return SIGNAL_ABORT
            if signal == SIGNAL_BREAK:
                break
            iterations += 1
            if iterations >= config.MAX_LOOP_ITERATIONS:
                self._report(stmt["source"], stmt["line"], "WHILE iteration limit reached")
                break
        return None

    def _execute_for(self, stmt, frame):
        var = stmt.get("var", "")
        args = stmt["args"]
        if not var or len(args) < 2:
            self._report(stmt["source"], stmt["line"], "FOR needs a variable, start and end")
            return None
        start = self._int(self._resolve(args[1:2], frame, stmt), 0)
        end = self._int(self._resolve(args[2:3], frame, stmt), 0)
        step = self._int(self._resolve(args[3:4], frame, stmt, "1"), 1)
        if step == 0:
            step = 1
        count = 0
        value = start
        while (value <= end if step > 0 else value >= end):
            frame.set(var, value)
            signal = self._execute_block(stmt["body"], frame)
            if signal == SIGNAL_ABORT:
                return SIGNAL_ABORT
            if signal == SIGNAL_BREAK:
                break
            value += step
            count += 1
            if count >= config.MAX_LOOP_ITERATIONS:
                self._report(stmt["source"], stmt["line"], "FOR iteration limit reached")
                break
        return None

    def _execute_repeat(self, stmt, frame):
        if not stmt["args"]:
            self._report(stmt["source"], stmt["line"], "REPEAT needs a count")
            return None
        count = self._int(self._resolve(stmt["args"][:1], frame, stmt), 0)
        count = max(0, min(count, config.MAX_REPEAT))
        for _ in range(count):
            signal = self._execute_block(stmt["body"], frame)
            if signal == SIGNAL_ABORT:
                return SIGNAL_ABORT
            if signal == SIGNAL_BREAK:
                break
        return None

    # --- Helpers ----------------------------------------------------------
    def _resolve(self, tokens, frame, stmt, default=0):
        if not tokens:
            return default
        try:
            return evaluate(" ".join(tokens), frame)
        except ExprError as exc:
            self._report(stmt["source"], stmt["line"], str(exc))
            return default

    def _int(self, value, default=0):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def _condition(self, tokens, frame, stmt):
        if not tokens:
            return False
        first = tokens[0].upper()
        if first == "BUTTON" and len(tokens) > 1:
            return self._button_pressed(tokens[1])
        if first == "NOT":
            return not self._condition(tokens[1:], frame, stmt)
        return bool(self._resolve(tokens, frame, stmt))

    def _pin(self, name):
        return getattr(self._board, str(name).upper(), None)

    def _button_pressed(self, name):
        pin = self._pin(name)
        if pin is None:
            self._report("<payload>", 0, "unknown pin " + str(name))
            return False
        button = self._DigitalInOut(pin)
        button.switch_to_input(pull=self._Pull.UP)
        pressed = not button.value
        button.deinit()
        return pressed

    def _key_codes(self, token):
        result = []
        for name in str(token).split("+"):
            code = self._keyboard.keycode_for(name)
            if code is None:
                self._report("<payload>", 0, "unknown key " + name)
                continue
            if isinstance(code, (list, tuple)):
                result.extend(code)  # the original append(*keycode) crashed here
            else:
                result.append(code)
        return result

    def _report(self, source, line, message):
        text = source + ":" + str(line) + ": " + message
        self.errors.append(text)
        if config.VERBOSE_ERRORS:
            print(text)

    # --- Commands ---------------------------------------------------------
    def _cmd_delay(self, args, stmt, frame):
        from time import sleep
        ms = self._int(self._resolve(args[:1], frame, stmt), config.DEFAULT_DELAY_MS)
        if ms > 0:
            sleep(ms / 1000)

    def _cmd_random_delay(self, args, stmt, frame):
        from time import sleep
        from random import randint
        if len(args) < 2:
            self._report(stmt["source"], stmt["line"], "RANDOM_DELAY needs min and max")
            return None
        low = self._int(self._resolve(args[:1], frame, stmt), 0)
        high = self._int(self._resolve(args[1:2], frame, stmt), 0)
        if low > high:
            low, high = high, low
        sleep(randint(low, high) / 1000)

    def _cmd_string(self, args, stmt, frame):
        text = " ".join(args)
        self._keyboard.string(text, self._typespeed, self._jitter, self._unicode_method)

    def _cmd_hotkey(self, args, stmt, frame):
        codes = []
        for token in args:
            codes.extend(self._key_codes(token))
        if codes:
            self._keyboard.hotkey(*codes)

    def _cmd_key(self, args, stmt, frame):
        if args:
            self._keyboard.key(args[0])

    def _cmd_keydown(self, args, stmt, frame):
        codes = []
        for token in args:
            codes.extend(self._key_codes(token))
        if codes:
            self._keyboard.keydown(*codes)

    def _cmd_keyup(self, args, stmt, frame):
        codes = []
        for token in args:
            codes.extend(self._key_codes(token))
        if codes:
            self._keyboard.keyup(*codes)

    def _cmd_led(self, args, stmt, frame):
        if not args:
            return None
        mode = args[0].upper()
        if mode == "BLINK":
            from time import sleep
            on_ms = self._int(self._resolve(args[1:2], frame, stmt, "100"), 100)
            off_ms = self._int(self._resolve(args[2:3], frame, stmt, "100"), 100)
            times = self._int(self._resolve(args[3:4], frame, stmt, "1"), 1)
            for _ in range(max(0, min(times, 1000))):
                self._led.value = True
                sleep(on_ms / 1000)
                self._led.value = False
                sleep(off_ms / 1000)
        else:
            self._led.value = mode in ("ON", "TRUE", "1")

    def _cmd_say(self, args, stmt, frame):
        if not args:
            return None
        arg = args[0]
        if len(arg) == 1 and arg.isdigit():
            self._keyboard.string(_SAY_MAP[int(arg)], self._typespeed, self._jitter)

    def _cmd_mouse(self, args, stmt, frame):
        if not args:
            return None
        action = args[0].upper()
        if action == "MOVE" and len(args) >= 3:
            self._mouse.move(
                self._int(self._resolve(args[1:2], frame, stmt)),
                self._int(self._resolve(args[2:3], frame, stmt)),
            )
        elif action == "TO" and len(args) >= 3:
            self._mouse.move_to(
                self._int(self._resolve(args[1:2], frame, stmt)),
                self._int(self._resolve(args[2:3], frame, stmt)),
            )
        elif action == "SCROLL" and len(args) >= 2:
            self._mouse.scroll(self._int(self._resolve(args[1:2], frame, stmt)))
        elif action in ("CLICK", "DOWN", "UP") and len(args) >= 2:
            mask = 0
            button = args[1].upper()
            if "LEFT" in button or button == "1":
                mask |= 1
            if "RIGHT" in button or button == "2":
                mask |= 2
            if "MIDDLE" in button or button == "4":
                mask |= 4
            getattr(self._mouse, action.lower())(mask)
        elif action == "DRAG" and len(args) >= 3:
            self._mouse.drag(
                self._int(self._resolve(args[1:2], frame, stmt)),
                self._int(self._resolve(args[2:3], frame, stmt)),
            )

    def _cmd_random(self, args, stmt, frame):
        from random import randint
        low = self._int(self._resolve(args[:1], frame, stmt, "0"), 0)
        if len(args) >= 2:
            high = self._int(self._resolve(args[1:2], frame, stmt, "9"), 9)
        else:
            high = 9 if low == 0 else low
            low = 0
        if low > high:
            low, high = high, low
        self._keyboard.string(str(randint(low, high)), self._typespeed, self._jitter)

    def _cmd_wait_for_button(self, args, stmt, frame):
        from time import sleep
        if not args:
            return None
        pin = self._pin(args[0])
        if pin is None:
            self._report(stmt["source"], stmt["line"], "unknown pin " + args[0])
            return None
        button = self._DigitalInOut(pin)
        button.switch_to_input(pull=self._Pull.UP)
        timeout = self._int(self._resolve(args[1:2], frame, stmt,
                                          str(config.DEFAULT_BUTTON_TIMEOUT_MS)), 0)
        deadline = self._monotonic() + timeout / 1000 if timeout else 0
        try:
            while button.value:
                sleep(config.BUTTON_POLL_SECONDS)
                if deadline and self._monotonic() >= deadline:
                    break
        finally:
            button.deinit()

    def _cmd_set(self, args, stmt, frame):
        if not args:
            return None
        name = args[0].lstrip("$")
        frame.set(name, self._resolve(args[1:], frame, stmt, 0))

    def _cmd_inc(self, args, stmt, frame):
        if not args:
            return None
        name = args[0].lstrip("$")
        amount = self._int(self._resolve(args[1:], frame, stmt, "1"), 1)
        frame.set(name, self._int(frame.get(name)) + amount)

    def _cmd_dec(self, args, stmt, frame):
        if not args:
            return None
        name = args[0].lstrip("$")
        amount = self._int(self._resolve(args[1:], frame, stmt, "1"), 1)
        frame.set(name, self._int(frame.get(name)) - amount)

    def _cmd_call(self, args, stmt, frame):
        if not args:
            return None
        name = args[0]
        function = self._functions.get(name)
        if function is None:
            self._report(stmt["source"], stmt["line"], "undefined function " + name)
            return None
        if self._call_depth >= config.MAX_CALL_DEPTH:
            self._report(stmt["source"], stmt["line"], "call depth limit reached")
            return None
        locals_ = {}
        for index, param in enumerate(function["params"]):
            locals_[param] = self._resolve(args[index + 1:index + 2], frame, stmt, 0)
        self._call_depth += 1
        try:
            scope = Frame(self.variables, locals_, set(locals_.keys()))
            signal = self._execute_block(function["body"], scope)
        finally:
            self._call_depth -= 1
        return None if signal == SIGNAL_RETURN else signal

    def _cmd_include(self, args, stmt, frame):
        if not args:
            return None
        if self._include_depth >= config.MAX_INCLUDE_DEPTH:
            self._report(stmt["source"], stmt["line"], "include depth limit reached")
            return None
        source = stmt["source"]
        path = args[0]
        if not path.startswith("/") and ":" not in path:
            index = max(source.rfind("/"), source.rfind("\\"))
            if index >= 0:
                path = source[:index + 1] + path
        try:
            with open(path, "r", encoding="utf-8") as handle:
                text = handle.read()
        except OSError as exc:
            self._report(stmt["source"], stmt["line"], "include failed: " + str(exc))
            return None
        parser = PayloadParser()
        statements = parser.parse(text, path)
        parser.lint(statements)
        for source_name, line, message in parser.errors:
            self._report(source_name, line, message)
        self._index_functions(statements)
        self._include_depth += 1
        try:
            return self._execute_block(statements, frame)
        finally:
            self._include_depth -= 1

    def _cmd_unicode(self, args, stmt, frame):
        if not args:
            return None
        raw = str(args[0]).strip()
        try:
            if raw[:2].lower() == "0x":
                code = int(raw[2:], 16)
            elif raw.isdigit():
                code = int(raw)
            else:
                code = self._int(self._resolve(args[:1], frame, stmt, "0"), 0)
            self._keyboard.unicode_char(chr(code), self._unicode_method)
        except (ValueError, OverflowError) as exc:
            self._report(stmt["source"], stmt["line"], "bad Unicode code point: " + str(exc))

    def _cmd_consumer(self, args, stmt, frame):
        if args and not self._keyboard.consumer(args[0]):
            self._report(stmt["source"], stmt["line"], "unknown consumer key " + args[0])

    def _cmd_layout(self, args, stmt, frame):
        if args and not self._keyboard.set_layout(args[0]):
            self._report(stmt["source"], stmt["line"], "unknown layout " + args[0])

    def _cmd_typespeed(self, args, stmt, frame):
        self._typespeed = max(0, self._int(self._resolve(args[:1], frame, stmt), 0))

    def _cmd_jitter(self, args, stmt, frame):
        self._jitter = max(0, self._int(self._resolve(args[:1], frame, stmt), 0))

    def _cmd_print(self, args, stmt, frame):
        print(" ".join(str(self._resolve([a], frame, stmt, a)) for a in args))

    def _cmd_break(self, args, stmt, frame):
        return SIGNAL_BREAK

    def _cmd_continue(self, args, stmt, frame):
        return SIGNAL_CONTINUE

    def _cmd_return(self, args, stmt, frame):
        return SIGNAL_RETURN

    def _cmd_abort(self, args, stmt, frame):
        return SIGNAL_ABORT
