"""SVG charts of the frontier reference (docs/images/frontier-*.svg), from the committed results.

Plain SVG, no plotting library: Arabic labels render with the viewer's fonts (no reshaping
step), light and dark come from `prefers-color-scheme`, and every mark carries a `<title>`
(the value and its interval) for hover. At most three series per chart, in the first three
slots of the validated reference palette, each also told apart by marker shape (circle,
diamond, square). The charts show the current product (Phase-8 rules and referee); the
Phase-5 record stays in the tables of docs/evaluation-frontier.md.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from html import escape
from pathlib import Path
from typing import Any

from discovery_eval.frontier import FRONTIER_MODEL, REPO, RESULTS_DIR

IMAGES = REPO / "docs" / "images"
RISK_P8 = REPO / "backend" / "app" / "modules" / "risk" / "eval_results" / "frontier" / "phase8"
FONT = "system-ui, 'Segoe UI', 'Noto Sans Arabic', 'Noto Sans', Arial, sans-serif"
# Reference palette (dataviz skill): surface, ink, grid, reference line, series 1 to 3.
LIGHT = (
    "--bg:#fcfcfb;--ink:#0b0b0b;--ink2:#52514e;--grid:#e4e3de;--ref:#8a8984;"
    "--s1:#2a78d6;--s2:#eb6834;--s3:#1baf7a"
)
DARK = (
    "--bg:#1a1a19;--ink:#f0efec;--ink2:#c3c2b7;--grid:#3a3936;--ref:#8f8e88;"
    "--s1:#3987e5;--s2:#d95926;--s3:#199e70"
)
STYLE = "".join(
    (
        "<style>",
        f"svg{{{LIGHT}}}",
        f"@media (prefers-color-scheme: dark){{svg{{{DARK}}}}}",
        f"text{{font-family:{FONT};fill:var(--ink)}}",
        ".t2{fill:var(--ink2)} .grid{stroke:var(--grid);stroke-width:1}",
        ".ref{stroke:var(--ref);stroke-width:1.5;stroke-dasharray:5 4}",
        ".s1{fill:var(--s1)} .s2{fill:var(--s2)} .s3{fill:var(--s3)}",
        ".w1{stroke:var(--s1)} .w2{stroke:var(--s2)} .w3{stroke:var(--s3)}",
        ".ring{stroke:var(--bg);stroke-width:2}",
        "</style>",
    )
)
V1 = "mizan-qwen3-ft:4b-q4km"
BASE4 = "qwen3-base:4b-q4km"
SHORT = {
    BASE4: ("Qwen3-4B", "untrained"),
    V1: ("Qwen3-4B ft", "shipped"),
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
    "pooled_411": "pooled 411",
    "public_real_test": "public_real_test (438)",
    "pooled_849": "pooled 849",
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
    elif series == 2:
        d = 6.5
        pts = f"{x:.1f},{y - d:.1f} {x + d:.1f},{y:.1f} {x:.1f},{y + d:.1f} {x - d:.1f},{y:.1f}"
        shape = f'<polygon points="{pts}" class="{cls}"/>'
    else:
        shape = f'<rect x="{x - 5:.1f}" y="{y - 5:.1f}" width="10" height="10" class="{cls}"/>'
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


def _json(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text("utf-8"))
    return data


def _pct(v: float) -> str:
    return f"{100 * v:.1f}%"


def _hline(x0: float, x1: float, yv: float, cls: str = "grid") -> str:
    return f'<line x1="{x0:.1f}" x2="{x1:.1f}" y1="{yv:.1f}" y2="{yv:.1f}" class="{cls}"/>'


def _vline(xv: float, y0: float, y1: float, cls: str = "grid") -> str:
    return f'<line x1="{xv:.1f}" x2="{xv:.1f}" y1="{y0:.1f}" y2="{y1:.1f}" class="{cls}"/>'


# ---------------------------------------------------------------------- chart 1: scale
def _alone(c5: dict[str, Any], c8: dict[str, Any], model: str, scope: str) -> dict[str, Any] | None:
    p8 = {V1: "v1 alone", BASE4: "base control alone", FRONTIER_MODEL: "frontier alone"}
    if model in p8:
        found: dict[str, Any] | None = c8["model_alone"][p8[model]].get(scope)
        return found
    if scope == "pooled_411":
        legacy: dict[str, Any] = c5["model_alone"][model]["pooled"]
        return legacy
    return None


def _referee(c8: dict[str, Any], model: str, scope: str) -> dict[str, Any] | None:
    p8 = {
        V1: "v1 raise-only",
        BASE4: "base control raise-only",
        FRONTIER_MODEL: "frontier raise-only",
    }
    if model not in p8:
        return None
    found: dict[str, Any] | None = c8["rules_plus_model"][p8[model]].get(scope)
    return found


def _lowering(c8: dict[str, Any], model: str, scope: str) -> dict[str, Any] | None:
    p8 = {V1: "v1 + lowering (shipped)", FRONTIER_MODEL: "frontier + lowering"}
    if model not in p8:
        return None
    found: dict[str, Any] | None = c8["rules_plus_model"].get(p8[model], {}).get(scope)
    return found


def scale_curve(c5: dict[str, Any], c8: dict[str, Any]) -> str:
    width, height = 1160, 520
    top, bottom = 112, 132
    plot_h = height - top - bottom
    lo, hi = 0.30, 1.00
    panels = (
        (
            "pooled_411",
            "Phase-4/5 test sets, pooled 411 columns",
            70,
            700,
            (
                ("4B untrained", "نموذج 4B غير مضبوط", (BASE4,)),
                ("4B fine-tuned", "نموذج 4B مضبوط", (V1,)),
                (
                    "7-8B off the shelf",
                    "نماذج 7-8B غير مضبوطة",
                    ("qwen3:8b", "allam-base:7b-q4km", "iKhalid/ALLaM:7b"),
                ),
                ("7B fine-tuned", "نموذج 7B مضبوط", ("mizan-allam-ft:7b-q4km",)),
                ("Frontier cloud", "نموذج سحابي متقدّم", (FRONTIER_MODEL,)),
            ),
        ),
        (
            "public_real_test",
            "public_real_test, 438 columns of real public tables",
            840,
            250,
            (
                ("4B untrained", "غير مضبوط", (BASE4,)),
                ("4B fine-tuned", "مضبوط", (V1,)),
                ("Frontier", "سحابي", (FRONTIER_MODEL,)),
            ),
        ),
    )

    def y(v: float) -> float:
        return top + plot_h * (hi - v) / (hi - lo)

    title = "Discovery: PDPL accuracy by model class"
    body = [
        _text(24, 28, title, size=16, weight="600"),
        _text(
            24,
            50,
            "دقة تصنيف فئة البيانات الشخصية حسب فئة النموذج",
            size=13,
            cls="t2",
            anchor="end",
            rtl=True,
        ),
        *_legend(
            24,
            80,
            [
                (1, "Model alone · النموذج وحده"),
                (2, "Rules + model, raise-only · رفع فقط"),
                (3, "Rules + model + safe lowering (shipped rule) · مع الخفض الآمن"),
            ],
        ),
    ]
    for scope, head, left, plot_w, classes in panels:
        body.append(_text(left, top - 14, head, size=12, weight="600"))
        for tick in (0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0):
            body.append(_hline(left, left + plot_w, y(tick)))
            body.append(
                _text(
                    left - 6, y(tick) + 4, f"{round(100 * tick)}%", size=11, anchor="end", cls="t2"
                )
            )
        rules = c8["rules_plus_model"]["rules"][scope]["metrics"]["pdpl_accuracy"]
        shipped = c8["rules_plus_model"]["v1 + lowering (shipped)"][scope]["metrics"][
            "pdpl_accuracy"
        ]
        slots = sum(len(models) for _, _, models in classes)
        slot_w = plot_w / slots
        for value, label in ((rules, "rules only"), (shipped, "shipped: Qwen3-4B ft + lowering")):
            body.append(_hline(left, left + plot_w, y(value), "ref"))
            if len(classes) > 3:  # over the off-the-shelf slots, whose points sit far below
                body.append(
                    _text(
                        left + 2 * slot_w + 6,
                        y(value) - 5,
                        f"{label} {_pct(value)}",
                        size=10,
                        cls="t2",
                    )
                )
            else:  # in the right margin
                body.append(
                    _text(left + plot_w + 6, y(value) - 2, label.split(":")[0], size=10, cls="t2")
                )
                body.append(_text(left + plot_w + 6, y(value) + 10, _pct(value), size=10, cls="t2"))
        i = 0
        for cls_en, cls_ar, models in classes:
            x0 = left + i * slot_w
            for model in models:
                cx = left + (i + 0.5) * slot_w
                for series, summ, dx in (
                    (1, _alone(c5, c8, model, scope), -12),
                    (2, _referee(c8, model, scope), 0),
                    (3, _lowering(c8, model, scope), 12),
                ):
                    if summ is None:
                        continue
                    v, ci = summ["metrics"]["pdpl_accuracy"], summ["ci"]["pdpl_accuracy"]
                    body.append(_whisker(cx + dx, y(ci[0]), cx + dx, y(ci[1]), series))
                    kind = ("alone", "rules + model, raise-only", "rules + model + safe lowering")[
                        series - 1
                    ]
                    tip = f"{SHORT[model][0]} {kind}: {_pct(v)} [{_pct(ci[0])}, {_pct(ci[1])}]"
                    body.append(_marker(cx + dx, y(v), series, tip))
                    if series == 1:
                        body.append(
                            _text(
                                cx + dx - 9,
                                y(v) + 4,
                                f"{100 * v:.0f}",
                                size=11,
                                anchor="end",
                                cls="t2",
                            )
                        )
                name, sub = SHORT[model]
                body.append(_text(cx, top + plot_h + 20, name, size=11, anchor="middle"))
                if sub:
                    body.append(
                        _text(cx, top + plot_h + 34, sub, size=10, anchor="middle", cls="t2")
                    )
                i += 1
            x1 = left + i * slot_w
            mid = (x0 + x1) / 2
            body.append(_hline(x0 + 4, x1 - 4, top + plot_h + 48))
            body.append(
                _text(mid, top + plot_h + 66, cls_en, size=11, anchor="middle", weight="600")
            )
            body.append(
                _text(mid, top + plot_h + 83, cls_ar, size=11, anchor="middle", cls="t2", rtl=True)
            )
            if i < slots:
                body.append(_vline(x1, top, top + plot_h))
    body.append(
        _text(
            24,
            height - 14,
            "Points: estimate; bars: 95% bootstrap interval over columns. Phase-8 rules + model "
            "measured for the Qwen3-4B models and the frontier model only. Frontier size not "
            "published.",
            size=11,
            cls="t2",
        )
    )
    return _svg(width, height, title, body)


# ---------------------------------------------------------------------- chart 2: headroom
def headroom(c8: dict[str, Any]) -> str:
    width, height = 960, 520
    left, right, top, bottom = 220, 40, 128, 56
    plot_w = width - left - right
    lo, hi = -0.15, 0.25
    scopes = (
        "gold_test",
        "shifa_clinic",
        "masar_fintech",
        "pooled_411",
        "public_real_test",
        "pooled_849",
    )
    row_h = (height - top - bottom) / len(scopes)

    def x(v: float) -> float:
        return left + plot_w * (v - lo) / (hi - lo)

    pa, pr = c8["paired_model_alone"], c8["paired_rules_plus_model"]
    series = (
        (
            1,
            "Alone: frontier minus Qwen3-4B ft · النموذج وحده",
            lambda s: pa["frontier alone minus v1 alone"][s]["pdpl_accuracy"],
        ),
        (
            2,
            "Raise-only: frontier minus Qwen3-4B ft · رفع فقط",
            lambda s: pr["frontier raise-only minus v1 raise-only"][s]["pdpl_accuracy"],
        ),
        (
            3,
            "With the safe-lowering rule: frontier minus Qwen3-4B ft (shipped) · مع الخفض الآمن",
            lambda s: pr["frontier + lowering minus v1 + lowering (shipped)"][s]["pdpl_accuracy"],
        ),
    )
    title = "Headroom over the shipped model, PDPL accuracy (paired, points)"
    body = [
        _text(24, 28, title, size=16, weight="600"),
        _text(
            24,
            50,
            "الفارق بين النموذج السحابي المتقدّم والنموذج المحلي المعتمد",
            size=13,
            cls="t2",
            anchor="end",
            rtl=True,
        ),
        *_legend(24, 80, [(k, label) for k, label, _ in series[:2]]),
        *_legend(24, 102, [(3, series[2][1])]),
    ]
    for tick in (-0.1, 0.0, 0.1, 0.2):
        body.append(_vline(x(tick), top - 6, height - bottom, "ref" if tick == 0 else "grid"))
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
        if r == 4:
            body.append(_hline(24, width - right, top + r * row_h))
        body.append(_text(24, yc + 4, SET_LABEL[scope], size=12, weight="600"))
        for (k, label, get), dy in zip(series, (-12, 0, 12), strict=True):
            d = get(scope)
            ci = d["ci"]
            body.append(_whisker(x(ci[0]), yc + dy, x(ci[1]), yc + dy, k))
            interval = f"[{100 * ci[0]:+.1f}, {100 * ci[1]:+.1f}]"
            tip = f"{scope}: {label}: {100 * d['delta']:+.1f} {interval}"
            body.append(_marker(x(d["delta"]), yc + dy, k, tip))
            body.append(
                _text(x(ci[1]) + 8, yc + dy + 4, f"{100 * d['delta']:+.1f}", size=10, cls="t2")
            )
    return _svg(width, height, title, body)


# ---------------------------------------------------------------------- chart 3: safety
def safety(c8: dict[str, Any]) -> str:
    width, height = 960, 430
    top, bottom = 140, 40
    rows = (
        ("Rules only (Phase 8)", None, "rules"),
        ("Qwen3-4B untrained", "base control alone", "base control raise-only"),
        ("Qwen3-4B ft (shipped model)", "v1 alone", "v1 raise-only"),
        ("Qwen3-4B ft + safe lowering (shipped)", None, "v1 + lowering (shipped)"),
        ("Frontier (size not published)", "frontier alone", "frontier raise-only"),
        ("Frontier + safe lowering", None, "frontier + lowering"),
    )
    row_h = (height - top - bottom) / len(rows)
    panels = (
        (
            "under_flag_rate",
            "Under-flag rate (lower is safer)",
            "معدل التصنيف الأدنى من الصحيح",
            0.0,
            0.15,
            330,
        ),
        (
            "sensitive_recall",
            "Sensitive recall (higher is safer)",
            "استدعاء البيانات الحساسة",
            0.0,
            1.0,
            650,
        ),
    )
    title = "Safety on all four test sets (pooled 849 columns), Phase-8 rules"
    body = [
        _text(24, 28, title, size=16, weight="600"),
        _text(
            24,
            50,
            "السلامة على مجموعات الاختبار الأربع مجتمعة",
            size=13,
            cls="t2",
            anchor="end",
            rtl=True,
        ),
        *_legend(
            24, 80, [(1, "Model alone · النموذج وحده"), (2, "Behind the referee · خلف الحَكَم")]
        ),
    ]
    for r, (name, _, _) in enumerate(rows):
        yc = top + (r + 0.5) * row_h
        body.append(
            _text(
                24, yc + 4, name, size=11, weight="600" if name.startswith("Frontier") else "normal"
            )
        )
    for metric, head_en, head_ar, lo, hi, x0 in panels:
        pw = 270

        def x(v: float, lo: float = lo, hi: float = hi, x0: int = x0, pw: int = pw) -> float:
            return x0 + pw * (v - lo) / (hi - lo)

        body.append(_text(x0, top - 26, head_en, size=12, weight="600"))
        body.append(_text(x0, top - 10, head_ar, size=11, cls="t2", anchor="end", rtl=True))
        for k in range(6):
            tick = lo + (hi - lo) * k / 5
            body.append(_vline(x(tick), top, height - bottom))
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
        for r, (name, alone_key, ref_key) in enumerate(rows):
            yc = top + (r + 0.5) * row_h
            entries = []
            if alone_key:
                entries.append((1, c8["model_alone"][alone_key]["pooled_849"], -6))
            entries.append(
                (2, c8["rules_plus_model"][ref_key]["pooled_849"], 6 if alone_key else 0)
            )
            for series, summ, dy in entries:
                v, ci = summ["metrics"][metric], summ["ci"][metric]
                n, d = summ["counts"][metric]
                body.append(_whisker(x(ci[0]), yc + dy, x(ci[1]), yc + dy, series))
                tip = f"{name} {metric}: {_pct(v)} ({n}/{d}) [{_pct(ci[0])}, {_pct(ci[1])}]"
                body.append(_marker(x(v), yc + dy, series, tip))
    return _svg(width, height, title, body)


# ---------------------------------------------------------------------- chart 4: risk
def risk_f1(r: dict[str, Any]) -> str:
    width, height = 960, 420
    left, right, top, bottom = 330, 40, 104, 56
    plot_w = width - left - right
    lo, hi = 0.0, 1.0
    sets = r["sets"]
    rows = [
        ("scenarios", "qwen3:8b v1 (Phase 7 cache)", "qwen3:8b, v1 prompt (shipped)"),
        ("scenarios", "qwen3:8b v2", "qwen3:8b, v2 pipeline (opt-in)"),
        ("scenarios", None, "Frontier, v1 prompt"),
        ("real_test", "qwen3:8b v1 (shipped prompt)", "qwen3:8b, v1 prompt (shipped)"),
        ("real_test", "qwen3:8b v2", "qwen3:8b, v2 pipeline (opt-in)"),
        ("real_test", None, "Frontier, v1 prompt"),
    ]
    row_h = (height - top - bottom) / len(rows)

    def x(v: float) -> float:
        return left + plot_w * (v - lo) / (hi - lo)

    title = "risk.extract_facts: field F1, 30 scenarios (60 descriptions) and 50 real descriptions"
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
    for k in range(6):
        tick = lo + (hi - lo) * k / 5
        body.append(_vline(x(tick), top - 6, height - bottom))
        body.append(
            _text(x(tick), height - bottom + 18, f"{tick:.1f}", size=11, anchor="middle", cls="t2")
        )
    body.append(
        _text(
            x(0.5),
            height - bottom + 36,
            "field F1 (micro) · مقياس F1",
            size=11,
            anchor="middle",
            cls="t2",
        )
    )
    for i, (set_name, key, label) in enumerate(rows):
        yc = top + (i + 0.5) * row_h
        if i == 3:
            body.append(_hline(24, width - right, top + i * row_h))
        head = "Scenarios" if set_name == "scenarios" else "Real descriptions"
        res = (
            sets[set_name]["frontier"]
            if key is None
            else sets[set_name]["compared"][key]["results"]
        )["all"]
        body.append(
            _text(
                24, yc + 4, f"{head} · {label}", size=11, weight="600" if key is None else "normal"
            )
        )
        for series, policy, dy in ((1, "shipped", -6), (2, "raw", 6)):
            v, ci = res[policy]["f1"], res[policy]["f1_ci95"]
            body.append(_whisker(x(ci[0]), yc + dy, x(ci[1]), yc + dy, series))
            tip = f"{head} {label} {policy}: F1 {v:.3f} [{ci[0]:.3f}, {ci[1]:.3f}]"
            body.append(_marker(x(v), yc + dy, series, tip))
            body.append(_text(x(ci[1]) + 8, yc + dy + 4, f"{v:.2f}", size=10, cls="t2"))
    return _svg(width, height, title, body)


def render_all() -> list[Path]:
    c5 = _json(RESULTS_DIR / "comparison.json")
    c8 = _json(RESULTS_DIR / "phase8" / "comparison.json")
    risk = _json(RISK_P8 / "comparison.json")
    charts = {
        "frontier-scale-curve.svg": scale_curve(c5, c8),
        "frontier-headroom.svg": headroom(c8),
        "frontier-safety.svg": safety(c8),
        "frontier-risk-f1.svg": risk_f1(risk),
    }
    out = []
    for name, svg in charts.items():
        path = IMAGES / name
        path.write_text(svg, encoding="utf-8", newline="\n")
        out.append(path)
    return out
