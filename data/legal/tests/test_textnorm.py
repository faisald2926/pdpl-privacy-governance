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


def test_locate_article_paragraph_and_letter():
    text = "Article 1\n1- Alpha\na) one\nb) two\n2- Beta\nArticle 2\nGamma\n"
    rx = r"^Article (\d+)\s*$"
    assert "b) two" in textnorm.locate(text, rx, 1, ["1", "b"])
    assert textnorm.locate(text, rx, 1, ["2"]).startswith("2- Beta")
    assert textnorm.locate(text, rx, 1, ["3"]) is None
    assert textnorm.locate(text, rx, 3, []) is None
    assert "Gamma" in textnorm.locate(text, rx, 2, [])
