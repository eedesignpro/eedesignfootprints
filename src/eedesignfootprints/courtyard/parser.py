"""
parser_fp.py

Parses KiCad .kicad_mod s-expression text into nested Python lists.

The tool reads footprints with this parser only. It writes them through
`eedesigncore` (see ``exporter.py``), which keeps every number as KiCad wrote it.
"""


class QuotedStr(str):
    """String that was double-quoted in the original s-expression."""


class PipeStr(str):
    """String that was pipe-delimited (|...|) in the original s-expression."""


class _Tokenizer:
    """Stateful tokenizer over s-expression text. Yields '(' / ')' or (kind, value) tuples."""

    _WHITESPACE = " \t\r\n"
    _ATOM_TERMINATORS = ' \t\r\n()"|'

    def __init__(self, text: str):
        self.text = text
        self.pos = 0
        self.n = len(text)

    def skip_white_space(self) -> None:
        while self.pos < self.n and self.text[self.pos] in self._WHITESPACE:
            self.pos += 1

    def next_token(self) -> str | tuple[str, str] | None:
        """Return the next token, or None at EOF."""
        self.skip_white_space()

        if self.pos >= self.n:
            return None

        char = self.text[self.pos]
        if char == "(":
            self.pos += 1
            return "("

        if char == ")":
            self.pos += 1
            return ")"

        if char == "|":
            return ("pipe", self._read_delimited("|"))

        if char == '"':
            return ("str", self._read_quoted())

        return ("atom", self._read_atom())

    def _read_delimited(self, delimiter: str) -> str:
        """Read content between matching delimiter characters."""
        self.pos += 1
        start = self.pos

        while self.pos < self.n and self.text[self.pos] != delimiter:
            self.pos += 1

        content = self.text[start : self.pos]
        self.pos += 1

        return content

    def _read_quoted(self) -> str:
        """Read a double-quoted string with backslash escapes."""
        self.pos += 1
        buffer: list[str] = []

        while self.pos < self.n:
            char = self.text[self.pos]
            if char == "\\":
                self.pos += 1
                buffer.append(self.text[self.pos])

            elif char == '"':
                self.pos += 1
                return "".join(buffer)

            else:
                buffer.append(char)

            self.pos += 1

        return "".join(buffer)

    def _read_atom(self) -> str:
        start = self.pos
        while self.pos < self.n and self.text[self.pos] not in self._ATOM_TERMINATORS:
            self.pos += 1

        return self.text[start : self.pos]


def _atom_to_value(raw: str) -> int | float | str:
    """Convert a bare atom to int / float if numeric, otherwise return as-is."""
    try:
        return float(raw) if "." in raw else int(raw)
    except ValueError:
        return raw


_TOKEN_HANDLERS = {
    "atom": _atom_to_value,
    "str": QuotedStr,
    "pipe": PipeStr,
}


def _parse_node(tokenizer: _Tokenizer) -> list:
    """Read children until matching ')' or EOF."""
    children: list = []
    while True:
        tok = tokenizer.next_token()

        if tok is None or tok == ")":
            return children

        if tok == "(":
            children.append(_parse_node(tokenizer))
            continue

        kind, value = tok
        children.append(_TOKEN_HANDLERS[kind](value))


def parse_expression(text: str) -> list:
    """
    Parse a KiCad s-expression string into a nested Python list.

    Three token types stay distinct:

    - Bare atoms are converted to ``int`` or ``float`` where possible, otherwise kept as plain
    ``str``.
    - Double-quoted strings become :class:`QuotedStr` instances.
    - Pipe-delimited blocks (``|...|``) become :class:`PipeStr` instances.

    :param text: Full text context of a .kicad_mod file.
    :returns: Nested list representing the top-level s-expression node.
    """
    tokenizer = _Tokenizer(text)
    opening = tokenizer.next_token()
    assert opening == "(", "Expected opening '('"

    return _parse_node(tokenizer)
