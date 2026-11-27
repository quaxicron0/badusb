"""Small expression evaluator for payload variables.

No regex, no eval(): CircuitPython has neither a complete `re` module nor a
safe `eval`. Grammar, lowest to highest precedence:

    or_expr   := and_expr ('||' and_expr)*
    and_expr  := cmp_expr ('&&' cmp_expr)*
    cmp_expr  := add_expr (('=='|'!='|'<'|'>'|'<='|'>=') add_expr)*
    add_expr  := mul_expr (('+'|'-') mul_expr)*
    mul_expr  := unary (('*'|'/'|'%') unary)*
    unary     := ('-'|'!'|'NOT') unary | primary
    primary   := NUMBER | STRING | '$'NAME | IDENT | '(' or_expr ')'
"""

# Token types
EOF = 0
NUMBER = 1
STRING = 2
VARIABLE = 3
IDENT = 4
OP = 5

_TWO_CHAR_OPS = ("==", "!=", "<=", ">=", "&&", "||")
_ONE_CHAR_OPS = "+-*/%()<>,!"
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', "'": "'"}


class ExprError(Exception):
    """Raised for malformed expressions and undefined variables."""


class _Lexer:
    def __init__(self, text):
        self.text = text
        self.pos = 0

    def next_token(self):
        text = self.text
        n = len(text)
        while self.pos < n and text[self.pos] in " \t":
            self.pos += 1
        if self.pos >= n:
            return EOF, ""

        char = text[self.pos]

        if char.isdigit():
            start = self.pos
            while self.pos < n and text[self.pos].isdigit():
                self.pos += 1
            return NUMBER, int(text[start:self.pos])

        if char in ('"', "'"):
            quote = char
            self.pos += 1
            out = []
            while self.pos < n and text[self.pos] != quote:
                if text[self.pos] == "\\" and self.pos + 1 < n:
                    self.pos += 1
                    out.append(_ESCAPES.get(text[self.pos], text[self.pos]))
                else:
                    out.append(text[self.pos])
                self.pos += 1
            if self.pos >= n:
                raise ExprError("unterminated string literal")
            self.pos += 1
            return STRING, "".join(out)

        if char == "$":
            self.pos += 1
            start = self.pos
            while self.pos < n and (text[self.pos].isalnum() or text[self.pos] == "_"):
                self.pos += 1
            if self.pos == start:
                raise ExprError("empty variable name")
            return VARIABLE, text[start:self.pos]

        pair = text[self.pos:self.pos + 2]
        if pair in _TWO_CHAR_OPS:
            self.pos += 2
            return OP, pair

        if char in _ONE_CHAR_OPS:
            self.pos += 1
            return OP, char

        if char.isalpha() or char == "_":
            start = self.pos
            while self.pos < n and (text[self.pos].isalnum() or text[self.pos] == "_"):
                self.pos += 1
            return IDENT, text[start:self.pos]

        raise ExprError("unexpected character " + char)


class _Parser:
    def __init__(self, text, variables):
        self.lexer = _Lexer(text)
        self.variables = variables
        self.kind, self.value = self.lexer.next_token()

    def _advance(self):
        self.kind, self.value = self.lexer.next_token()

    def _accept_op(self, *ops):
        if self.kind == OP and self.value in ops:
            op = self.value
            self._advance()
            return op
        return None

    def parse(self):
        result = self._or_expr()
        if self.kind != EOF:
            raise ExprError("unexpected token " + str(self.value))
        return result

    def _or_expr(self):
        left = self._and_expr()
        while self._accept_op("||"):
            right = self._and_expr()
            left = bool(left) or bool(right)
        return left

    def _and_expr(self):
        left = self._cmp_expr()
        while self._accept_op("&&"):
            right = self._cmp_expr()
            left = bool(left) and bool(right)
        return left

    def _cmp_expr(self):
        left = self._add_expr()
        while self.kind == OP and self.value in ("==", "!=", "<", ">", "<=", ">="):
            op = self.value
            self._advance()
            right = self._add_expr()
            try:
                if op == "==":
                    left = left == right
                elif op == "!=":
                    left = left != right
                elif op == "<":
                    left = left < right
                elif op == ">":
                    left = left > right
                elif op == "<=":
                    left = left <= right
                else:
                    left = left >= right
            except TypeError:
                # Mixed str/int comparisons are false; != is their negation.
                left = (op == "!=")
        return left

    def _add_expr(self):
        left = self._mul_expr()
        while self.kind == OP and self.value in ("+", "-"):
            op = self.value
            self._advance()
            right = self._mul_expr()
            if op == "+":
                if isinstance(left, str) or isinstance(right, str):
                    left = str(left) + str(right)
                else:
                    left = left + right
            else:
                left = left - right
        return left

    def _mul_expr(self):
        left = self._unary()
        while self.kind == OP and self.value in ("*", "/", "%"):
            op = self.value
            self._advance()
            right = self._unary()
            if op == "%":
                if right == 0:
                    left = 0
                else:
                    left = left % right
                continue
            if right == 0:
                left = 0
            elif op == "*":
                left = left * right
            else:
                left = int(left / right)
        return left

    def _unary(self):
        if self.kind == OP and self.value in ("-", "!"):
            op = self.value
            self._advance()
            value = self._unary()
            return -value if op == "-" else (not value)
        if self.kind == IDENT and self.value.upper() == "NOT":
            self._advance()
            return not self._unary()
        return self._primary()

    def _primary(self):
        if self.kind == NUMBER:
            value = self.value
            self._advance()
            return value
        if self.kind == STRING:
            value = self.value
            self._advance()
            return value
        if self.kind == VARIABLE:
            name = self.value
            self._advance()
            if name not in self.variables:
                raise ExprError("undefined variable " + name)
            return self.variables[name]
        if self.kind == IDENT:
            name = self.value
            self._advance()
            if name.upper() == "TRUE":
                return True
            if name.upper() == "FALSE":
                return False
            raise ExprError("unknown identifier " + name)
        if self.kind == OP and self.value == "(":
            self._advance()
            value = self._or_expr()
            if not (self.kind == OP and self.value == ")"):
                raise ExprError("missing closing parenthesis")
            self._advance()
            return value
        raise ExprError("unexpected token in expression: " + str(self.value))


def evaluate(text, variables):
    """Evaluate *text* using the variable mapping *variables*."""
    return _Parser(str(text), variables).parse()
