"""Structured payload parser.

Turns a .dd file into a tree of statements so control flow is validated once
at load time instead of by mutating a program counter during execution.
Handles quoted strings with escapes, REM comments, and nested blocks.
"""

from .expr import ExprError, evaluate

OPENERS = {
    "IF": ("END_IF", "ENDIF"),
    "IF_BUTTON": ("END_IF", "ENDIF"),
    "WHILE": ("END_WHILE", "ENDWHILE"),
    "FOR": ("NEXT",),
    "REPEAT": ("END_REPEAT", "ENDREPEAT"),
    "FUNCTION": ("END_FUNCTION", "ENDFUNCTION"),
}

CLOSERS = set()
for _closers in OPENERS.values():
    for _closer in _closers:
        CLOSERS.add(_closer)

# Commands that do real work (used by lint to flag unknown commands).
BUILTIN_COMMANDS = {
    "DELAY", "RANDOM_DELAY", "STRING", "TYPE", "HOTKEY", "PRESS",
    "KEY", "KEYDOWN", "KEYUP", "LED", "SAY", "MOUSE", "RANDOM",
    "WAIT_FOR_BUTTON", "SET", "LET", "INC", "DEC", "CALL", "INCLUDE",
    "UNICODE", "CONSUMER", "LAYOUT", "TYPESPEED", "JITTER", "PRINT",
    "BREAK", "CONTINUE", "RETURN", "ABORT", "EXIT", "REM",
}

_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', "'": "'"}


class ParseError(Exception):
    """Raised when strict parsing is requested and the payload is invalid."""


def tokenize(line):
    """Split one line into tokens; quoted strings stay a single token."""
    text = line.strip()
    if not text:
        return []
    tokens = []
    i = 0
    n = len(text)
    while i < n:
        while i < n and text[i] in " \t":
            i += 1
        if i >= n:
            break
        if text[i] in ('"', "'"):
            quote = text[i]
            i += 1
            out = []
            while i < n and text[i] != quote:
                if text[i] == "\\" and i + 1 < n:
                    i += 1
                    out.append(_ESCAPES.get(text[i], text[i]))
                else:
                    out.append(text[i])
                i += 1
            if i >= n:
                raise ExprError("unterminated string literal")
            i += 1
            tokens.append("".join(out))
        else:
            start = i
            while i < n and text[i] not in " \t":
                i += 1
            tokens.append(text[start:i])
    return tokens


class PayloadParser:
    """Build a statement tree from payload text."""

    def __init__(self):
        self.errors = []

    def parse(self, text, source="<payload>"):
        root = []
        stack = [(root, None)]

        for lineno, line in enumerate(text.splitlines(), 1):
            try:
                tokens = tokenize(line)
            except ExprError as exc:
                self._error(source, lineno, str(exc))
                continue

            if not tokens or tokens[0].upper() == "REM":
                continue

            cmd = tokens[0].upper()
            args = tokens[1:]
            statement = {
                "cmd": cmd,
                "args": args,
                "line": lineno,
                "source": source,
                "body": [],
                "else_body": [],
            }
            current, owner = stack[-1]

            if cmd in OPENERS:
                current.append(statement)
                if cmd == "FUNCTION":
                    statement["name"] = args[0] if args else ""
                    statement["params"] = [a.lstrip("$") for a in args[1:]]
                elif cmd == "FOR":
                    statement["var"] = args[0].lstrip("$") if args else ""
                stack.append((statement["body"], statement))
                continue

            if cmd == "ELSE":
                if owner is None or owner["cmd"] not in ("IF", "IF_BUTTON"):
                    self._error(source, lineno, "ELSE without matching IF")
                    continue
                if owner["else_body"]:
                    self._error(source, lineno, "duplicate ELSE")
                    continue
                stack[-1] = (owner["else_body"], owner)
                continue

            if cmd in CLOSERS:
                if owner is None:
                    self._error(source, lineno, cmd + " without matching block")
                    continue
                if cmd not in OPENERS[owner["cmd"]]:
                    self._error(
                        source, lineno,
                        cmd + " does not close " + owner["cmd"],
                    )
                    continue
                stack.pop()
                continue

            current.append(statement)

        while len(stack) > 1:
            _, owner = stack.pop()
            self._error(
                source, owner["line"],
                "unclosed " + owner["cmd"] + " block",
            )

        return root

    def lint(self, statements):
        """Report undefined function calls and unsupported commands."""
        functions = set()
        calls = []

        def walk(items):
            for stmt in items:
                if stmt["cmd"] == "FUNCTION":
                    functions.add(stmt["name"])
                elif stmt["cmd"] == "CALL":
                    calls.append(stmt)
                elif stmt["cmd"] not in BUILTIN_COMMANDS and stmt["cmd"] not in OPENERS:
                    self._error(
                        stmt["source"], stmt["line"],
                        "unknown command " + stmt["cmd"],
                    )
                walk(stmt["body"])
                walk(stmt["else_body"])

        walk(statements)
        for stmt in calls:
            name = stmt["args"][0] if stmt["args"] else ""
            if name not in functions:
                self._error(
                    stmt["source"], stmt["line"],
                    "call to undefined function " + name,
                )

    def _error(self, source, line, message):
        self.errors.append((source, line, message))
