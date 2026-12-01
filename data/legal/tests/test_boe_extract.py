"""The BOE extract applies each recognised amendment note and refuses anything else."""

import pytest

import boe_extract

DECREE = "بموجب المرسوم الملكي رقم (م/148) وتاريخ 1444/9/5هـ"


def item(heading: str, body: str, *notes: str) -> str:
    popups = "".join(
        f'<div class="article_item_popup"><h3>{heading}:</h3><div class="HTMLContainer"><p><strong>{n}</strong></p>'
        f'</div><a href="#" class="hidden-print"></a></div>' for n in notes)
    changed = " changed-article" if notes else ""
    return (f'<div class="article_item no_alternate{changed}"><h3 class="center">{heading}</h3>'
            f'<div class="HTMLContainer">{body}</div><div class="article_btns">{popups}</div></div>')


PAGE = '<h1 class="system_title">نظام تجريبي</h1>' + "".join([
    item("المادة الأولى", "<p>تعريفات:</p><ol><li>الأول: قديم.</li><li>الثاني: باق.</li></ol>",
         "- صدر المرسوم الملكي رقم (م/148) وتاريخ 1444/9/5هـ، وذلك بتعديل التعريفات الآتية: ( الأول ) "
         "وتكون على النحو الآتي:<br />&quot;1-&nbsp;الأول: جديد&quot;."),
    item("المادة الثانية", "<ol><li>تكون الموافقة كتابية.</li><li>فقرة.</li></ol>",
         f"- إحلال كلمة &quot;صريحة&quot; محل كلمة &quot;كتابية&quot; الواردة في الفقرة (1) من هذه المادة، وذلك {DECREE}"),
    item("المادة الثالثة", "<p>مقدمة قديمة:</p><ol><li>أولى.</li><li>ثانية.</li></ol>",
         f"- عُدلت هذه المادة وذلك {DECREE}، وذلك على النحو الآتي:<br />"
         "أ- تعديل ديباجة المادة، لتكون بالنص الآتي: &quot;مقدمة جديدة:....&quot;<br />"
         "ب- تعديل الفقرة (1)، لتكون بالنص الآتي: &quot;1- أولى معدلة&quot;."),
    item("المادة الرابعة", "<ol><li>أولى.</li><li>ثانية.</li></ol>",
         f"- إضافة فقرة (3) إلى هذه المادة، وذلك {DECREE}، وتكون بالنص الآتي:<br />&quot; 3- ثالثة مضافة&quot;."),
    item("المادة الخامسة", "<p>نص قديم.</p>",
         f"- عُدلت هذه المادة وذلك {DECREE}، لتكون بالنص الآتي:<br />&quot;1- جديدة:<br />"
         "<strong>أ-&nbsp;</strong>بند.<br />2- ثانية.&quot;"),
    item("المادة السادسة", "<ol><li>تلغى.</li></ol>", f"- ألغيت هذه المادة وذلك {DECREE}."),
    item("المادة السابعة", "<ol><li>قديمة:<br />أ- بند</li><li>باقية.</li></ol>",
         f"- عُدلت الفقرة (1) من هذه المادة وذلك {DECREE}، لتكون بالنص الآتي:<br />&quot;1- جديدة&quot;."),
    item("المادة الثامنة", "<p>لم تعدل.</p>"),
])

EXPECTED = """نظام تجريبي
المادة الأولى
تعريفات:
1- الأول: جديد
2- الثاني: باق.
المادة الثانية
1- تكون الموافقة صريحة.
2- فقرة.
المادة الثالثة
مقدمة جديدة:
1- أولى معدلة
2- ثانية.
المادة الرابعة
1- أولى.
2- ثانية.
3- ثالثة مضافة
المادة الخامسة
1- جديدة:
أ- بند.
2- ثانية.
المادة السادسة
ألغيت هذه المادة وذلك بموجب المرسوم الملكي رقم (م/148) وتاريخ 1444/9/5هـ.
المادة السابعة
1- جديدة
2- باقية.
المادة الثامنة
لم تعدل.
"""


def test_every_recognised_amendment_form_is_applied():
    text, articles, decrees = boe_extract.consolidate(PAGE)
    assert text == EXPECTED
    assert decrees == [("م/148", "1444/9/5")]
    assert [a.number for a in articles] == list(range(1, 9))
    assert articles[2].applied == ["introduction replaced; paragraph (1) replaced"]
    assert articles[7].applied == []


@pytest.mark.parametrize("note", [
    f"- عُدلت المادة بطريقة أخرى {DECREE}.",  # unknown form
    f"- عُدلت الفقرة (5) من هذه المادة وذلك {DECREE}، لتكون بالنص الآتي:<br />&quot;5- لا توجد&quot;.",  # no (5)
    f"- إحلال كلمة &quot;أ&quot; محل كلمة &quot;غير موجودة&quot; الواردة في الفقرة (1) من هذه المادة، وذلك {DECREE}",
])
def test_an_amendment_that_cannot_be_applied_stops_the_extract(note):
    page = item("المادة الأولى", "<ol><li>نص.</li></ol>", note)
    with pytest.raises(boe_extract.AmendmentError):
        boe_extract.consolidate(page)


def test_articles_must_be_numbered_in_order():
    page = item("المادة الأولى", "<p>أ</p>") + item("المادة الثالثة", "<p>ب</p>")
    with pytest.raises(boe_extract.AmendmentError):
        boe_extract.consolidate(page)
