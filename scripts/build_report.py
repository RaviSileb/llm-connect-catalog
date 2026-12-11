#!/usr/bin/env python3
"""Build a human-readable PDF overview (prehled-katalogu.pdf) from src/curated.json.

Requires reportlab (pip install reportlab) and a TrueType font with Czech
diacritics: DejaVu Sans if present on the system, otherwise the Vera fonts
bundled with reportlab. All numbers and texts come from src/curated.json --
nothing is hand-copied, so the report always matches the catalog source.

Usage:
  python3 scripts/build_report.py [--src src/curated.json] [--out prehled-katalogu.pdf]
  python3 scripts/build_report.py --check   # verify committed PDF matches src
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

try:
    import reportlab
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (
        BaseDocTemplate,
        Frame,
        HRFlowable,
        NextPageTemplate,
        PageTemplate,
        Paragraph,
        Spacer,
        Table,
        TableStyle,
    )
except ImportError as exc:  # pragma: no cover - exercised only without reportlab
    raise SystemExit(
        "Chybi reportlab. Nainstaluj ho: python3 -m pip install reportlab"
    ) from exc

NAVY = colors.HexColor("#1E2A44")
ACCENT = colors.HexColor("#2563A8")
GREY = colors.HexColor("#5A6577")
LIGHT = colors.HexColor("#EEF2F7")
LINE = colors.HexColor("#CBD5E1")
GREEN = colors.HexColor("#157347")
RED = colors.HexColor("#B02A37")
WHITE = colors.whitesmoke

CAPABILITY_LABELS = [
    ("vision", "vize (obrázky)"),
    ("audioIn", "audio"),
    ("toolUse", "nástroje (function calling)"),
    ("jsonSchema", "JSON schema"),
    ("reasoningTokens", "režim uvažování"),
    ("promptCaching", "cache promptů"),
]

CAPABILITY_SHORT = {
    "vision": "vize",
    "audioIn": "audio",
    "toolUse": "nástroje",
    "jsonSchema": "JSON",
    "reasoningTokens": "uvažování",
    "promptCaching": "cache",
}

SCORE_LABELS = [
    ("arenaEloOverall", "Arena Elo (celkem)"),
    ("arenaEloCoding", "Arena Elo (kódování)"),
    ("arenaEloHard", "Arena Elo (náročné úlohy)"),
    ("arenaEloMath", "Arena Elo (matematika)"),
    ("sweBenchVerified", "SWE-bench Verified", "%"),
    ("liveCodeBench", "LiveCodeBench", "%"),
    ("gpqaDiamond", "GPQA Diamond", "%"),
    ("math500", "MATH-500", "%"),
    ("ruler128k", "RULER 128k", "%"),
    ("medianTps", "medián rychlosti (tok/s)"),
    ("medianTtftMs", "medián TTFT (ms)"),
]


def esc(text: object) -> str:
    return html.escape("" if text is None else str(text), quote=True)


def fmt_int(value: object) -> str:
    if value is None:
        return "—"
    return f"{int(value):,}".replace(",", "\u00a0")


def fmt_num(value: object, digits: int | None = None) -> str:
    """Czech number formatting: space thousands, comma decimals."""
    if value is None:
        return "—"
    if digits is not None:
        text = f"{float(value):,.{digits}f}"
    elif float(value) == int(float(value)):
        text = f"{int(float(value)):,}"
    else:
        text = f"{float(value):,.2f}".rstrip("0").rstrip(".")
    return text.replace(",", " ").replace(".", ",") if digits is None else _cs(text)


def _cs(text: str) -> str:
    # "1,234.50" -> "1 234,50"
    int_part, _, frac = text.partition(".")
    return int_part.replace(",", "\u00a0") + ("," + frac if frac else "")


def fmt_price(value: object) -> str:
    if value is None:
        return "—"
    return "$" + _cs(f"{float(value):,.2f}")


def fmt_date(value: object) -> str:
    if not value:
        return "—"
    text = str(value)
    try:
        if "T" in text:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return f"{dt.day}. {dt.month}. {dt.year}, {dt:%H:%M} UTC"
        day = datetime.strptime(text, "%Y-%m-%d")
        return f"{day.day}. {day.month}. {day.year}"
    except ValueError:
        return text


def fmt_cutoff(value: object) -> str:
    if not value:
        return "—"
    year, _, month = str(value).partition("-")
    return f"{int(month)}. {year}" if month.isdigit() else str(value)


def register_fonts() -> bool:
    """Register DejaVu Sans (system) or Vera (bundled with reportlab)."""
    dejavu = Path("/usr/share/fonts/truetype/dejavu")
    candidates = [
        ("DejaVu", dejavu / "DejaVuSans.ttf", dejavu / "DejaVuSans-Bold.ttf",
         dejavu / "DejaVuSans-Oblique.ttf", dejavu / "DejaVuSans-BoldOblique.ttf"),
        ("DejaVu", Path("/usr/share/fonts/dejavu/DejaVuSans.ttf"),
         Path("/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"),
         Path("/usr/share/fonts/dejavu/DejaVuSans-Oblique.ttf"),
         Path("/usr/share/fonts/dejavu/DejaVuSans-BoldOblique.ttf")),
    ]
    fonts_dir = Path(reportlab.__file__).resolve().parent / "fonts"
    candidates.append(("Vera", fonts_dir / "Vera.ttf", fonts_dir / "VeraBd.ttf",
                       fonts_dir / "VeraIt.ttf", fonts_dir / "VeraBI.ttf"))
    for family, regular, bold, italic, bold_italic in candidates:
        if all(p.exists() for p in (regular, bold, italic, bold_italic)):
            pdfmetrics.registerFont(TTFont(family, str(regular)))
            pdfmetrics.registerFont(TTFont(family + "-Bold", str(bold)))
            pdfmetrics.registerFont(TTFont(family + "-Oblique", str(italic)))
            pdfmetrics.registerFont(TTFont(family + "-BoldOblique", str(bold_italic)))
            pdfmetrics.registerFontFamily(
                family, normal=family, bold=family + "-Bold",
                italic=family + "-Oblique", boldItalic=family + "-BoldOblique")
            return True
    return False


FONT_OK = register_fonts()
REG = "DejaVu" if FONT_OK else "Helvetica"
BOLD = "DejaVu-Bold" if FONT_OK else "Helvetica-Bold"
ITAL = "DejaVu-Oblique" if FONT_OK else "Helvetica-Oblique"


def styles() -> dict[str, ParagraphStyle]:
    return {
        "title": ParagraphStyle("title", fontName=BOLD, fontSize=23, leading=28,
                                textColor=NAVY, spaceAfter=4),
        "subtitle": ParagraphStyle("subtitle", fontName=REG, fontSize=11,
                                   leading=15, textColor=GREY, spaceAfter=2),
        "h1": ParagraphStyle("h1", fontName=BOLD, fontSize=14, leading=18,
                             textColor=NAVY, spaceBefore=16, spaceAfter=6,
                             keepWithNext=1),
        "h2": ParagraphStyle("h2", fontName=BOLD, fontSize=11.5, leading=15,
                             textColor=NAVY, spaceBefore=12, spaceAfter=4,
                             keepWithNext=1),
        # Like h2 but without keepWithNext: large comparison tables must be
        # allowed to split across pages instead of moving wholesale.
        "h2_flow": ParagraphStyle("h2_flow", fontName=BOLD, fontSize=11.5,
                                  leading=15, textColor=NAVY, spaceBefore=12,
                                  spaceAfter=4, keepWithNext=0),
        "body": ParagraphStyle("body", fontName=REG, fontSize=9.5, leading=13.5,
                               textColor=colors.HexColor("#222222"), spaceAfter=5),
        "bullet": ParagraphStyle("bullet", fontName=REG, fontSize=9.5, leading=13.5,
                                 leftIndent=12, bulletIndent=2, spaceAfter=3),
        "small": ParagraphStyle("small", fontName=REG, fontSize=8.5, leading=11.5,
                                textColor=GREY, spaceAfter=4),
        "cell": ParagraphStyle("cell", fontName=REG, fontSize=8.5, leading=11,
                               textColor=colors.HexColor("#222222")),
        "cell_small": ParagraphStyle("cell_small", fontName=REG, fontSize=7.8,
                                     leading=10.2,
                                     textColor=colors.HexColor("#222222")),
        "cell_bold": ParagraphStyle("cell_bold", fontName=BOLD, fontSize=8.5,
                                    leading=11, textColor=WHITE),
        "card_head": ParagraphStyle("card_head", fontName=BOLD, fontSize=11,
                                    leading=14, textColor=NAVY, spaceAfter=1),
        "card_meta": ParagraphStyle("card_meta", fontName=REG, fontSize=8,
                                    leading=10.5, textColor=GREY, spaceAfter=4),
        "fact_label": ParagraphStyle("fact_label", fontName=BOLD, fontSize=7,
                                     leading=9, textColor=GREY),
        "fact_value": ParagraphStyle("fact_value", fontName=REG, fontSize=8.5,
                                     leading=11,
                                     textColor=colors.HexColor("#222222")),
        "foot": ParagraphStyle("foot", fontName=REG, fontSize=7.5, leading=10,
                               textColor=GREY, spaceAfter=1.5),
        "card_line": ParagraphStyle("card_line", fontName=REG, fontSize=8.5,
                                    leading=11,
                                    textColor=colors.HexColor("#222222"),
                                    spaceAfter=1.5),
    }


def model_of(entry: dict) -> dict:
    return entry.get("model") or {}


def is_active(entry: dict) -> bool:
    return model_of(entry).get("lifecycleStatus", "ACTIVE") == "ACTIVE"


def caps_of(entry: dict) -> dict:
    return entry.get("capabilities") or {}


def price_of(entry: dict) -> dict:
    return entry.get("pricing") or {}


def scores_of(entry: dict) -> dict:
    return entry.get("officialScores") or {}


def caps_present(entry: dict) -> list[str]:
    caps = caps_of(entry)
    return [CAPABILITY_SHORT[key] for key, _label in CAPABILITY_LABELS
            if caps.get(key) is True]


def caps_line(entry: dict, st: dict) -> str:
    parts = []
    for key, label in CAPABILITY_LABELS:
        value = caps_of(entry).get(key)
        mark = "ano" if value is True else ("ne" if value is False else "neuvedeno")
        parts.append(f"{label}: <b>{mark}</b>")
    return Paragraph("Schopnosti: " + " · ".join(parts), st["card_line"])


def styled_table(data: list, widths: list, header: bool = True,
                 align_right_from: int | None = None) -> Table:
    cmds = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, LINE),
        ("BOX", (0, 0), (-1, -1), 0.6, LINE),
    ]
    if header:
        cmds += [("BACKGROUND", (0, 0), (-1, 0), NAVY),
                 ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
                 ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, LIGHT])]
    if align_right_from is not None:
        cmds.append(("ALIGN", (align_right_from, 0), (-1, -1), "RIGHT"))
    table = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    table.setStyle(TableStyle(cmds))
    return table


def head_row(labels: list[str], st: dict) -> list:
    return [Paragraph(f"<b>{esc(x)}</b>", st["cell_bold"]) for x in labels]


def price_text(entry: dict) -> str:
    pricing = price_of(entry)
    channel = pricing.get("channel", "API")
    if channel == "LOCAL":
        return "zdarma (lokální běh)"
    if channel == "WWW":
        tier = pricing.get("wwwTierRequired") or model_of(entry).get("subscriptionTier")
        return f"předplatné{f': {tier}' if tier else ''}"
    inp = pricing.get("inputPer1m")
    out = pricing.get("outputPer1m")
    if inp is not None and out is None:
        # Voice TTS models are billed per character, not per token.
        return f"{fmt_price(inp)} za 1M znaků vstupního textu"
    if inp is None and out is None:
        # e.g. speech-to-text billed per hour of audio; see accessNote.
        return "tokenová cena neuvedena (cena mimo tokeny, viz poznámka modelu)"
    return f"{fmt_price(inp)} vstup / {fmt_price(out)} výstup"


def scores_text(entry: dict) -> str:
    scores = scores_of(entry)
    parts = []
    for item in SCORE_LABELS:
        key, label = item[0], item[1]
        suffix = item[2] if len(item) > 2 else ""
        value = scores.get(key)
        if value is not None:
            rendered = (fmt_num(value) + " %") if suffix == "%" else fmt_num(value)
            parts.append(f"{label}: <b>{rendered}</b>")
    return " · ".join(parts)


def model_card(entry: dict, width: float, st: dict) -> Table:
    m = model_of(entry)
    pricing = price_of(entry)
    active = is_active(entry)
    badge_color = "#157347" if active else "#B02A37"
    badge = "aktivní" if active else "vyřazený"
    head = Paragraph(
        f"{esc(m.get('canonicalName'))} "
        f"<font color=\"{badge_color}\">● {badge}</font>", st["card_head"])
    meta_bits = [f"id: {m.get('id')}", f"poskytovatel: {m.get('provider')}"]
    if m.get("family"):
        meta_bits.append(f"rodina: {m['family']}")
    meta = Paragraph(" · ".join(esc(b) for b in meta_bits), st["card_meta"])

    params = m.get("parameterCountB")
    cache_read = pricing.get("cacheReadPer1m")
    cache_write = pricing.get("cacheWritePer1m")
    cache = ("—" if cache_read is None and cache_write is None
             else f"čtení {fmt_price(cache_read)} / zápis {fmt_price(cache_write)}")

    def tok(value: object) -> str:
        return "—" if value is None else fmt_int(value) + " tokenů"

    facts = [
        ("KONTEXT", tok(m.get("contextWindowTokens"))),
        ("MAX. VÝSTUP", tok(m.get("maxOutputTokens"))),
        ("VYDÁNO", fmt_date(m.get("releaseDate"))),
        ("ZNALOSTI DO", fmt_cutoff(m.get("knowledgeCutoff"))),
        ("KANÁL", {"API": "API", "LOCAL": "lokální", "WWW": "web (předplatné)"}.get(
            pricing.get("channel", "API"), esc(pricing.get("channel")))),
        ("CENA VSTUP / 1M", fmt_price(pricing.get("inputPer1m"))),
        ("CENA VÝSTUP / 1M", fmt_price(pricing.get("outputPer1m"))),
        ("CACHE / 1M", cache),
    ]
    fact_rows = []
    for i in range(0, len(facts), 4):
        row = []
        for label, value in facts[i:i + 4]:
            row.append(Paragraph(
                f"<font color=\"#5A6577\"><b>{esc(label)}</b></font><br/>"
                f"<b>{esc(value)}</b>", st["fact_value"]))
        fact_rows.append(row)
    fact_widths = [(width - 16) / 4] * 4
    facts_table = Table(fact_rows, colWidths=fact_widths)
    arch = "MoE" if m.get("architectureType") == "MOE" else "Dense"
    extra_bits = [
        f"architektura {arch}",
        "parametry " + ("—" if params is None else fmt_num(params) + " mld."),
        "otevřené váhy " + ("ano" if m.get("isOpenWeights") else "ne"),
        "ZDR " + ("ano" if m.get("zdrAvailable") else "ne"),
    ]
    facts_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("LINEABOVE", (0, 0), (-1, 0), 0.4, LINE),
        ("LINEBELOW", (0, -1), (-1, -1), 0.4, LINE),
    ]))

    # The card is a multi-row table so it can split between rows at a page
    # break instead of leaving large gaps (KeepTogether would waste them).
    segments: list[list] = [
        [head, meta],
        [facts_table, Spacer(1, 3),
         Paragraph(" · ".join(esc(b) for b in extra_bits), st["card_line"])],
    ]
    if m.get("recommendedUse"):
        segments.append([Paragraph(
            f"<b>Doporučené použití:</b> {esc(m['recommendedUse'])}", st["card_line"])])
    strengths = [esc(x) for x in (m.get("strengths") or [])]
    limitations = [esc(x) for x in (m.get("limitations") or [])]
    if strengths or limitations:
        left = "<br/>".join("• " + x for x in strengths) or "—"
        right = "<br/>".join("• " + x for x in limitations) or "—"
        two_col = Table(
            [[Paragraph("<b>Silné stránky</b>", st["cell"]),
              Paragraph("<b>Omezení</b>", st["cell"])],
             [Paragraph(left, st["cell_small"]), Paragraph(right, st["cell_small"])]],
            colWidths=[(width - 16) / 2, (width - 16) / 2])
        two_col.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 2),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 1.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
        ]))
        segments.append([two_col])
    price_label = price_text(entry)
    price_suffix = ("" if ("za 1M znaků" in price_label or "neuvedena" in price_label)
                    else " (za 1M tokenů, není-li uvedeno jinak)")
    rest: list = [
        caps_line(entry, st),
        Paragraph(f"Cena: <b>{esc(price_label)}</b>{price_suffix}", st["card_line"]),
    ]
    if m.get("subscriptionTier"):
        rest.append(Paragraph(
            f"Přístup: {esc(m['subscriptionTier'])}", st["card_line"]))
    if m.get("accessNote"):
        rest.append(Paragraph(f"<i>{esc(m['accessNote'])}</i>", st["card_line"]))
    score_line = scores_text(entry)
    if score_line:
        rest.append(Paragraph(f"Metriky: {score_line}", st["card_line"]))
    foot_bits = []
    source = scores_of(entry).get("sourceUpdatedAt")
    if source:
        foot_bits.append(f"Zdroj metrik a cen: {esc(source)}")
    tags = m.get("tags") or []
    if tags:
        foot_bits.append("Štítky: " + ", ".join(esc(t) for t in tags))
    if foot_bits:
        rest.append(Paragraph(" · ".join(foot_bits), st["foot"]))
    segments.append(rest)

    card = Table([[seg] for seg in segments], colWidths=[width])
    card.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.6, LINE),
        ("BACKGROUND", (0, 0), (-1, -1), WHITE),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, 0), 7),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 7),
        ("TOPPADDING", (0, 1), (-1, -1), 1.5),
        ("BOTTOMPADDING", (0, 0), (-1, -2), 1.5),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return card


def by_provider(entries: list[dict]) -> list[tuple[str, list[dict]]]:
    grouped: dict[str, list[dict]] = {}
    for entry in entries:
        grouped.setdefault(model_of(entry).get("provider") or "?", []).append(entry)
    return [(name, grouped[name]) for name in sorted(grouped, key=str.casefold)]


def provider_sort(entries: list[dict]) -> list[dict]:
    return [e for _name, group in by_provider(entries) for e in group]


def name_cell(entry: dict, st: dict, with_status: bool = False) -> Paragraph:
    m = model_of(entry)
    text = f"<b>{esc(m.get('canonicalName'))}</b> <font color=\"#5A6577\">({esc(m.get('provider'))})</font>"
    if with_status and not is_active(entry):
        text += " <font color=\"#B02A37\">vyřazený</font>"
    return Paragraph(text, st["cell_small"])


def pct_cell(value: object) -> str:
    return "—" if value is None else fmt_num(value) + " %"


def num_cell(value: object) -> str:
    return "—" if value is None else fmt_num(value)


def build_story(data: dict, st: dict, width: float) -> tuple[list, list, list]:
    models = data.get("models") or []
    active = [e for e in models if is_active(e)]
    deprecated = [e for e in models if not is_active(e)]
    providers = by_provider(models)
    channels = Counter(price_of(e).get("channel", "API") for e in models)
    open_active = [e for e in active if model_of(e).get("isOpenWeights")]
    generated = fmt_date(data.get("generatedAt"))
    story: list = []

    # --- Titulní blok -----------------------------------------------------
    story.append(HRFlowable(width="100%", thickness=2.2, color=ACCENT, spaceAfter=10))
    story.append(Paragraph("LLM Connect – přehled katalogu modelů", st["title"]))
    story.append(Paragraph(
        "Lidsky čitelný souhrn veřejného kurátorovaného katalogu: které modely "
        "katalog obsahuje, jaké mají schopnosti, kolik stojí a jak se k nim "
        "dostanete. Vše vychází z dat v tomto repozitáři.", st["subtitle"]))
    story.append(Spacer(1, 4))
    key_facts = [
        ("Modelů celkem", f"{len(models)} ({len(active)} aktivních, {len(deprecated)} vyřazených)"),
        ("Poskytovatelů", f"{len(providers)}: " + ", ".join(n for n, _ in providers)),
        ("Verze katalogu", f"{data.get('version', 'catalog.v1')}"),
        ("Platnost dat (generatedAt)", generated),
        ("Zdroj dat", str(data.get("sourceNote") or "veřejný kurátorovaný katalog llm-connect-catalog")),
        ("Kanály přístupu", ", ".join(
            f"{label} {channels.get(code, 0)}×" for code, label in
            (("API", "API"), ("LOCAL", "lokální"), ("WWW", "web (předplatné)"))
            if channels.get(code))),
        ("Otevřené váhy (aktivní)", f"{len(open_active)} z {len(active)} aktivních modelů"),
    ]
    facts_data = [[Paragraph(f"<b>{esc(label)}</b>", st["cell"]),
                   Paragraph(esc(value), st["cell"])] for label, value in key_facts]
    facts_box = Table(facts_data, colWidths=[150, width - 150])
    facts_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), LIGHT),
        ("BOX", (0, 0), (-1, -1), 0.6, LINE),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(facts_box)
    story.append(Spacer(1, 6))
    story.append(Paragraph(
        "Jak katalog funguje: editovatelný zdroj je <b>src/curated.json</b>. "
        "Skript <b>scripts/build_catalog.py</b> z něj sestaví <b>dist/catalog.v1.json</b> "
        "(+ gzip a SHA-256). Aplikace LLM Connect si katalog z tohoto repozitáře "
        "stáhne, ověří kontrolní součet a při jakémkoli problému použije vestavěný "
        "katalog, takže funguje i offline. Tento PDF přehled vzniká ze stejného "
        "zdroje skriptem <b>scripts/build_report.py</b>.", st["body"]))
    story.append(Paragraph(
        "Neuveřejněné údaje katalog neuvádí: chybějící hodnota se v aplikaci i "
        "v tomto přehledu zobrazuje jako „—“ a nikdo si ji nevymýšlí. U každého "
        "modelu je uveden zdroj a datum metrik a cen.", st["body"]))

    # --- 1. Podle poskytovatele -------------------------------------------
    story.append(Paragraph("1 · Katalog podle poskytovatelů", st["h1"]))
    rows = [head_row(["Poskytovatel", "Aktivní", "Vyřazené", "Celkem", "Kanály"], st)]
    for name, group in providers:
        g_active = sum(1 for e in group if is_active(e))
        g_channels = Counter(price_of(e).get("channel", "API") for e in group)
        ch_text = ", ".join(
            f"{label} {g_channels[code]}×" for code, label in
            (("API", "API"), ("LOCAL", "lokální"), ("WWW", "web")) if g_channels.get(code))
        rows.append([Paragraph(f"<b>{esc(name)}</b>", st["cell"]),
                     Paragraph(fmt_int(g_active), st["cell"]),
                     Paragraph(fmt_int(len(group) - g_active), st["cell"]),
                     Paragraph(fmt_int(len(group)), st["cell"]),
                     Paragraph(esc(ch_text), st["cell"])])
    rows.append([Paragraph("<b>Celkem</b>", st["cell"]),
                 Paragraph(f"<b>{len(active)}</b>", st["cell"]),
                 Paragraph(f"<b>{len(deprecated)}</b>", st["cell"]),
                 Paragraph(f"<b>{len(models)}</b>", st["cell"]),
                 Paragraph("", st["cell"])])
    story.append(styled_table(
        rows, [width * 0.28, width * 0.14, width * 0.14, width * 0.14, width * 0.30],
        align_right_from=1))
    story.append(Spacer(1, 4))
    story.append(Paragraph(
        "Vyřazené modely v katalogu zůstávají se svým důvodem a nástupcem, "
        "aplikace je ale nikdy nedoporučí jako dostupné. Podrobnosti viz kapitola 6 "
        "a karty modelů v kapitole 7.", st["small"]))

    # --- 2. Aktivní modely v tabulce ---------------------------------------
    story.append(Paragraph("2 · Aktivní modely v přehledu", st["h1"]))
    story.append(Paragraph(
        "Ceny jsou v USD za 1 milion tokenů (vstup / výstup), lokální modely běží "
        "na vlastním hardwaru bez API klíče, a proto stojí 0 $. U hlasových modelů "
        "ElevenLabs je cena za znaky (TTS) nebo za hodinu audia (Scribe) a je upřesněná "
        "v poznámce u modelu. Sloupec "
        "„Schopnosti“ uvádí jen ty schopnosti, které katalog u modelu potvrzuje "
        "(vize = obrázky, nástroje = function calling, uvažování = reasoning tokeny).", st["body"]))
    rows = [head_row(["Model", "Kontext", "Cena $/1M (vstup/výstup)", "Kanál", "Schopnosti"], st)]
    act_sorted = sorted(active, key=lambda e: (
        (model_of(e).get("provider") or "").casefold(),
        (model_of(e).get("canonicalName") or "").casefold()))
    for entry in act_sorted:
        m = model_of(entry)
        pricing = price_of(entry)
        channel = pricing.get("channel", "API")
        ch_label = {"API": "API", "LOCAL": "lokální", "WWW": "web"}.get(channel, channel)
        if channel == "LOCAL":
            price_cell = "zdarma (lokální)"
        elif channel == "WWW":
            price_cell = "předplatné"
        elif pricing.get("inputPer1m") is not None and pricing.get("outputPer1m") is None:
            price_cell = f"{fmt_price(pricing.get('inputPer1m'))} / 1M znaků"
        elif pricing.get("inputPer1m") is None and pricing.get("outputPer1m") is None:
            price_cell = "mimo tokeny, viz poznámka"
        else:
            price_cell = f"{fmt_price(pricing.get('inputPer1m'))} / {fmt_price(pricing.get('outputPer1m'))}"
        rows.append([
            Paragraph(f"<b>{esc(m.get('canonicalName'))}</b><br/>"
                      f"<font color=\"#5A6577\">{esc(m.get('id'))}</font>", st["cell_small"]),
            Paragraph(fmt_int(m.get("contextWindowTokens")), st["cell_small"]),
            Paragraph(esc(price_cell), st["cell_small"]),
            Paragraph(esc(ch_label), st["cell_small"]),
            Paragraph(esc(" · ".join(caps_present(entry))) or "—", st["cell_small"]),
        ])
    story.append(styled_table(
        rows, [width * 0.30, width * 0.13, width * 0.18, width * 0.09, width * 0.30]))

    # --- 3. Ceny a kontext ---------------------------------------------------
    story.append(Paragraph("3 · Ceny a velikost kontextu", st["h1"]))
    api_active = [e for e in active if price_of(e).get("channel", "API") == "API"]
    cheapest = sorted(api_active, key=lambda e: (
        price_of(e).get("inputPer1m") if price_of(e).get("inputPer1m") is not None else 1e18,
        price_of(e).get("outputPer1m") if price_of(e).get("outputPer1m") is not None else 1e18,
        (model_of(e).get("canonicalName") or "").casefold()))[:8]
    story.append(Paragraph("Nejlevnější aktivní API modely (podle ceny vstupu)", st["h2"]))
    rows = [head_row(["Model", "Vstup $/1M", "Výstup $/1M"], st)]
    for entry in cheapest:
        m = model_of(entry)
        pricing = price_of(entry)
        rows.append([
            Paragraph(f"<b>{esc(m.get('canonicalName'))}</b> "
                      f"<font color=\"#5A6577\">({esc(m.get('provider'))})</font>", st["cell"]),
            Paragraph(fmt_price(pricing.get("inputPer1m")), st["cell"]),
            Paragraph(fmt_price(pricing.get("outputPer1m")), st["cell"])])
    story.append(styled_table(rows, [width * 0.56, width * 0.22, width * 0.22],
                              align_right_from=1))
    story.append(Paragraph(
        "Lokální modely se v cenovém žebříčku neuvádějí, protože jejich cena "
        "0 $ znamená běh na vlastním hardwaru, nikoli bezplatné API. U placených "
        "modelů rozhoduje o nákladech hlavně objem vstupních tokenů, proto je "
        "řazení podle vstupu.", st["small"]))

    largest_ctx = sorted(active, key=lambda e: (
        -(model_of(e).get("contextWindowTokens") or 0),
        (model_of(e).get("canonicalName") or "").casefold()))[:8]
    story.append(Paragraph("Největší kontextové okno u aktivních modelů", st["h2"]))
    rows = [head_row(["Model", "Kontext (tokenů)", "Max. výstup (tokenů)"], st)]
    for entry in largest_ctx:
        m = model_of(entry)
        rows.append([
            Paragraph(f"<b>{esc(m.get('canonicalName'))}</b> "
                      f"<font color=\"#5A6577\">({esc(m.get('provider'))})</font>", st["cell"]),
            Paragraph(fmt_int(m.get("contextWindowTokens")), st["cell"]),
            Paragraph(fmt_int(m.get("maxOutputTokens")), st["cell"])])
    story.append(styled_table(rows, [width * 0.56, width * 0.22, width * 0.22],
                              align_right_from=1))
    story.append(Paragraph(
        "Velké kontextové okno se hodí pro dlouhé dokumenty, rozsáhlé kódové "
        "základny a práci s celými projektovými repozitáři v jednom požadavku.", st["small"]))

    # --- 4. Schopnosti, provoz a metriky -------------------------------------
    story.append(Paragraph("4 · Schopnosti, provoz a známé metriky", st["h1"]))
    local_active = [e for e in active if price_of(e).get("channel") == "LOCAL"]
    story.append(Paragraph("Lokální běh bez API klíče", st["h2"]))
    if local_active:
        for entry in local_active:
            m = model_of(entry)
            story.append(Paragraph(
                f"<b>{esc(m.get('canonicalName'))}</b> ({esc(m.get('provider'))}) – "
                f"{esc(m.get('subscriptionTier') or 'lokální runtime')}. "
                f"{esc(m.get('recommendedUse') or '')}", st["bullet"], bulletText="•"))
    else:
        story.append(Paragraph("Katalog aktuálně neuvádí žádný lokální model.", st["body"]))
    story.append(Paragraph(
        "Lokální modely jsou vhodné tam, kde data nesmějí opustit zařízení nebo "
        "síť (Ollama / llama.cpp / vLLM) a kde stačí výkon vlastního hardwaru.", st["body"]))

    multimodal = [e for e in active if all(
        caps_of(e).get(k) is True for k in ("vision", "audioIn", "toolUse"))]
    if multimodal:
        story.append(Paragraph(
            "<b>Obrázek, zvuk i nástroje dohromady</b> umí u aktivních modelů: " +
            ", ".join(esc(model_of(e).get("canonicalName")) for e in multimodal) + ".", st["body"]))
    reasoning = [e for e in active if caps_of(e).get("reasoningTokens") is True]
    if reasoning:
        story.append(Paragraph(
            f"<b>Režim uvažování</b> (reasoning tokeny) uvádí katalog u "
            f"{len(reasoning)} aktivních modelů: " +
            ", ".join(esc(model_of(e).get("canonicalName")) for e in reasoning) + ".", st["body"]))
    zdr_active = [e for e in active if model_of(e).get("zdrAvailable")]
    if zdr_active:
        story.append(Paragraph(
            "<b>Režim bez uchování dat (ZDR)</b> je u aktivních modelů uveden u: " +
            ", ".join(esc(model_of(e).get("canonicalName")) for e in zdr_active) + ".", st["body"]))
    if open_active:
        story.append(Paragraph(
            f"Otevřené váhy má {len(open_active)} aktivních modelů: " +
            ", ".join(esc(model_of(e).get("canonicalName")) for e in open_active) + ".", st["body"]))

    metric_defs = [
        ("arenaEloOverall", "Arena Elo (celkem)", "max", ""),
        ("arenaEloCoding", "Arena Elo (kódování)", "max", ""),
        ("arenaEloHard", "Arena Elo (náročné úlohy)", "max", ""),
        ("gpqaDiamond", "GPQA Diamond", "max", "%"),
        ("sweBenchVerified", "SWE-bench Verified", "max", "%"),
        ("liveCodeBench", "LiveCodeBench", "max", "%"),
        ("medianTps", "Nejvyšší medián rychlosti", "max", " tok/s"),
        ("medianTtftMs", "Nejnižší medián TTFT (první token)", "min", " ms"),
    ]
    story.append(Paragraph("Nejlepší zveřejněná hodnota u aktivních modelů", st["h2"]))
    rows = [head_row(["Metrika", "Model", "Hodnota"], st)]
    for key, label, mode, suffix in metric_defs:
        valued = [(scores_of(e).get(key), e) for e in active
                  if scores_of(e).get(key) is not None]
        if not valued:
            continue
        value, entry = (max if mode == "max" else min)(valued, key=lambda p: p[0])
        rendered = (fmt_num(value) + " %") if suffix == "%" else f"{fmt_num(value)}{suffix}"
        rows.append([
            Paragraph(esc(label), st["cell"]),
            Paragraph(f"<b>{esc(model_of(entry).get('canonicalName'))}</b> "
                      f"<font color=\"#5A6577\">({esc(model_of(entry).get('provider'))})</font>", st["cell"]),
            Paragraph(f"<b>{esc(rendered)}</b>", st["cell"])])
    if len(rows) > 1:
        story.append(styled_table(rows, [width * 0.36, width * 0.42, width * 0.22]))
    story.append(Paragraph(
        "Katalog uvádí pouze metriky, které poskytovatelé zveřejnili, a u každého "
        "modelu je zdroj této hodnoty uveden v jeho kartě (kapitola 7). Absence "
        "hodnoty neznamená špatný výkon, pouze to, že ji zdroj neuvádí. Porovnání "
        "mezi poskytovateli navíc závisí na metodice benchmarku.", st["small"]))

    # --- 5. Srovnání modelů -----------------------------------------------------
    story.append(Paragraph("5 · Srovnání modelů", st["h1"]))
    story.append(Paragraph(
        "Následující tabulky staví modely přímo vedle sebe. Hodnoty pocházejí "
        "z katalogových polí <i>officialScores</i>, <i>pricing</i> a <i>model</i>; "
        "„—“ znamená, že katalog pro daný model hodnotu neuvádí (poskytovatel ji "
        "nezveřejnil), nikoli nulový výkon. Tabulky metrik zahrnují i vyřazené "
        "modely (jsou označené), cenová tabulka se týká jen aktivních API modelů.", st["body"]))

    story.append(Paragraph("5.1 · Oficiální metriky: Arena Elo", st["h2_flow"]))
    arena_keys = ["arenaEloOverall", "arenaEloCoding", "arenaEloHard", "arenaEloMath"]
    arena_entries = [e for e in models if any(scores_of(e).get(k) is not None for k in arena_keys)]
    arena_entries.sort(key=lambda e: (
        -(scores_of(e).get("arenaEloOverall") or -1),
        -(scores_of(e).get("arenaEloCoding") or -1),
        (model_of(e).get("canonicalName") or "").casefold()))
    if arena_entries:
        rows = [head_row(["Model", "Celkem", "Kódování", "Náročné úlohy", "Matematika"], st)]
        for entry in arena_entries:
            s = scores_of(entry)
            rows.append([name_cell(entry, st, with_status=True)] +
                        [Paragraph(num_cell(s.get(k)), st["cell_small"]) for k in arena_keys])
        story.append(styled_table(
            rows, [width * 0.40, width * 0.15, width * 0.15, width * 0.15, width * 0.15],
            align_right_from=1))
    story.append(Paragraph(
        "Arena Elo je relativní hodnocení z veřejného hlasování (LMArena); "
        "čím vyšší číslo, tím lepší umístění. Řazeno podle sloupce Celkem.", st["small"]))

    story.append(Paragraph("5.2 · Oficiální benchmarky: kódování a znalosti", st["h2_flow"]))
    bench_defs = [
        ("sweBenchVerified", "SWE-bench Verified"),
        ("liveCodeBench", "LiveCode Bench"),
        ("gpqaDiamond", "GPQA Diamond"),
        ("math500", "MATH-500"),
        ("ruler128k", "RULER 128k"),
    ]
    bench_entries = [e for e in models
                     if any(scores_of(e).get(k) is not None for k, _ in bench_defs)]
    bench_entries.sort(key=lambda e: (
        -(scores_of(e).get("gpqaDiamond") or -1),
        -(scores_of(e).get("sweBenchVerified") or -1),
        (model_of(e).get("canonicalName") or "").casefold()))
    if bench_entries:
        rows = [head_row(["Model"] + [label for _, label in bench_defs], st)]
        for entry in bench_entries:
            s = scores_of(entry)
            rows.append([name_cell(entry, st, with_status=True)] +
                        [Paragraph(pct_cell(s.get(k)), st["cell_small"]) for k, _ in bench_defs])
        story.append(styled_table(
            rows, [width * 0.30] + [width * 0.14] * 5, align_right_from=1))
    story.append(Paragraph(
        "SWE-bench Verified a LiveCodeBench měří kódování, GPQA Diamond vědecké "
        "znalosti a uvažování, MATH-500 matematiku a RULER práci s dlouhým "
        "kontextem. Většina modelů má uvedenou jen část metrik, proto tabulku "
        "čtěte po sloupcích, ne jako jediné celkové pořadí. Řazeno podle GPQA.", st["small"]))

    story.append(Paragraph("5.3 · Rychlost odezvy", st["h2_flow"]))
    speed_entries = [e for e in models if scores_of(e).get("medianTps") is not None
                     or scores_of(e).get("medianTtftMs") is not None]
    speed_entries.sort(key=lambda e: (
        -(scores_of(e).get("medianTps") or -1),
        scores_of(e).get("medianTtftMs") if scores_of(e).get("medianTtftMs") is not None else 1e18,
        (model_of(e).get("canonicalName") or "").casefold()))
    if speed_entries:
        rows = [head_row(["Model", "Medián rychlosti (tok/s)", "Medián TTFT (ms)"], st)]
        for entry in speed_entries:
            s = scores_of(entry)
            rows.append([name_cell(entry, st, with_status=True),
                         Paragraph(num_cell(s.get("medianTps")), st["cell_small"]),
                         Paragraph(num_cell(s.get("medianTtftMs")), st["cell_small"])])
        story.append(styled_table(rows, [width * 0.50, width * 0.25, width * 0.25],
                                  align_right_from=1))
    story.append(Paragraph(
        "Tok/s udává rychlost generování, TTFT (time to first token) čekání na "
        "první odpověď v milisekundách. Obě hodnoty závisí na poskytovateli "
        "a zátěži služby, katalog přebírá mediány ze svých zdrojů. Řazeno podle tok/s.", st["small"]))

    story.append(Paragraph("5.4 · Cena a kontext vedle sebe (aktivní API modely)", st["h2_flow"]))
    api_sorted = sorted(api_active, key=lambda e: (
        price_of(e).get("inputPer1m") if price_of(e).get("inputPer1m") is not None else 1e18,
        price_of(e).get("outputPer1m") if price_of(e).get("outputPer1m") is not None else 1e18,
        (model_of(e).get("canonicalName") or "").casefold()))
    if api_sorted:
        rows = [head_row(["Model", "Vstup $/1M", "Výstup $/1M", "Kontext", "Max. výstup"], st)]
        for entry in api_sorted:
            m = model_of(entry)
            pricing = price_of(entry)
            rows.append([
                Paragraph(f"<b>{esc(m.get('canonicalName'))}</b> "
                          f"<font color=\"#5A6577\">({esc(m.get('provider'))})</font>", st["cell_small"]),
                Paragraph(fmt_price(pricing.get("inputPer1m")), st["cell_small"]),
                Paragraph(fmt_price(pricing.get("outputPer1m")), st["cell_small"]),
                Paragraph(fmt_int(m.get("contextWindowTokens")), st["cell_small"]),
                Paragraph(fmt_int(m.get("maxOutputTokens")), st["cell_small"])])
        story.append(styled_table(
            rows, [width * 0.36, width * 0.16, width * 0.16, width * 0.16, width * 0.16],
            align_right_from=1))
    story.append(Paragraph(
        "Úplné cenové srovnání aktivních API modelů seřazené od nejlevnějšího "
        "vstupu. Lokální modely tu chybí, protože jejich cena 0 $ není API cena "
        "(viz kapitola 4). U hlasových modelů ElevenLabs je vstupní cena za 1M znaků "
        "(TTS); Scribe v3 má cenu za hodinu audia, proto má v tabulce „—“. "
        "Cache ceny u jednotlivých modelů uvádějí jejich karty v kapitole 7.", st["small"]))

    story.append(Paragraph("5.5 · Technické srovnání: parametry a architektura", st["h2_flow"]))
    sized_entries = [e for e in models if model_of(e).get("parameterCountB") is not None]
    sized_entries.sort(key=lambda e: (
        -(model_of(e).get("parameterCountB") or 0),
        (model_of(e).get("canonicalName") or "").casefold()))
    if sized_entries:
        rows = [head_row(["Model", "Parametry (mld.)", "Architektura", "Otevřené váhy"], st)]
        for entry in sized_entries:
            m = model_of(entry)
            arch = "MoE" if m.get("architectureType") == "MOE" else "Dense"
            rows.append([
                name_cell(entry, st, with_status=True),
                Paragraph(fmt_num(m.get("parameterCountB")), st["cell_small"]),
                Paragraph(arch, st["cell_small"]),
                Paragraph("ano" if m.get("isOpenWeights") else "ne", st["cell_small"])])
        story.append(styled_table(rows, [width * 0.44, width * 0.20, width * 0.18, width * 0.18],
                                  align_right_from=1))
    story.append(Paragraph(
        "Počet parametrů zveřejňují jen někteří poskytovatelé (zejména u "
        "otevřených modelů), proto tabulka obsahuje jen modely s uvedenou "
        "hodnotou. U MoE modelů jde o celkový počet parametrů, aktivních je "
        "vždy jen část z nich. Zbytek modelů má v kartách u parametrů „—“.", st["small"]))

    story.append(Paragraph("5.6 · Srovnání podle použití", st["h2_flow"]))
    story.append(Paragraph(
        "Zařazení vychází ze štítků a schopností uvedených u aktivních modelů "
        "v katalogu. Jedna kategorie nemíní pořadí kvality – říká jen, pro co "
        "se model podle katalogu hodí. Detaily a omezení jednotlivých modelů "
        "uvádějí jejich karty v kapitole 7.", st["body"]))

    def has_tag(entry: dict, tag: str) -> bool:
        return tag in (model_of(entry).get("tags") or [])

    def cap_is(entry: dict, key: str) -> bool:
        return caps_of(entry).get(key) is True

    use_categories = [
        ("Kódování", lambda e: has_tag(e, "Kódování")),
        ("Obrázky a zvuk (vize + audio)", lambda e: cap_is(e, "vision") and cap_is(e, "audioIn")),
        ("Nástroje (function calling)", lambda e: cap_is(e, "toolUse")),
        ("Režim uvažování", lambda e: cap_is(e, "reasoningTokens")),
        ("Dlouhý kontext (≥ 1 000 000 tokenů)",
         lambda e: (model_of(e).get("contextWindowTokens") or 0) >= 1_000_000),
        ("Lokální běh bez API klíče", lambda e: price_of(e).get("channel") == "LOCAL"),
        ("Nízká cena (štítek „Levný“)", lambda e: has_tag(e, "Levný")),
        ("Čeština (štítek v katalogu)", lambda e: has_tag(e, "Čeština")),
        ("Rychlá odezva (štítek „Rychlý“)", lambda e: has_tag(e, "Rychlý")),
        ("Otevřené váhy", lambda e: bool(model_of(e).get("isOpenWeights"))),
    ]
    rows = [head_row(["Kategorie použití", "Aktivní modely"], st)]
    for label, predicate in use_categories:
        names = [esc(model_of(e).get("canonicalName")) for e in active if predicate(e)]
        names.sort(key=str.casefold)
        if names:
            rows.append([
                Paragraph(f"<b>{esc(label)}</b> ({len(names)})", st["cell_small"]),
                Paragraph(", ".join(names), st["cell_small"])])
    if len(rows) > 1:
        story.append(styled_table(rows, [width * 0.32, width * 0.68]))

    story.append(Paragraph("5.7 · Oficiální zdroje metrik a cen", st["h2_flow"]))
    story.append(Paragraph(
        "U každého modelu katalog uvádí, odkud přebírá metriky a ceny a k jakému "
        "datu. Tato tabulka je index těchto zdrojů; stejný údaj najdete "
        "v kartě konkrétního modelu v kapitole 7.", st["body"]))
    rows = [head_row(["Model", "Poskytovatel", "Zdroj (sourceUpdatedAt)"], st)]
    for entry in provider_sort(models):
        m = model_of(entry)
        source = scores_of(entry).get("sourceUpdatedAt") or "—"
        rows.append([
            Paragraph(f"<b>{esc(m.get('canonicalName'))}</b>"
                      + (" <font color=\"#B02A37\">vyřazený</font>" if not is_active(entry) else ""),
                      st["cell_small"]),
            Paragraph(esc(m.get("provider")), st["cell_small"]),
            Paragraph(esc(source), st["cell_small"])])
    story.append(styled_table(rows, [width * 0.27, width * 0.16, width * 0.57]))

    # --- 6. Vyřazené modely ----------------------------------------------------
    story.append(Paragraph("6 · Vyřazené modely", st["h1"]))
    if deprecated:
        rows = [head_row(["Model", "Poskytovatel", "Důvod a nástupce"], st)]
        for entry in sorted(deprecated, key=lambda e: (
                (model_of(e).get("provider") or "").casefold(),
                (model_of(e).get("canonicalName") or "").casefold())):
            m = model_of(entry)
            reason = m.get("accessNote") or m.get("recommendedUse") or "—"
            rows.append([
                Paragraph(f"<b>{esc(m.get('canonicalName'))}</b><br/>"
                          f"<font color=\"#5A6577\">{esc(m.get('id'))}</font>", st["cell_small"]),
                Paragraph(esc(m.get("provider")), st["cell_small"]),
                Paragraph(esc(reason), st["cell_small"])])
        story.append(styled_table(rows, [width * 0.26, width * 0.15, width * 0.59]))
    else:
        story.append(Paragraph("Katalog aktuálně neeviduje žádný vyřazený model.", st["body"]))
    story.append(Paragraph(
        "Vyřazené modely nejsou z katalogu mazány právě proto, aby šlo dohledat, "
        "proč zmizely z nabídky a jaký model je doporučené nahradit.", st["small"]))

    # --- 7. Karty modelů -------------------------------------------------------
    story.append(Paragraph("7 · Karty jednotlivých modelů", st["h1"]))
    story.append(Paragraph(
        "Detailní údaje ke každému modelu přesně tak, jak je uvádí katalog: "
        "vybrané použití, silné a slabé stránky, způsob přístupu, aktuální cenu "
        "a zveřejněné metriky včetně zdroje. Řazeno podle poskytovatele.", st["body"]))
    for provider_name, group in providers:
        g_active = sum(1 for e in group if is_active(e))
        story.append(Paragraph(
            f"{esc(provider_name)} "
            f"<font color=\"#5A6577\">({g_active} aktivních, "
            f"{len(group) - g_active} vyřazených)</font>", st["h2"]))
        ordered = sorted(group, key=lambda e: (
            0 if is_active(e) else 1,
            (model_of(e).get("canonicalName") or "").casefold()))
        for entry in ordered:
            story.append(model_card(entry, width, st))
            story.append(Spacer(1, 7))

    # --- Závěr -----------------------------------------------------------------
    story.append(Paragraph("8 · Zdroje, aktuálnost a použití katalogu", st["h1"]))
    story.append(Paragraph(
        "Katalog je kurátorovaný ručně a odráží veřejně dostupné údaje "
        "poskytovatelů k uvedeným datům. Ceny, benchmarky a dostupnost "
        "v předplatných se mohou měnit; u každého modelu je uveden zdroj "
        "a datum (<i>sourceUpdatedAt</i>), podle kterého lze aktuálnost posoudit. "
        "Aplikace katalog používá pro rozhodování o vhodném modelu, ale "
        "nenahrazuje smluvní podmínky jednotlivých poskytovatelů.", st["body"]))
    for text in [
        "<b>Nový model:</b> přidejte záznam do <b>src/curated.json</b> a přestavte "
        "distribuční soubory skriptem <b>scripts/build_catalog.py</b>.",
        "<b>Změna ceny nebo metriky:</b> aktualizujte hodnotu i její zdroj a datum "
        "v <i>sourceUpdatedAt</i> – bez zdroje katalog hodnotu neuvádí.",
        "<b>Vyřazený model:</b> nemažte jej, nastavte <i>lifecycleStatus</i> na "
        "DEPRECATED (případně UNAVAILABLE) a důvod s nástupcem uveďte v <i>accessNote</i>.",
        "<b>Tento přehled:</b> po každé změně zdroje přegenerujte příkazem "
        "<b>python3 scripts/build_report.py</b> (vyžaduje reportlab) a commitněte "
        "jej společně se zdrojem. Kontrola shody: <b>python3 scripts/build_report.py --check</b>.",
    ]:
        story.append(Paragraph(text, st["bullet"], bulletText="•"))
    story.append(Spacer(1, 6))
    story.append(HRFlowable(width="100%", thickness=0.6, color=LINE, spaceAfter=5))
    story.append(Paragraph(
        f"Zdroj: veřejný kurátorovaný katalog llm-connect-catalog · "
        f"verze {esc(data.get('version', 'catalog.v1'))} · data platná k {generated} · "
        f"{len(models)} modelů ({len(active)} aktivních, {len(deprecated)} vyřazených). "
        "Tento přehled vygeneroval scripts/build_report.py ze src/curated.json.", st["foot"]))

    return story, active, deprecated


def make_subject(data: dict, active: list, deprecated: list) -> str:
    return (f"models={len(data.get('models') or [])} active={len(active)} "
            f"deprecated={len(deprecated)} generatedAt={data.get('generatedAt')} "
            f"version={data.get('version', 'catalog.v1')}")


def build_pdf(data: dict, out_path: Path) -> str:
    st = styles()
    models = data.get("models") or []
    active = [e for e in models if is_active(e)]
    deprecated = [e for e in models if not is_active(e)]
    subject = make_subject(data, active, deprecated)
    story, active, deprecated = build_story(data, st, A4[0] - 36 * mm)

    def on_page(canvas, doc, first: bool = False) -> None:
        canvas.saveState()
        canvas.setFont(REG, 7.5)
        canvas.setFillColor(GREY)
        if not first:
            canvas.drawString(18 * mm, A4[1] - 13 * mm,
                              "LLM Connect – přehled katalogu modelů")
            canvas.drawRightString(
                A4[0] - 18 * mm, A4[1] - 13 * mm,
                f"{data.get('version', 'catalog.v1')} · {fmt_date(data.get('generatedAt'))}")
            canvas.setStrokeColor(LINE)
            canvas.setLineWidth(0.5)
            canvas.line(18 * mm, A4[1] - 15 * mm, A4[0] - 18 * mm, A4[1] - 15 * mm)
        canvas.setStrokeColor(LINE)
        canvas.line(18 * mm, 14 * mm, A4[0] - 18 * mm, 14 * mm)
        canvas.drawCentredString(A4[0] / 2, 10.5 * mm, f"Strana {doc.page}")
        canvas.drawString(18 * mm, 10.5 * mm, "llm-connect-catalog")
        canvas.drawRightString(A4[0] - 18 * mm, 10.5 * mm, "prehled-katalogu.pdf")
        canvas.restoreState()

    doc_kwargs = dict(
        title="LLM Connect – přehled katalogu modelů",
        author="LLM Connect katalog (llm-connect-catalog)",
        subject=subject,
        keywords="LLM, katalog modelů, LLM Connect, ceny API, schopnosti modelů",
    )
    try:
        doc = BaseDocTemplate(str(out_path), pagesize=A4, invariant=1, **doc_kwargs)
    except TypeError:
        doc = BaseDocTemplate(str(out_path), pagesize=A4, **doc_kwargs)
    frame = Frame(18 * mm, 17 * mm, A4[0] - 36 * mm, A4[1] - 17 * mm - 17 * mm)
    doc.addPageTemplates([
        PageTemplate(id="first", frames=[frame],
                     onPage=lambda c, d: on_page(c, d, first=True)),
        PageTemplate(id="later", frames=[frame],
                     onPage=lambda c, d: on_page(c, d, first=False)),
    ])
    # First page uses the "first" template; from page 2 on the "later" one.
    story.insert(0, NextPageTemplate("later"))
    doc.build(story)
    return subject


def check_pdf(data: dict, pdf_path: Path) -> int:
    if not pdf_path.exists():
        print(f"ERROR: PDF neexistuje: {pdf_path}", file=sys.stderr)
        return 1
    models = data.get("models") or []
    active = [e for e in models if is_active(e)]
    deprecated = [e for e in models if not is_active(e)]
    expected = make_subject(data, active, deprecated)
    raw = pdf_path.read_bytes().decode("latin-1", errors="ignore")
    match = re.search(r"/Subject\s*\(([^)]*)\)", raw)
    if not match:
        print("ERROR: v PDF se nenašlo metadata Subject; přegenerujte přehled "
              "skriptem build_report.py.", file=sys.stderr)
        return 1
    if match.group(1).strip() != expected:
        print(f"ERROR: přehled neodpovídá src/curated.json\n"
              f"  PDF: {match.group(1).strip()}\n  src: {expected}\n"
              f"Přegenerujte: python3 scripts/build_report.py", file=sys.stderr)
        return 1
    print(f"check ok: {pdf_path} odpovídá src/curated.json ({expected})")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", default="src/curated.json", help="curated source JSON")
    parser.add_argument("--out", default="prehled-katalogu.pdf", help="output PDF path")
    parser.add_argument("--check", action="store_true",
                        help="only verify the committed PDF matches --src (metadata Subject)")
    args = parser.parse_args()

    data = json.loads(Path(args.src).read_text(encoding="utf-8"))
    if not isinstance(data.get("models"), list) or not data["models"]:
        print("ERROR: src neobsahuje žádný model", file=sys.stderr)
        return 1
    if args.check:
        return check_pdf(data, Path(args.out))
    subject = build_pdf(data, Path(args.out))
    print(f"report: {args.out} ({subject})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
