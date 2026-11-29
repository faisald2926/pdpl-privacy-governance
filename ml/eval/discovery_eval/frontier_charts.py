"""SVG charts of the frontier reference (docs/images/frontier-*.svg), from the committed results.

Plain SVG, no plotting library: Arabic labels render with the viewer's fonts (no reshaping
step), light and dark come from `prefers-color-scheme`, and every mark carries a `<title>`
(the value and its interval) for hover. Two series at most per chart, in the two first slots
of the validated reference palette, each also told apart by marker shape (circle / diamond).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from html import escape
from pathlib import Path
from typing import Any

from discovery_eval.frontier import FRONTIER_MODEL, REPO, RESULTS_DIR

IMAGES = REPO / "docs" / "images"
RISK_RESULTS = (
    REPO
    / "backend"
    / "app"
    / "modules"
    / "risk"
    / "eval_results"
    / "frontier"
    / "risk_extract_facts.json"
)
FONT = "system-ui, 'Segoe UI', 'Noto Sans Arabic', 'Noto Sans', Arial, sans-serif"
# Reference palette (dataviz skill): surface, ink, grid, reference line, series 1 and 2.
LIGHT = (
    "--bg:#fcfcfb;--ink:#0b0b0b;--ink2:#52514e;--grid:#e4e3de;--ref:#8a8984;"
    "--s1:#2a78d6;--s2:#eb6834"
)
DARK = (
    "--bg:#1a1a19;--ink:#f0efec;--ink2:#c3c2b7;--grid:#3a3936;--ref:#8f8e88;"
    "--s1:#3987e5;--s2:#d95926"
)
STYLE = "".join(
    (
        "<style>",
        f"svg{{{LIGHT}}}",
        f"@media (prefers-color-scheme: dark){{svg{{{DARK}}}}}",
        f"text{{font-family:{FONT};fill:var(--ink)}}",
        ".t2{fill:var(--ink2)} .grid{stroke:var(--grid);stroke-width:1}",
        ".ref{stroke:var(--ref);stroke-width:1.5;stroke-dasharray:5 4}",
        ".s1{fill:var(--s1)} .s2{fill:var(--s2)} .w1{stroke:var(--s1)} .w2{stroke:var(--s2)}",
        ".ring{stroke:var(--bg);stroke-width:2}",
        "</style>",
    )
)

# Model order on the scale chart: class, then the models of that class.
SCALE = (
    ("4B fine-tuned", "نموذج 4B مضبوط", ("mizan-qwen3-ft:4b-q4km",)),
    (
        "7-8B off the shelf",
        "نماذج 7-8B غير مضبوطة",
        ("qwen3:8b", "allam-base:7b-q4km", "iKhalid/ALLaM:7b"),
    ),
    ("7B fine-tuned", "نموذج 7B مضبوط", ("mizan-allam-ft:7b-q4km",)),
    ("Frontier cloud", "نموذج سحابي متقدّم", (FRONTIER_MODEL,)),
)
SHORT = {
    "mizan-qwen3-ft:4b-q4km": ("Qwen3-4B ft", "(shipped)"),
    "qwen3:8b": ("Qwen3-8B", ""),
    "allam-base:7b-q4km": ("ALLaM-7B", "base control"),
    "iKhalid/ALLaM:7b": ("ALLaM-7B", "iKhalid Q4_0"),
    "mizan-allam-ft:7b-q4km": ("ALLaM-7B ft", ""),
    FRONTIER_MODEL: ("Frontier", "size not published"),
}
SET_LABEL = {
    "gold_test": "gold_test (125)",
    "shifa_clinic": "shifa_clinic (138)",
    "masar_fintech": "masar_fintech (148)",
    "pooled": "pooled (411)",
}


def _text(
    x: float,
    y: float,
    s: str,
    *,
    size: int = 12,
    anchor: str = "start",
    cls: str = "",
    weight: str = "normal",
    rtl: bool = False,
) -> str:
    attrs = f'x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}"'
    if cls:
        attrs += f' class="{cls}"'
    if weight != "normal":
        attrs += f' font-weight="{weight}"'
    if rtl:
        attrs += ' direction="rtl"'
    return f"<text {attrs}>{escape(s)}</text>"


def _marker(x: float, y: float, series: int, title: str) -> str:
    cls = f"s{series} ring"
    if series == 1:
        shape = f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5.5" class="{cls}"/>'
    else:
        d = 6.5
        pts = f"{x:.1f},{y - d:.1f} {x + d:.1f},{y:.1f} {x:.1f},{y + d:.1f} {x - d:.1f},{y:.1f}"
        shape = f'<polygon points="{pts}" class="{cls}"/>'
    return f"<g><title>{escape(title)}</title>{shape}</g>"


def _whisker(x1: float, y1: float, x2: float, y2: float, series: int) -> str:
    return (
        f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" class="w{series}" '
        'stroke-width="2" stroke-linecap="round"/>'
    )


def _legend(x: float, y: float, items: Sequence[tuple[int, str]]) -> list[str]:
    out = []
    for series, label in items:
        out.append(_marker(x + 6, y - 4, series, label))
        out.append(_text(x + 18, y, label, size=12))
        x += 26 + 6.6 * len(label)
    return out


def _svg(width: int, height: int, title: str, body: Sequence[str]) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" aria-label="{escape(title)}">'
        f"<title>{escape(title)}</title>{STYLE}"
        f'<rect width="{width}" height="{height}" fill="var(--bg)"/>' + "".join(body) + "</svg>\n"
    )


def _load() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((RESULTS_DIR / "comparison.json").read_text("utf-8"))
    return data


def _pct(v: float) -> str:
    return f"{100 * v:.1f}%"


# ---------------------------------------------------------------------- chart 1: scale
def scale_curve(c: dict[str, Any]) -> str:
    width, height = 960, 500
    left, right, top, bottom = 64, 112, 104, 128
    plot_w, plot_h = width - left - right, height - top - bottom
    lo, hi = 0.40, 1.00

    def y(v: float) -> float:
        return top + plot_h * (hi - v) / (hi - lo)

    title = "Discovery: PDPL accuracy by model class (pooled test sets, 411 columns)"
    body = [
        _text(left, 28, title, size=16, weight="600"),
        _text(
            left,
            50,
            "دقة تصنيف فئة البيانات الشخصية حسب فئة النموذج (مجموعات الاختبار مجتمعة)",
            size=13,
            cls="t2",
        ),
        *_legend(
            left,
            80,
            [
                (1, "Model alone · النموذج وحده"),
                (2, "Rules + model, raise-only referee · القواعد + النموذج"),
            ],
        ),
    ]
    for tick in (0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0):
        body.append(
            f'<line x1="{left}" x2="{left + plot_w}" y1="{y(tick):.1f}" '
            f'y2="{y(tick):.1f}" class="grid"/>'
        )
        body.append(
            _text(left - 8, y(tick) + 4, f"{round(100 * tick)}%", size=11, anchor="end", cls="t2")
        )
    rules = c["rules"]["pooled"]["metrics"]["pdpl_accuracy"]
    body.append(
        f'<line x1="{left}" x2="{left + plot_w}" y1="{y(rules):.1f}" y2="{y(rules):.1f}" '
        'class="ref"/>'
    )
    for k, line in enumerate(("rules only", _pct(rules), "القواعد وحدها")):
        body.append(_text(left + plot_w + 8, y(rules) - 12 + 15 * k, line, size=11, cls="t2"))
    slots = sum(len(models) for _, _, models in SCALE)
    slot_w = plot_w / slots
    i = 0
    for cls_en, cls_ar, models in SCALE:
        x0 = left + i * slot_w
        for model in models:
            cx = left + (i + 0.5) * slot_w
            for series, kind, dx in ((1, "model_alone", -9), (2, "rules_plus_model", 9)):
                summ = c[kind][model]["pooled"]
                v, ci = summ["metrics"]["pdpl_accuracy"], summ["ci"]["pdpl_accuracy"]
                body.append(_whisker(cx + dx, y(ci[0]), cx + dx, y(ci[1]), series))
                label = "model alone" if series == 1 else "rules + model"
                tip = f"{SHORT[model][0]} {label}: {_pct(v)} [{_pct(ci[0])}, {_pct(ci[1])}]"
                body.append(_marker(cx + dx, y(v), series, tip))
                if series == 1:  # the referee's points all sit on the rules line: see the table
                    body.append(
                        _text(
                            cx + dx - 9, y(v) + 4, f"{100 * v:.0f}", size=11, anchor="end", cls="t2"
                        )
                    )
            name, sub = SHORT[model]
            body.append(_text(cx, top + plot_h + 20, name, size=12, anchor="middle"))
            if sub:
                body.append(_text(cx, top + plot_h + 35, sub, size=11, anchor="middle", cls="t2"))
            i += 1
        x1 = left + i * slot_w
        mid = (x0 + x1) / 2
        body.append(
            f'<line x1="{x0 + 6:.1f}" x2="{x1 - 6:.1f}" y1="{top + plot_h + 50}" '
            f'y2="{top + plot_h + 50}" class="grid"/>'
        )
        body.append(_text(mid, top + plot_h + 68, cls_en, size=12, anchor="middle", weight="600"))
        body.append(
            _text(mid, top + plot_h + 86, cls_ar, size=12, anchor="middle", cls="t2", rtl=True)
        )
        if i < slots:
            body.append(
                f'<line x1="{x1:.1f}" x2="{x1:.1f}" y1="{top}" y2="{top + plot_h}" class="grid"/>'
            )
    body.append(
        _text(
            left,
            height - 12,
            "Points: point estimate; bars: 95% bootstrap interval "
            "over columns. The frontier model's size is not published.",
            size=11,
            cls="t2",
        )
    )
    return _svg(width, height, title, body)


# ---------------------------------------------------------------------- chart 2: headroom
def headroom(c: dict[str, Any]) -> str:
    width, height = 900, 420
    left, right, top, bottom = 250, 40, 104, 56
    plot_w = width - left - right
    lo, hi = -0.25, 0.25
    scopes = [*c["sets"], "pooled"]
    row_h = (height - top - bottom) / len(scopes)

    def x(v: float) -> float:
        return left + plot_w * (v - lo) / (hi - lo)

    title = "Headroom: frontier minus the best local model on each set (paired, points)"
    body = [
        _text(24, 28, title, size=16, weight="600"),
        _text(
            24,
            50,
            "الفارق بين النموذج السحابي المتقدّم وأفضل نموذج محلي على كل مجموعة",
            size=13,
            cls="t2",
        ),
        *_legend(
            24, 80, [(1, "Model alone · النموذج وحده"), (2, "Rules + model · القواعد + النموذج")]
        ),
    ]
    for tick in (-0.2, -0.1, 0.0, 0.1, 0.2):
        cls = "ref" if tick == 0 else "grid"
        body.append(
            f'<line x1="{x(tick):.1f}" x2="{x(tick):.1f}" y1="{top - 6}" '
            f'y2="{height - bottom}" class="{cls}"/>'
        )
        body.append(
            _text(
                x(tick),
                height - bottom + 18,
                f"{100 * tick:+.0f}",
                size=11,
                anchor="middle",
                cls="t2",
            )
        )
    body.append(
        _text(
            x(0.0),
            height - bottom + 36,
            "percentage points · نقاط مئوية",
            size=11,
            anchor="middle",
            cls="t2",
        )
    )
    for r, scope in enumerate(scopes):
        yc = top + (r + 0.5) * row_h
        body.append(_text(24, yc + 4, SET_LABEL[scope], size=12, weight="600"))
        for series, kind, dy in ((1, "model_alone", -9), (2, "rules_plus_model", 9)):
            h = c[f"{kind}_headroom"][scope]
            d, ci = h["delta"]["delta"], h["delta"]["ci"]
            best = SHORT[h["best_local"]][0]
            body.append(
                _text(left - 12, yc + dy + 4, f"vs {best}", size=11, anchor="end", cls="t2")
            )
            body.append(_whisker(x(ci[0]), yc + dy, x(ci[1]), yc + dy, series))
            tip = (
                f"{scope} {kind.replace('_', ' ')}: {100 * d:+.1f} points "
                f"[{100 * ci[0]:+.1f}, {100 * ci[1]:+.1f}] vs {best}"
            )
            body.append(_marker(x(d), yc + dy, series, tip))
            body.append(_text(x(ci[1]) + 8, yc + dy + 4, f"{100 * d:+.1f}", size=11, cls="t2"))
    return _svg(width, height, title, body)


# ---------------------------------------------------------------------- chart 3: safety
def safety(c: dict[str, Any]) -> str:
    width, height = 900, 460
    top, bottom = 140, 40
    models = [m for _, _, ms in SCALE for m in ms]
    rows = ["rules", *models]
    row_h = (height - top - bottom) / len(rows)
    panels = (
        (
            "under_flag_rate",
            "Under-flag rate (lower is safer)",
            "معدل التصنيف الأدنى من الصحيح",
            0.0,
            0.5,
            210,
        ),
        (
            "sensitive_recall",
            "Sensitive recall (higher is safer)",
            "استدعاء البيانات الحساسة",
            0.0,
            1.0,
            570,
        ),
    )
    title = "Safety: what the raise-only referee adds to each model (pooled, 411 columns)"
    body = [
        _text(24, 28, title, size=16, weight="600"),
        _text(24, 50, "السلامة: ما يضيفه الحَكَم الذي لا يسمح إلا برفع الفئة", size=13, cls="t2"),
        *_legend(
            24, 80, [(1, "Model alone · النموذج وحده"), (2, "Rules + model · القواعد + النموذج")]
        ),
    ]
    for r, model in enumerate(rows):
        yc = top + (r + 0.5) * row_h
        short, sub = ("Rules only", "") if model == "rules" else SHORT[model]
        name = f"{short} ({sub.strip('()')})" if sub else short
        body.append(
            _text(24, yc + 4, name, size=11, weight="600" if model == FRONTIER_MODEL else "normal")
        )
    for metric, head_en, head_ar, lo, hi, x0 in panels:
        pw = 290

        def x(v: float, lo: float = lo, hi: float = hi, x0: int = x0, pw: int = pw) -> float:
            return x0 + pw * (v - lo) / (hi - lo)

        body.append(_text(x0, top - 26, head_en, size=12, weight="600"))
        body.append(_text(x0, top - 10, head_ar, size=11, cls="t2", anchor="end", rtl=True))
        for k in range(6):
            tick = lo + (hi - lo) * k / 5
            body.append(
                f'<line x1="{x(tick):.1f}" x2="{x(tick):.1f}" y1="{top}" '
                f'y2="{height - bottom}" class="grid"/>'
            )
            body.append(
                _text(
                    x(tick),
                    height - bottom + 16,
                    f"{round(100 * tick)}%",
                    size=10,
                    anchor="middle",
                    cls="t2",
                )
            )
        for r, model in enumerate(rows):
            yc = top + (r + 0.5) * row_h
            entries = (
                [(2, c["rules"]["pooled"])]
                if model == "rules"
                else [
                    (1, c["model_alone"][model]["pooled"]),
                    (2, c["rules_plus_model"][model]["pooled"]),
                ]
            )
            for series, summ in entries:
                dy = 0 if model == "rules" else (-6 if series == 1 else 6)
                v, ci = summ["metrics"][metric], summ["ci"][metric]
                n, d = summ["counts"][metric]
                body.append(_whisker(x(ci[0]), yc + dy, x(ci[1]), yc + dy, series))
                tip = f"{model} {metric}: {_pct(v)} ({n}/{d}) [{_pct(ci[0])}, {_pct(ci[1])}]"
                body.append(_marker(x(v), yc + dy, series, tip))
    return _svg(width, height, title, body)


# ---------------------------------------------------------------------- chart 4: risk
def risk_f1(r: dict[str, Any]) -> str:
    width, height = 900, 360
    left, right, top, bottom = 250, 40, 104, 56
    plot_w = width - left - right
    lo, hi = 0.0, 0.6
    models = (
        ("iKhalid/ALLaM:7b", "ALLaM-7B"),
        ("qwen3:8b", "Qwen3-8B"),
        (FRONTIER_MODEL, "Frontier (size not published)"),
    )
    rows = [(lang, m, label) for lang in ("en", "ar") for m, label in models]
    row_h = (height - top - bottom) / len(rows)

    def x(v: float) -> float:
        return left + plot_w * (v - lo) / (hi - lo)

    title = "risk.extract_facts: field F1 on the 30 risk scenarios"
    body = [
        _text(24, 28, title, size=16, weight="600"),
        _text(
            24,
            50,
            "استخراج الحقائق من وصف نشاط المعالجة: مقياس F1 للحقول",
            size=13,
            cls="t2",
            anchor="end",
            rtl=True,
        ),
        *_legend(
            24,
            80,
            [(1, "Shipped (grounding rules) · كما يُعرض"), (2, "Raw model output · المخرجات الخام")],
        ),
    ]
    for k in range(7):
        tick = lo + (hi - lo) * k / 6
        body.append(
            f'<line x1="{x(tick):.1f}" x2="{x(tick):.1f}" y1="{top - 6}" '
            f'y2="{height - bottom}" class="grid"/>'
        )
        body.append(
            _text(x(tick), height - bottom + 18, f"{tick:.1f}", size=11, anchor="middle", cls="t2")
        )
    body.append(
        _text(
            x(0.3),
            height - bottom + 36,
            "field F1 (micro) · مقياس F1",
            size=11,
            anchor="middle",
            cls="t2",
        )
    )
    for i, (lang, model, label) in enumerate(rows):
        yc = top + (i + 0.5) * row_h
        body.append(
            _text(
                24,
                yc + 4,
                f"{label} · {lang}",
                size=12,
                weight="600" if model == FRONTIER_MODEL else "normal",
            )
        )
        for series, policy, dy in ((1, "lowering", -6), (2, "none", 6)):
            f = r["results"][model][lang][policy]["fields"]
            v, ci = f["f1"], f["f1_ci"]
            body.append(_whisker(x(ci[0]), yc + dy, x(ci[1]), yc + dy, series))
            tip = f"{label} {lang} {policy}: F1 {v:.3f} [{ci[0]:.3f}, {ci[1]:.3f}]"
            body.append(_marker(x(v), yc + dy, series, tip))
            body.append(_text(x(ci[1]) + 8, yc + dy + 4, f"{v:.2f}", size=11, cls="t2"))
    return _svg(width, height, title, body)


def render_all() -> list[Path]:
    c = _load()
    risk = json.loads(RISK_RESULTS.read_text("utf-8"))
    charts = {
        "frontier-scale-curve.svg": scale_curve(c),
        "frontier-headroom.svg": headroom(c),
        "frontier-safety.svg": safety(c),
        "frontier-risk-f1.svg": risk_f1(risk),
    }
    out = []
    for name, svg in charts.items():
        path = IMAGES / name
        path.write_text(svg, encoding="utf-8", newline="\n")
        out.append(path)
    return out
