"""spec/rules/quotes.md guard-level cases not already exercised by conformance fixtures."""

from __future__ import annotations

import polytypo


def test_straight_double_quotes_pair_and_convert() -> None:
    assert polytypo.transform('"a" and "b"', locale="en-US") == "“a” and “b”"


def test_rock_n_roll_apostrophes_are_not_mistaken_for_quotation_marks() -> None:
    # quotes.md's listed-elision veto: 'n' here is an elision idiom (apostrophe's territory),
    # not a pair of single quotation marks.
    assert polytypo.transform("rock 'n' roll", locale="en-US") == "rock ’n’ roll"


def test_unbalanced_mark_is_left_alone() -> None:
    out = polytypo.transform('He said "hello', locale="en-US")
    assert out == 'He said "hello'


class TestInvertedMarksOpen:
    """quotes.md 3.1 (spec 1.33.0): U+00BF and U+00A1 are OPENISH, so a quotation may open
    directly behind them."""

    def test_spanish_question_and_exclamation(self) -> None:
        assert polytypo.transform('¿"Sí"?', locale="es") == "¿«Sí»?"
        assert polytypo.transform('¡"Hola"!', locale="es") == "¡«Hola»!"

    def test_holds_in_every_locale(self) -> None:
        assert polytypo.transform('¡"Hola"!', locale="en-US") == "¡“Hola”!"


class TestQuotedLoneMark:
    """quotes.md 3.2 (spec 1.33.0): `'"'` is a mention of a character, not a quotation, and does
    not flip the pairing of unrelated pairs."""

    def test_leaves_the_shape_as_typed_and_pairs_the_rest(self) -> None:
        assert polytypo.transform("Press '\"' for a quote and 'x' for exit.", locale="en-US") == (
            "Press '\"' for a quote and “x” for exit."
        )

    def test_does_not_disturb_an_earlier_pair(self) -> None:
        for locale in ("en-US", "en-GB", "de-DE"):
            out = polytypo.transform("'he' '\"'", locale=locale)
            assert out.endswith(" '\"'"), (locale, out)
            assert polytypo.transform(out, locale=locale) == out

    def test_other_identity_order(self) -> None:
        out = polytypo.transform('"\'" and "x"', locale="en-US")
        assert out.startswith('"\'"')
