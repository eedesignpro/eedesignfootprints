"""
Unit tests for the s-expression parser.

Coverage areas:
- Input handling: numeric atoms, quoted strings, pipe-blocks, escape sequence.
- Edge cases: empty lists, deep nesting, scientific notation quirk, whitespace.
- Malformed input: lenient behavior on truncated / missing-paren inputs.
"""

import pytest

from eedesignfootprints.courtyard.parser import (
    QuotedStr,
    parse_expression,
)


class TestParseAtoms:
    """Atom-level parsing: numbers, bare strings, quoted strings, pipe-blocks."""

    def test_bare_atom_int(self):
        assert parse_expression("(42)") == [42]

    def test_bare_atom_float(self):
        result = parse_expression("(3.14)")
        assert result == [3.14]
        assert isinstance(result[0], float)

    def test_bare_atom_negative_int(self):
        assert parse_expression("(-7)") == [-7]

    def test_bare_atom_negative_float(self):
        assert parse_expression("(-2.5)") == [-2.5]

    def test_bare_string_is_plain_str_not_quoted(self):
        result = parse_expression("(foo)")
        assert result == ["foo"]
        # Bare atoms must not be confused with quoted strings:
        assert type(result[0]) is str
        assert not isinstance(result[0], QuotedStr)

    def test_quoted_string(self):
        result = parse_expression('("foo")')
        assert result == ["foo"]
        assert isinstance(result[0], QuotedStr)

    def test_quoted_string_with_spaces(self):
        result = parse_expression('("hello world")')
        assert result == ["hello world"]
        assert isinstance(result[0], QuotedStr)

    def test_quoted_string_with_escaped_quote(self):
        result = parse_expression(r'("hello \"world\"")')
        assert result == ['hello "world"']

    def test_quoted_empty_string(self):
        result = parse_expression('("")')
        assert result == [""]
        assert isinstance(result[0], QuotedStr)

    def test_pipe_block_with_spaces(self):
        result = parse_expression("(|hello world|)")
        assert result == ["hello world"]

    def test_scientific_notation_falls_back_to_string(self):
        # '1e3' has no '.', so int('1e3') raises ValueError and the atom is returned as a bare str.
        result = parse_expression("(1e3)")
        assert result == ["1e3"]
        assert type(result[0]) is str


class TestParseStructure:
    """List-level structure: empty, nested, mixed-type."""

    def test_empty_list(self):
        assert parse_expression("()") == []

    def test_single_element(self):
        assert parse_expression("(foo)") == ["foo"]

    def test_multiple_element(self):
        assert parse_expression("(foo bar baz)") == ["foo", "bar", "baz"]

    def test_nested_list(self):
        assert parse_expression("(a (b c (d)) e)") == ["a", ["b", "c", ["d"]], "e"]

    def test_mixed_atom_types_in_one_list(self):
        result = parse_expression('(layer "F.Cu" 0.05)')
        assert result == ["layer", "F.Cu", 0.05]
        assert isinstance(result[1], QuotedStr)
        assert isinstance(result[2], float)


class TestParseWhitespace:
    """Tokenizer absorbs all whitespace variants withoout producing extra atoms."""

    def test_extra_spaces(self):
        assert parse_expression("(   foo    bar   )") == ["foo", "bar"]

    def test_tabs_and_newlines(self):
        assert parse_expression("(foo\n\tbar\r\nbaz)") == ["foo", "bar", "baz"]

    def test_no_whitespace_between_paren_and_atom(self):
        # Parens are token separators on their own, no whitespace required.
        assert parse_expression("(a(b)c)") == ["a", ["b"], "c"]


class TestMalformedInput:
    """Document the parser's current lenient behavior on broken input."""

    def test_missing_opening_paren_raises(self):
        with pytest.raises(AssertionError):
            parse_expression("not a list")

    def test_unclosed_list_returns_partial(self):
        # Lenient: tokens are consumed until EOF, with the partial children come back.
        assert parse_expression("(foo bar") == ["foo", "bar"]

    def test_unclosed_quoted_string_returns_partial(self):
        result = parse_expression('("unclosed')
        assert result == ["unclosed"]
        assert isinstance(result[0], QuotedStr)


class TestRealFixture:
    """Smoke tests against actual .kicad_mod fixtures."""

    def test_minimal_fixture_parses_with_expected_subnodes(self, minimal_node):
        assert minimal_node[0] == "footprint"
        sub_tags = {child[0] for child in minimal_node if isinstance(child, list) and child}
        assert {"version", "generator", "layer", "at"} <= sub_tags

    def test_courtyard_fixture_contains_user_15_lines(self, courtyard_old_node):
        lines = [
            child
            for child in courtyard_old_node
            if isinstance(child, list) and child and child[0] == "fp_line"
        ]
        assert len(lines) == 4
        for line in lines:
            layer_node = next(s for s in line if isinstance(s, list) and s[0] == "layer")
            assert layer_node[1] == "User.15"
