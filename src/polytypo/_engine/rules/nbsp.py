"""spec/rules/nbsp.md -- order 70 (last), default on. Ten independent sub-rules (N1-N10),
first-claim-wins by sub-rule order, each computed against the ORIGINAL code-point array (not a
partially-edited one) and merged afterward -- matching the spec's "keyed by the index" framing."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from polytypo._engine.edits import Edit
from polytypo._engine.registry import RuleContext
from polytypo._engine.sentinels import LINE_MARKER, MARKER, NONE
from polytypo._engine.unicode import is_letter, is_upper, simple_uppercase
from polytypo.errors import POLYTYPO_MALFORMED_LOCALE_DATA, PolytypoError

RULE_ID = "nbsp"

SP = 0x20
NBSP = 0xA0
NNBSP = 0x202F
SEMICOLON = 0x3B
AMPERSAND = 0x26
HASH = 0x23
# The longest HTML named reference is 31 code points ("CounterClockwiseContourIntegral").
MAX_CHARACTER_REFERENCE_NAME = 32
NOBREAK = frozenset({NBSP, NNBSP})
OTHER_SPACE = frozenset(
    {
        0x2000,
        0x2001,
        0x2002,
        0x2003,
        0x2004,
        0x2005,
        0x2006,
        0x2007,
        0x2008,
        0x2009,
        0x200A,
        0x205F,
        0x3000,
    }
)
# Includes LINE_MARKER: a member of BREAK for every rule everywhere (modes.md 3.2). As of spec
# 1.2.0 the inline MARKER is a member of nbsp's own CLOSEISH (read only by N1/N2's right-context
# guard) and NOT of its OPENISH (nbsp.md 3.1, 7 item 12; modes.md 3.3) -- see _openish_closeish.
BREAK = frozenset({0x0A, 0x0D, 0x0B, 0x0C, 0x85, 0x2028, 0x2029, LINE_MARKER})
SPACELIKE = frozenset({SP, 0x09}) | NOBREAK | OTHER_SPACE | BREAK
DIGIT = frozenset(range(0x30, 0x3A))
DOT = 0x2E
SENTENCE_DASH = frozenset({0x2013, 0x2014})
DASHISH = frozenset({0x2D, 0x2011, 0x2013, 0x2014})

_T = TypeVar("_T")


def _at(cp: list[int], i: int) -> int:
    if i < 0 or i >= len(cp):
        return NONE
    return cp[i]


def _is_alnum(v: int) -> bool:
    return v != NONE and (is_letter(v) or v in DIGIT)


def _openish_closeish(locale_data: dict[str, Any]) -> tuple[frozenset[int], frozenset[int]]:
    quotes = locale_data["quotes"]
    openish = {0x28, 0x5B, 0x7B}
    closeish = {MARKER, 0x29, 0x5D, 0x7D}
    for pair in (quotes["primary"], quotes["secondary"]):
        openish.add(ord(pair["open"]))
        closeish.add(ord(pair["close"]))
    return frozenset(openish), frozenset(closeish)


def scan(cp: list[int], locale_data: dict[str, Any], ctx: RuleContext) -> list[Edit]:
    nbsp_data = locale_data["nbsp"]
    before_punct = {ord(c) for c in nbsp_data["beforePunctuation"]}
    narrow_before_punct = {ord(c) for c in nbsp_data["narrowBeforePunctuation"]}
    if before_punct & narrow_before_punct:
        raise PolytypoError(
            POLYTYPO_MALFORMED_LOCALE_DATA,
            "nbsp.beforePunctuation and nbsp.narrowBeforePunctuation must be disjoint",
        )
    openish, closeish = _openish_closeish(locale_data)

    sub_rule_edits = [
        _n1_before_punctuation(cp, before_punct, narrow_before_punct, openish, closeish),
        _n2_narrow_before_punctuation(
            cp, before_punct, narrow_before_punct, openish, closeish, ctx["narrow_target"]
        ),
        _n3_after_short_words(cp, nbsp_data["afterShortWords"], openish),
        _n4_abbreviations(cp, nbsp_data["abbreviations"]),
        _n5_units(
            cp,
            nbsp_data["beforeUnits"],
            nbsp_data["spacedUnits"],
            nbsp_data["closedUnits"],
            openish,
        ),
        _n6_after_symbols(cp, nbsp_data["afterSymbols"]),
        _n7_initial_binding(cp, nbsp_data["initialBinding"], openish),
        _n8_quotes_inner_space(cp, locale_data["quotes"], ctx["narrow_target"]),
        _n9_before_number(cp, nbsp_data["beforeNumber"], openish),
        _n10_before_word(cp, nbsp_data["beforeWord"], openish, nbsp_data["initialBinding"]),
    ]

    claimed: set[int] = set()
    result: list[Edit] = []
    for edits in sub_rule_edits:
        for edit in edits:
            if edit.start in claimed:
                continue
            claimed.add(edit.start)
            result.append(edit)
    result.sort(key=lambda e: e.start)
    return result


# ---------------------------------------------------------------- N1 / N2


def _ends_character_reference(cp: list[int], i: int) -> bool:
    """nbsp.md 3.3 step 4: do the code points left of this ";" have the shape of a character
    reference? A bounded left walk over ASCII alphanumerics, optionally one "#", then "&". Shape,
    not the HTML named-reference table -- declining on "&notaname;" costs nothing, and no runtime
    carries thousands of entries for it. The bound is the longest named reference (31) plus one.
    """
    j = i - 1
    while j >= 0 and _is_ascii_alphanumeric(cp[j]):
        j -= 1
    length = i - 1 - j
    if length < 1 or length > MAX_CHARACTER_REFERENCE_NAME:
        return False
    if j >= 0 and cp[j] == HASH:
        j -= 1
    return j >= 0 and cp[j] == AMPERSAND


def _is_ascii_alphanumeric(c: int) -> bool:
    return 0x30 <= c <= 0x39 or 0x41 <= c <= 0x5A or 0x61 <= c <= 0x7A


def _before_punctuation_common(
    cp: list[int],
    target_set: set[int],
    other_set: set[int],
    openish: frozenset[int],
    closeish: frozenset[int],
    already_correct: int,
    convert_from: frozenset[int],
    insert_target: int,
) -> list[Edit]:
    n = len(cp)
    edits: list[Edit] = []
    for i in range(n):
        if cp[i] not in target_set:
            continue
        # Run guard.
        prev = _at(cp, i - 1)
        if prev in target_set or prev in other_set:
            continue
        # Right-context guard. nbsp.md's own CLOSEISH (brackets + locale close glyphs + MARKER),
        # NOT quotes.md's broader CLOSEISH -- the two documents define the class name differently.
        after = _at(cp, i + 1)
        if (
            after != NONE
            and after not in SPACELIKE
            and after not in closeish
            and after != 0x2026
            and after not in target_set
            and after not in other_set
        ):
            continue
        # Quote-glyph guard.
        if (prev in SPACELIKE and _at(cp, i - 2) in openish) or prev in openish:
            continue
        # Character-reference guard (nbsp.md 3.3 step 4, spec 1.3.0). text mode has no markup
        # concept, so a locale listing ";" used to insert before the ";" that *ends* a reference
        # and `Bonjour&#160;: oui` stopped being what it was.
        if cp[i] == SEMICOLON and _ends_character_reference(cp, i):
            continue
        left = prev
        if left == already_correct:
            continue  # already correct
        if left == SP or left in convert_from:
            edits.append(Edit(i - 1, i, [insert_target], RULE_ID))
        elif left in OTHER_SPACE or left == NONE or left in BREAK or left == 0x09:
            continue
        else:
            edits.append(Edit(i, i, [insert_target], RULE_ID))
    return edits


def _n1_before_punctuation(
    cp: list[int],
    before_punct: set[int],
    narrow_before_punct: set[int],
    openish: frozenset[int],
    closeish: frozenset[int],
) -> list[Edit]:
    return _before_punctuation_common(
        cp, before_punct, narrow_before_punct, openish, closeish, NBSP, frozenset({SP, NNBSP}), NBSP
    )


def _n2_narrow_before_punctuation(
    cp: list[int],
    before_punct: set[int],
    narrow_before_punct: set[int],
    openish: frozenset[int],
    closeish: frozenset[int],
    narrow_target: int,
) -> list[Edit]:
    """nbsp.md 3.4 with NARROW-TARGET (3.1a) in place of U+202F: the already-correct state, the
    conversion target and the insertion all move together. `other` is the NOBREAK member that is
    not the target, which is what the sub-rule converts -- with the substitution on, N2 and N1
    want the same character, never different ones."""
    other = NNBSP if narrow_target == NBSP else NBSP
    return _before_punctuation_common(
        cp,
        narrow_before_punct,
        before_punct,
        openish,
        closeish,
        narrow_target,
        frozenset({SP, other}),
        narrow_target,
    )


# ---------------------------------------------------------------- N3


def _n3_after_short_words(cp: list[int], words: list[str], openish: frozenset[int]) -> list[Edit]:
    patterns = [[ord(c) for c in w] for w in words]
    by_first = _index_by_first(patterns, _first_chars_cased)
    n = len(cp)
    edits: list[Edit] = []
    a = 0
    while a < n:
        best: list[int] | None = None
        for pat in by_first.get(cp[a], ()):
            if _matches_first_char_lenient(cp, a, pat) and (best is None or len(pat) > len(best)):
                best = pat
        if best is None:
            a += 1
            continue
        k = len(best)
        left = _at(cp, a - 1)
        if not (left == NONE or left in SPACELIKE or left in openish or left in SENTENCE_DASH):
            a += 1
            continue
        right = _at(cp, a + k)
        if right == NONE or right not in (SP, NBSP):
            a += 1
            continue
        following = _at(cp, a + k + 1)
        if following == NONE or not (_is_alnum(following) or following in openish):
            a += 1
            continue
        if right == NBSP:
            pass  # already correct, claims nothing further but position is "seen"
        else:
            edits.append(Edit(a + k, a + k + 1, [NBSP], RULE_ID))
        a += k
    return edits


def _first_chars_exact(pat: list[int]) -> frozenset[int]:
    return frozenset({pat[0]})


def _first_chars_cased(pat: list[int]) -> frozenset[int]:
    return frozenset({pat[0], simple_uppercase(pat[0])})


def _first_chars_spacey(pat: list[int]) -> frozenset[int]:
    return frozenset({SP}) | NOBREAK if pat[0] == SP else frozenset({pat[0]})


def _index_by_first(
    items: list[_T], first_chars: Callable[[_T], frozenset[int]]
) -> dict[int, list[_T]]:
    """Buckets items by every code point their first character can match, keeping the list order
    inside a bucket so the first of the longest matches still wins."""
    index: dict[int, list[_T]] = {}
    for item in items:
        for c in first_chars(item):
            index.setdefault(c, []).append(item)
    return index


def _matches_first_char_lenient(cp: list[int], a: int, pattern: list[int]) -> bool:
    n = len(cp)
    for j, w in enumerate(pattern):
        idx = a + j
        if idx >= n:
            return False
        c = cp[idx]
        if j == 0:
            if c != w and c != simple_uppercase(w):
                return False
        else:
            if c != w:
                return False
    return True


# ---------------------------------------------------------------- N4


def _n4_abbreviations(cp: list[int], abbreviations: list[str]) -> list[Edit]:
    patterns = [[ord(c) for c in s] for s in abbreviations]
    by_first = _index_by_first(patterns, _first_chars_spacey)
    n = len(cp)
    edits: list[Edit] = []
    a = 0
    while a < n:
        best: list[int] | None = None
        for pat in by_first.get(cp[a], ()):
            if _matches_space_lenient(cp, a, pat) and (best is None or len(pat) > len(best)):
                best = pat
        if best is None:
            a += 1
            continue
        k = len(best)
        if _is_alnum(_at(cp, a - 1)) or _is_alnum(_at(cp, a + k)):
            a += 1
            continue
        for j, w in enumerate(best):
            if w == SP and cp[a + j] != NBSP:
                edits.append(Edit(a + j, a + j + 1, [NBSP], RULE_ID))
        a += k
    return edits


def _matches_space_lenient(cp: list[int], a: int, pattern: list[int]) -> bool:
    n = len(cp)
    for j, w in enumerate(pattern):
        idx = a + j
        if idx >= n:
            return False
        c = cp[idx]
        if w == SP:
            if c != SP and c not in NOBREAK:
                return False
        else:
            if c != w:
                return False
    return True


# ---------------------------------------------------------------- N5


_NUMBER_PREFIXES = frozenset({0x2B, 0xB1, 0xD7, 0x2212, 0x7E, 0x2248, 0x3C, 0x3E, 0x2060})
HYPHEN_MINUS = 0x2D
NON_BREAKING_HYPHEN = 0x2011
LOW_LINE = 0x5F
COMMA = 0x2C
WORD_JOINER = 0x2060
# dashes.md 3.1 DASH and INERT-DASH.
_ANY_DASH = frozenset(
    {0x2D, 0x2010, 0x2013, 0x2014, 0x2212, 0xAD, 0x2011, 0x2012, 0x2015, 0xFE58, 0xFE63, 0xFF0D}
)


def _is_closed_symbol(c: int) -> bool:
    """ranges.md 3.2a CLOSED-SYMBOL, mirrored (this rule does not depend on `ranges`)."""
    return (
        c == 0x24 or 0xA2 <= c <= 0xA5 or 0x20A0 <= c <= 0x20CF or c in (0x25, 0x2030, 0x2031, 0xB0)
    )


def _nearest_beyond(cp: list[int], start: int, step: int) -> int:
    """nbsp.md 3.7 step 5.3: first code point past a run of non-break spaces and U+2060."""
    i = start
    while 0 <= i < len(cp):
        c = cp[i]
        if c == WORD_JOINER or (c in SPACELIKE and c not in BREAK):
            i += step
            continue
        return c
    return NONE


def _number_start(cp: list[int], end: int) -> int:
    """nbsp.md 3.7 step 5.1: number start, extended over decimal/thousands separators."""
    b = end
    while b - 1 >= 0 and cp[b - 1] in DIGIT:
        b -= 1
    while _at(cp, b - 1) in (COMMA, DOT) and _at(cp, b - 2) in DIGIT:
        b -= 2
        while b - 1 >= 0 and cp[b - 1] in DIGIT:
            b -= 1
    return b


def _number_start_is_clean(cp: list[int], openish: frozenset[int], b: int) -> bool:
    c = _at(cp, b - 1)
    if c == NONE or c in SPACELIKE or c in openish or c in SENTENCE_DASH:
        return True
    if c in _NUMBER_PREFIXES:
        return True
    if c != HYPHEN_MINUS:
        return False
    before = _at(cp, b - 2)
    return before == NONE or before in SPACELIKE or before in openish


NOBREAK_OR_SP = frozenset({SP, NBSP, NNBSP})
_MUL_LETTERS = frozenset({0x78, 0x58, 0x445, 0x425})


def _is_right_operand_of_multiplication(cp: list[int], b: int) -> bool:
    """nbsp.md 3.7 step 5.5: `DIGIT [space] MUL-LETTER [space]` immediately before `b`."""
    i = b - 1
    if _at(cp, i) in NOBREAK_OR_SP:
        i -= 1
    if _at(cp, i) not in _MUL_LETTERS:
        return False
    i -= 1
    if _at(cp, i) in NOBREAK_OR_SP:
        i -= 1
    return _at(cp, i) in DIGIT


def _n5_units(
    cp: list[int],
    before_units: list[str],
    spaced_units: list[str],
    closed_units: list[str],
    openish: frozenset[int],
) -> list[Edit]:
    """nbsp.md 3.7. `beforeUnits` converts, `spacedUnits` converts and inserts, `closedUnits`
    deletes; the longest entry across the three lists wins at each index."""
    entries: list[tuple[list[int], str]] = []
    for names, kind in (
        (before_units, "before"),
        (spaced_units, "spaced"),
        (closed_units, "closed"),
    ):
        for u in names:
            entries.append(([ord(c) for c in u], kind))
    if not entries:
        return []
    entries.sort(key=lambda e: -len(e[0]))  # stable: longest first
    n = len(cp)
    edits: list[Edit] = []
    by_first = _index_by_first(entries, lambda e: _first_chars_exact(e[0]))
    for a in range(n):
        match: tuple[list[int], str] | None = None
        bucket = by_first.get(cp[a])
        if bucket is None:
            continue
        for entry in bucket:
            if _matches_exact(cp, a, entry[0]):
                match = entry
                break
        if match is None:
            continue
        w, kind = match
        k = len(w)
        if _is_alnum(_at(cp, a + k)):
            continue
        left = _at(cp, a - 1)

        if kind == "before":
            if left != SP or _at(cp, a - 2) not in DIGIT:
                continue
            b = a - 2
            while b - 1 >= 0 and cp[b - 1] in DIGIT:
                b -= 1
            if is_letter(_at(cp, b - 1)):
                continue
            edits.append(Edit(a - 1, a, [NBSP], RULE_ID))
            continue

        is_closed = kind == "closed"
        is_separated = left in (SP, NBSP) or (is_closed and left == NNBSP)
        is_touching = left in DIGIT
        if not is_separated and not (is_touching and not is_closed):
            continue
        if not is_closed and left == NBSP:
            continue
        end = a - 2 if is_separated else a - 1
        if _at(cp, end) not in DIGIT:
            continue
        b = end
        while b - 1 >= 0 and cp[b - 1] in DIGIT:
            b -= 1
        if is_letter(_at(cp, b - 1)):
            continue

        if not is_closed and is_separated:
            if left == SP:
                edits.append(Edit(a - 1, a, [NBSP], RULE_ID))
            continue
        start = _number_start(cp, end)
        if not _number_start_is_clean(cp, openish, start):
            continue
        if _is_closed_symbol(w[0]) and (
            _nearest_beyond(cp, start - 1, -1) in _ANY_DASH
            or _nearest_beyond(cp, a + k, 1) in _ANY_DASH
        ):
            continue
        if not is_closed and _is_right_operand_of_multiplication(cp, start):
            continue
        nxt = _at(cp, a + k)
        if nxt in (HYPHEN_MINUS, NON_BREAKING_HYPHEN, LOW_LINE):
            continue
        if nxt == DOT and _is_alnum(_at(cp, a + k + 1)):
            continue
        if is_closed:
            if nxt == SP and _at(cp, a + k + 1) in DIGIT:
                continue
            edits.append(Edit(a - 1, a, [], RULE_ID))
        else:
            edits.append(Edit(a, a, [NBSP], RULE_ID))
    return edits


def _matches_exact(cp: list[int], a: int, pattern: list[int]) -> bool:
    n = len(cp)
    if a + len(pattern) > n:
        return False
    return cp[a : a + len(pattern)] == pattern


# ---------------------------------------------------------------- N6


def _n6_after_symbols(cp: list[int], symbols: list[str]) -> list[Edit]:
    patterns = [[ord(c) for c in s] for s in symbols]
    by_first = _index_by_first(patterns, _first_chars_exact)
    n = len(cp)
    edits: list[Edit] = []
    a = 0
    while a < n:
        best: list[int] | None = None
        for pat in by_first.get(cp[a], ()):
            if _matches_exact(cp, a, pat) and (best is None or len(pat) > len(best)):
                best = pat
        if best is None:
            a += 1
            continue
        k = len(best)
        if _is_alnum(_at(cp, a - 1)):
            a += 1
            continue
        right = _at(cp, a + k)
        if right not in (SP, NBSP):
            a += 1
            continue
        if _at(cp, a + k + 1) not in DIGIT:
            a += 1
            continue
        if right != NBSP:
            edits.append(Edit(a + k, a + k + 1, [NBSP], RULE_ID))
        a += k
    return edits


# ---------------------------------------------------------------- N7


def _is_initial(cp: list[int], p: int, openish: frozenset[int]) -> bool:
    v = _at(cp, p)
    if v == NONE or not is_upper(v):
        return False
    if _at(cp, p + 1) != DOT:
        return False
    left = _at(cp, p - 1)
    return left == NONE or left in SPACELIKE or left in openish


def _n7_initial_binding(cp: list[int], mode: str, openish: frozenset[int]) -> list[Edit]:
    if mode == "none":
        return []
    n = len(cp)
    edits: list[Edit] = []
    for q in range(n):
        if cp[q] not in (SP, NBSP):
            continue
        # C1: initial on the left.
        if cp[q] in (SP, NBSP) and _at(cp, q - 1) == DOT:
            p = q - 2
            if _is_initial(cp, p, openish):
                right = _at(cp, q + 1)
                # C1-a guard: lower-case abbreviation tail.
                if right != NONE and is_upper(right) and not _c1a_blocks(cp, p):
                    between_initials = _is_initial(cp, q + 1, openish)
                    eligible = between_initials or (
                        mode == "single" or (mode == "chain" and _chain_confirmed(cp, p, openish))
                    )
                    if eligible:
                        if cp[q] != NBSP:
                            edits.append(Edit(q, q + 1, [NBSP], RULE_ID))
                        continue
        # C2: two initials on the right.
        left = _at(cp, q - 1)
        c2 = (
            left != NONE
            and is_letter(left)
            and _is_initial(cp, q + 1, openish)
            and _at(cp, q + 3) in (SP, NBSP)
            and _is_initial(cp, q + 4, openish)
        )
        if c2 and cp[q] != NBSP:
            edits.append(Edit(q, q + 1, [NBSP], RULE_ID))
    return edits


def _c1a_blocks(cp: list[int], p: int) -> bool:
    left1 = _at(cp, p - 1)
    if left1 not in SPACELIKE:
        return False
    if _at(cp, p - 2) != DOT:
        return False
    letter = _at(cp, p - 3)
    return letter != NONE and is_letter(letter) and not is_upper(letter)


def _chain_confirmed(cp: list[int], p: int, openish: frozenset[int]) -> bool:
    left = _at(cp, p - 1)
    if left not in (SP, NBSP):
        return False
    if _at(cp, p - 2) != DOT:
        return False
    return _is_initial(cp, p - 3, openish)


# ---------------------------------------------------------------- N8


def _n8_quotes_inner_space(
    cp: list[int], quotes_data: dict[str, Any], narrow_target: int
) -> list[Edit]:
    edits: list[Edit] = []
    n = len(cp)
    for pair_key in ("primary", "secondary"):
        pair = quotes_data[pair_key]
        inner = pair["innerSpace"]
        if inner == "none":
            continue
        target = NBSP if inner == "nbsp" else narrow_target
        open_glyph = ord(pair["open"])
        close_glyph = ord(pair["close"])
        if open_glyph == close_glyph:
            continue

        for o in range(n):
            if cp[o] != open_glyph:
                continue
            nxt = _at(cp, o + 1)
            if nxt == target:
                continue
            elif nxt == SP or nxt in NOBREAK:
                edits.append(Edit(o + 1, o + 2, [target], RULE_ID))
            elif nxt == NONE or nxt in BREAK:
                continue
            else:
                edits.append(Edit(o + 1, o + 1, [target], RULE_ID))

        for c in range(n):
            if cp[c] != close_glyph:
                continue
            prev = _at(cp, c - 1)
            if prev == target:
                continue
            elif prev == SP or prev in NOBREAK:
                edits.append(Edit(c - 1, c, [target], RULE_ID))
            elif prev == NONE or prev in BREAK:
                continue
            else:
                edits.append(Edit(c, c, [target], RULE_ID))
    return edits


# ---------------------------------------------------------------- N9


def _n9_before_number(cp: list[int], entries: list[str], openish: frozenset[int]) -> list[Edit]:
    patterns = [[ord(c) for c in s] for s in entries]
    n = len(cp)
    edits: list[Edit] = []
    a = 0
    while a < n:
        best: list[int] | None = None
        for pat in patterns:
            if _matches_exact(cp, a, pat) and (best is None or len(pat) > len(best)):
                best = pat
        if best is None:
            a += 1
            continue
        k = len(best)
        left = _at(cp, a - 1)
        if not (left == NONE or left in SPACELIKE or left in openish or left in SENTENCE_DASH):
            a += 1
            continue
        sep = _at(cp, a + k)
        if sep not in (SP, NBSP):
            a += 1
            continue
        if _at(cp, a + k + 1) in SPACELIKE:
            a += 1
            continue
        if _at(cp, a + k + 1) not in DIGIT:
            a += 1
            continue
        if sep != NBSP:
            edits.append(Edit(a + k, a + k + 1, [NBSP], RULE_ID))
        a += k
    return edits


# ---------------------------------------------------------------- N10


def _n10_before_word(
    cp: list[int], entries: list[str], openish: frozenset[int], initial_binding: str
) -> list[Edit]:
    patterns = [[ord(c) for c in s] for s in entries]
    n = len(cp)
    edits: list[Edit] = []
    a = 0
    while a < n:
        best: list[int] | None = None
        for pat in patterns:
            if _matches_exact(cp, a, pat) and (best is None or len(pat) > len(best)):
                best = pat
        if best is None:
            a += 1
            continue
        k = len(best)
        left = _at(cp, a - 1)
        if not (left == NONE or left in SPACELIKE or left in openish or left in SENTENCE_DASH):
            a += 1
            continue
        sep = _at(cp, a + k)
        if sep not in (SP, NBSP):
            a += 1
            continue
        if _at(cp, a + k + 1) in SPACELIKE:
            a += 1
            continue
        # G-D: initial-collision guard.
        if initial_binding != "none" and k == 2 and is_upper(best[0]) and best[1] == DOT:
            a += 1
            continue
        following = _at(cp, a + k + 1)
        if following == NONE or not is_letter(following):
            a += 1
            continue
        # G-B: line-boundary guard.
        if sep in BREAK:
            a += 1
            continue
        if sep != NBSP:
            edits.append(Edit(a + k, a + k + 1, [NBSP], RULE_ID))
        a += k
    return edits
