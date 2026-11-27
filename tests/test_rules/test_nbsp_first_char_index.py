"""The nbsp sub-rules look entries up by first character instead of scanning every entry at every
position. The index must never miss an entry the straightforward linear matcher would find, so
this sweeps every locale's word lists against that linear matcher."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from polytypo._engine.locale import _registry, get_locale_data
from polytypo._engine.rules import nbsp
from polytypo._engine.unicode import simple_uppercase

SP = 0x20
NBSP = 0xA0
NNBSP = 0x202F

Pattern = list[int]
Matcher = Callable[[list[int], int, Pattern], bool]

# (locale field, first-character keys, the sub-rule's own matcher)
LISTS: list[tuple[str, Callable[[Pattern], frozenset[int]], Matcher]] = [
    ("afterShortWords", nbsp._first_chars_cased, nbsp._matches_first_char_lenient),
    ("abbreviations", nbsp._first_chars_spacey, nbsp._matches_space_lenient),
    ("beforeUnits", nbsp._first_chars_exact, nbsp._matches_exact),
    ("spacedUnits", nbsp._first_chars_exact, nbsp._matches_exact),
    ("closedUnits", nbsp._first_chars_exact, nbsp._matches_exact),
    ("afterSymbols", nbsp._first_chars_exact, nbsp._matches_exact),
]


def probes(pattern: Pattern) -> list[list[int]]:
    """The entry as written, with a capitalised first character, and with every space replaced by
    each no-break space, each followed by a trailing letter."""
    out = [pattern, [simple_uppercase(pattern[0]), *pattern[1:]]]
    for sub in (NBSP, NNBSP):
        out.append([sub if c == SP else c for c in pattern])
    return [p + tail for p in out for tail in ([], [0x78])]


@pytest.mark.parametrize("locale", _registry()["locales"])
def test_index_never_misses_an_entry_the_linear_scan_finds(locale: str) -> None:
    data = get_locale_data(locale)["nbsp"]
    for field, keys, matches in LISTS:
        patterns = [[ord(c) for c in s] for s in data[field]]
        assert all(patterns), f"{locale}.{field} holds an empty entry"
        index = nbsp._index_by_first(patterns, keys)
        for pattern in patterns:
            for cp in probes(pattern):
                linear = [p for p in patterns if matches(cp, 0, p)]
                indexed = [p for p in index.get(cp[0], ()) if matches(cp, 0, p)]
                assert indexed == linear, f"{locale}.{field}: {pattern} at {cp}"
