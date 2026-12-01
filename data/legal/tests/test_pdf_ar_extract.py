"""Reading an Arabic PDF text layer stored in drawing (visual right-to-left) order."""

import pytest

from pdf_ar_extract import ExtractError, Glyph, check_structure, page_text, visual_lines

HEIGHT = 792.0


def drawn(right_to_left: str, y: float, x: float = 500.0, em: float = 0.5) -> list[Glyph]:
    """Glyphs of one line as drawn: the string lists the glyphs from the right edge leftwards."""
    return [Glyph(x - 6 * i, y, ch, em) for i, ch in enumerate(right_to_left)]


def test_line_is_read_right_to_left_with_numbers_and_brackets_turned_back():
    # «المادة 25 (2)»: drawn from the right as المادة, then 5 2, then the mirrored bracket glyphs
    glyphs = drawn("المادة 52 )2(", 100)
    assert visual_lines(glyphs[::-1], HEIGHT)[0] == ["المادة 25 (2)"]  # stream order does not matter


def test_presentation_forms_become_letters():
    assert visual_lines(drawn("ﻻ ﺗﻜﻮﻥ", 100), HEIGHT)[0] == ["لا تكون"]


def test_a_haraka_stays_with_the_letter_it_follows_in_the_stream():
    glyphs = drawn("يقتض", 100)
    kasra = Glyph(glyphs[-1].x - 3, 100, "ِ", 0.1)  # drawn left of its letter
    assert visual_lines([*glyphs, kasra], HEIGHT)[0] == ["يقتضِ"]


def test_filler_glyphs_are_dropped_and_mismapped_paragraph_digits_are_read():
    glyphs = [Glyph(520, 100, "!", 0.54), *drawn("- نص.", 100, x=514), Glyph(470, 100, "!", 0.22)]
    glyphs += [Glyph(520, 120, '"', 0.54), *drawn("- آخر", 120, x=514)]
    assert visual_lines(glyphs, HEIGHT)[0] == ["1- نص.", "2- آخر"]


def test_a_mismapped_glyph_elsewhere_stops_the_extract():
    with pytest.raises(ExtractError):
        visual_lines(drawn("نص", 100) + [Glyph(400, 100, "!", 0.54)], HEIGHT)


def test_lines_are_grouped_by_baseline_and_ordered_top_down():
    glyphs = drawn("ثانٍ", 140.4) + drawn("أول", 100.2) + drawn("1", 101.0, x=520)
    assert visual_lines(glyphs, HEIGHT)[0] == ["1أول", "ثانٍ"]


def test_footer_with_page_number_and_classification_label_is_dropped():
    glyphs = drawn("نص", 100) + [Glyph(90, 754, "!", 0.3), Glyph(72, 754, "#", 0.5)] + drawn("عام", 754, x=60)
    assert page_text(glyphs, HEIGHT, 3) == "نص"


@pytest.mark.parametrize("glyphs", [
    drawn("نص", 100) + drawn("سري", 754),  # a footer that is not the expected label
    drawn("ن�ص", 100),  # an unrecognised character
])
def test_anything_unexpected_on_a_page_stops_the_extract(glyphs):
    with pytest.raises(ExtractError):
        page_text(glyphs, HEIGHT, 3)


RX = r"^المادة ([^:\n]+):"
GOOD = "المادة الأولى: تعريفات\n1- أ\n2- ب:\nأ- بند\nب- بند\nج- بند\nد- بند\nه- بند\nالمادة الثانية: حكم\nنص.\n3. لا\n"


def test_structure_outline():
    with pytest.raises(ExtractError):  # Article 2 jumps to paragraph 3
        check_structure(GOOD, RX)
    good = GOOD.replace("3. لا", "1. نعم")
    assert check_structure(good, RX) == ["Art. 1: 1 2 أ ب ج د ه", "Art. 2: 1"]


@pytest.mark.parametrize("text", [
    "المادة الأولى: أ\n1- أ\n2- ب:\nأ- بند\nج- بند\n",  # sub-paragraph skipped
    "المادة الأولى: أ\n1- أ\n1- ب\n",  # paragraph repeated
    "المادة الثانية: أ\nنص\n",  # articles do not start at 1
    "المادة الأولى: أ\nنص\nالمادة الثالثة: ب\nنص\n",  # article missing
])
def test_numbering_out_of_sequence_stops_the_extract(text):
    with pytest.raises(ExtractError):
        check_structure(text, RX)
