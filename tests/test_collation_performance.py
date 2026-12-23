"""Preserve the legacy collation keys while reusing bounded alphabet plans."""
from __future__ import annotations

import pytest

from picture_capture.lexicon import collation as c


@pytest.mark.parametrize(
    "word,mode,language,order,fold,expected,display",
    [
        ("  Ch·Áll ñ3—ß  ", "spa_traditional", "spa", c.LATIN_ORDER, True,
         (((4, 0), (1, 0), (14, 0), (17, 0), (10000, 51), (22, 0), (22, 0)), "cháll ñ3-ss"), "<ch>a<ll>ñ3ss"),
        ("chchll３字", "custom", "eng", "a b c ch chch l ll ３ 字", True,
         (((5, 0), (7, 0), (8, 0), (9, 0)), "chchll３字"), "<chch><ll>３字"),
        ("Áaá ñ", "custom", "eng", "a á n ñ", False,
         (((2, 0), (1, 0), (2, 0), (4, 0)), "áaá ñ"), "áaáñ"),
        ("Áaá ñ", "custom", "eng", "a n", True,
         (((1, 0), (1, 0), (1, 0), (2, 0)), "áaá ñ"), "aaan"),
        ("A·Ｂ １ ß—字", "unicode", "chi_sim", c.LATIN_ORDER, True,
         (((0, 97), (0, 65346), (0, 65297), (0, 115), (0, 115), (0, 23383)), "aｂ１ss字"), "aｂ１ss字"),
        ("ᄀ·ᅡ", "eng", "eng", c.LATIN_ORDER, True,
         (((20000, 4352), (20000, 4449)), "가"), "가"),
        ("ch", "custom", "eng", "c h ch", True, (((3, 0),), "ch"), "<ch>"),
        ("ch", "custom", "eng", "ch h c", True, (((1, 0),), "ch"), "<ch>"),
        ("a2", "custom", "eng", "2 a", True, (((2, 0), (1, 0)), "a2"), "a2"),
        ("ñ", "auto", "spa", c.LATIN_ORDER, True, (((15, 0),), "ñ"), "ñ"),
        ("é", "unknown", "fra", c.LATIN_ORDER, True, (((5, 0),), "é"), "e"),
        ("", "eng", "eng", c.LATIN_ORDER, True, ((), ""), ""),
    ],
)
def test_legacy_keys(word, mode, language, order, fold, expected, display):
    assert c.collation_key(word, mode, language, order, fold) == expected
    assert c.display_key(word, mode, language, order, fold) == display


@pytest.mark.parametrize("order,message", [("", "不能为空"), ("a A", "重复")])
@pytest.mark.parametrize("name", ["collation_key", "display_key"])
def test_invalid_custom_order_remains_an_error(order, message, name):
    with pytest.raises(ValueError, match=message):
        getattr(c, name)("abc", "custom", "eng", order)


def test_order_plan_reuse_invalidation_and_bounded_retention():
    c._cached_order.cache_clear()
    try:
        assert c.collation_key("ch", "custom", "eng", "c h ch")[0] == ((3, 0),)
        assert c.display_key("ch", "custom", "eng", "c h ch") == "<ch>"
        assert c._cached_order.cache_info().hits == 1
        assert c.collation_key("ch", "custom", "eng", "ch c h")[0] == ((1, 0),)
        for i in range(40):
            c.collation_key("a", "custom", "eng", f"a {i}")
        info = c._cached_order.cache_info()
        assert info.currsize == info.maxsize == 16
        order = "a " + "z" * 5000
        assert c.collation_key("a", "custom", "eng", order)[0] == ((1, 0),)
        assert c.display_key("a", "custom", "eng", order) == "a"
        assert c._cached_order.cache_info() == info
    finally:
        c._cached_order.cache_clear()
