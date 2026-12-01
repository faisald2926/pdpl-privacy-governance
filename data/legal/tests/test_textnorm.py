import pytest

import textnorm


def test_whitespace_and_line_breaks_are_normalised():
    assert textnorm.quote_in_text("shall use a privacy policy", "shall use a \n  privacy\tpolicy")


def test_curly_quotes_match_straight_quotes():
    assert textnorm.quote_in_text("the Controller's purposes", "the Controller’s purposes")


def test_line_end_hyphenation_with_and_without_hyphen():
    assert textnorm.quote_in_text("awareness-raising materials", "awareness-\nraising materials")
    assert textnorm.quote_in_text("hyphenation rule", "hyphen-\nation rule")


def test_nothing_else_is_normalised():
    assert not textnorm.quote_in_text("The controller shall", "The Controller shall")  # case
    assert not textnorm.quote_in_text("Controller shall,", "Controller shall")  # punctuation
    assert not textnorm.quote_in_text("must destroy", "shall destroy")  # wording


def test_page_markers_are_split(tmp_path):
    extract = tmp_path / "x.txt"
    extract.write_text("\n=== page 1 ===\nA first\n\n=== page 2 ===\nsecond page\n", encoding="utf-8")
    text, origin = textnorm.load_source_text({"text_extract": "x.txt", "page_range": [2, 2]}, tmp_path)
    assert origin == "extract" and "second page" in text and "first" not in text


@pytest.mark.parametrize(("words", "number"), [
    ("الأولى", 1), ("العاشرة", 10), ("الحادية عشرة", 11), ("الثانية عشرة", 12), ("التاسعة عشرة", 19),
    ("العشرون", 20), ("الحادية والعشرون", 21), ("الثانية والثلاثون", 32), ("الثالثة والأربعون", 43),
    ("(الثالثة والأربعين)", 43), ("الخامسة والثلاثين", 35), ("الأول", 1), ("الحادي عشر", 11),
    ("الثامنة عشرة", 18), ("التاسعة والعشرون", 29),
])
def test_arabic_ordinal_headings(words, number):
    assert textnorm.arabic_ordinal(words) == number
    assert textnorm.article_number(words) == number


@pytest.mark.parametrize("words", ["", "الحادية", "الأولى عشرة", "من النظام", "(الخامسة) من النظام", "العاشرة والعشرون"])
def test_text_that_is_not_an_ordinal(words):
    assert textnorm.arabic_ordinal(words) is None


def test_citation_letters_map_to_abjad_letters():
    assert [textnorm.arabic_letter(x) for x in "abcdefghij"] == ["أ", "ب", "ج", "د", "هـ", "و", "ز", "ح", "ط", "ي"]
    assert textnorm.arabic_letter("C") == "ج"


ARABIC = """نظام تجريبي
المادة الأولى
لغرض تطبيق هذا النظام:
1- أ
2- ب
المادة الثانية
المادة (الأولى) من النظام تحدد التعريفات.
المادة الحادية والثلاثون
على جهة التحكم ما يأتي:
1- الفقرة الأولى
أ- البند أ
ب- البند ب
ج- البند ج
د- البند د
هـ- البند هـ
و- البند و
2- الفقرة الثانية
١١- بأرقام هندية
"""
AR_RX = r"^المادة (.+?)\s*$"


def test_locate_in_arabic_text_by_ordinal_heading_paragraph_and_abjad_letter():
    assert "1- أ" in textnorm.locate(ARABIC, AR_RX, 1, [], arabic=True)
    assert "تحدد" in textnorm.locate(ARABIC, AR_RX, 2, [], arabic=True)  # a body line is not a heading
    assert textnorm.locate(ARABIC, AR_RX, 31, ["1", "c"], arabic=True).startswith("ج- البند ج")
    assert textnorm.locate(ARABIC, AR_RX, 31, ["1", "e"], arabic=True).startswith("هـ- البند هـ")
    f = textnorm.locate(ARABIC, AR_RX, 31, ["1", "f"], arabic=True)
    assert f.startswith("و- البند و") and "الفقرة الثانية" not in f
    d = textnorm.locate(ARABIC, AR_RX, 31, ["1", "d"], arabic=True)
    assert "البند د" in d and "البند هـ" not in d
    assert "الفقرة الثانية" in textnorm.locate(ARABIC, AR_RX, 31, ["2"], arabic=True)
    assert textnorm.locate(ARABIC, AR_RX, 31, ["1", "g"], arabic=True) is None
    assert textnorm.locate(ARABIC, AR_RX, 31, ["3"], arabic=True) is None
    assert textnorm.locate(ARABIC, AR_RX, 3, [], arabic=True) is None


def test_paragraph_numbers_follow_the_run_of_numbered_lines():
    assert textnorm.paragraph_numbers("Intro\n1- a\n2- b\n5) and (6) of Article (15)\n3- c\n") == [1, 2, 3]
    assert textnorm.paragraph_numbers("١- أ\n٢- ب\n") == [1, 2]


def test_text_hash_ignores_layout_not_wording():
    assert textnorm.sha256_text("المادة الأولى\n1-  نص") == textnorm.sha256_text("المادة الأولى 1- نص\n")
    assert textnorm.sha256_text("موافقة صريحة") != textnorm.sha256_text("موافقة كتابية")


def test_locate_article_paragraph_and_letter():
    text = "Article 1\n1- Alpha\na) one\nb) two\n2- Beta\nArticle 2\nGamma\n"
    rx = r"^Article (\d+)\s*$"
    assert "b) two" in textnorm.locate(text, rx, 1, ["1", "b"])
    assert textnorm.locate(text, rx, 1, ["2"]).startswith("2- Beta")
    assert textnorm.locate(text, rx, 1, ["3"]) is None
    assert textnorm.locate(text, rx, 3, []) is None
    assert "Gamma" in textnorm.locate(text, rx, 2, [])
