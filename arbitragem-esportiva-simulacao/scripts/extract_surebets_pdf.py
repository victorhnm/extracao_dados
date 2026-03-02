#!/usr/bin/env python3
"""Extract surebet opportunities from PDF files into normalized JSON.

This script is intentionally heuristic-driven because bookmaker PDFs vary a lot.
It favors deterministic normalization over fragile deep inference.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any


EVENT_PATTERN = re.compile(
    r"(?P<a>[A-Za-z0-9 .&'()_/-]{2,}?)\s*(?:vs|x)\s*(?P<b>[A-Za-z0-9 .&'()_/-]{2,})",
    re.IGNORECASE,
)
ODD_INLINE_PATTERN = re.compile(
    r"(?P<casa>[A-Za-z0-9 ._()/:-]{2,40})\s*(?:\||:|-)+\s*(?P<selecao>[^@\n]{2,80}?)\s*@\s*(?P<odd>\d+[.,]\d+)",
    re.IGNORECASE,
)
ODD_TEXT_PATTERN = re.compile(
    r"(?P<casa>[A-Za-z0-9 ._()/:-]{2,40})\s+(?P<selecao>[^\n]{2,80}?)\s+(?:odd|odds)\s*(?P<odd>\d+[.,]\d+)",
    re.IGNORECASE,
)
FALLBACK_ODD_PATTERN = re.compile(r"\b([1-9]\d?(?:[.,]\d{1,3})?)\b")
PROFIT_PATTERN = re.compile(
    r"(?:lucro\s*bruto|profit)\s*%?\s*[:=]?\s*([+-]?\d+(?:[.,]\d+)?)",
    re.IGNORECASE,
)
DATE_TIME_PATTERNS = [
    re.compile(r"\b\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2}\b"),
    re.compile(r"\b\d{2}/\d{2}/\d{2}\s+\d{2}:\d{2}\b"),
    re.compile(r"\b\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}\b"),
    re.compile(r"\b\d{2}/\d{2}\s+\d{2}:\d{2}\b"),
    re.compile(r"\b\d{2}:\d{2}\b"),
]


def parse_number(value: str | None) -> float | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    cleaned = cleaned.replace("R$", "").replace("$", "")
    cleaned = cleaned.replace(" ", "")
    # If both separators exist, assume '.' is thousand and ',' is decimal for BR format.
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    else:
        cleaned = cleaned.replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def normalize_whitespace(text: str) -> str:
    lines = []
    for raw in text.splitlines():
        line = " ".join(raw.strip().split())
        if line:
            lines.append(line)
    return "\n".join(lines)


def extract_text_with_pypdf(pdf_path: Path) -> str | None:
    try:
        from pypdf import PdfReader  # type: ignore
    except Exception:
        return None

    reader = PdfReader(str(pdf_path))
    chunks: list[str] = []
    for page in reader.pages:
        page_text = page.extract_text() or ""
        if page_text.strip():
            chunks.append(page_text)
    return "\n".join(chunks) if chunks else None


def extract_text_with_pypdf2(pdf_path: Path) -> str | None:
    try:
        from PyPDF2 import PdfReader  # type: ignore
    except Exception:
        return None

    reader = PdfReader(str(pdf_path))
    chunks: list[str] = []
    for page in reader.pages:
        page_text = page.extract_text() or ""
        if page_text.strip():
            chunks.append(page_text)
    return "\n".join(chunks) if chunks else None


def extract_text_with_pdftotext(pdf_path: Path) -> str | None:
    cmd = ["pdftotext", "-layout", str(pdf_path), "-"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    except Exception:
        return None
    output = result.stdout or ""
    return output if output.strip() else None


def extract_text(pdf_path: Path) -> tuple[str, str]:
    for engine_name, extractor in (
        ("pypdf", extract_text_with_pypdf),
        ("PyPDF2", extract_text_with_pypdf2),
        ("pdftotext", extract_text_with_pdftotext),
    ):
        text = extractor(pdf_path)
        if text:
            return engine_name, normalize_whitespace(text)

    raise RuntimeError(
        "Nao foi possivel extrair texto do PDF. Instale pypdf/PyPDF2 ou pdftotext."
    )


def find_first_match(patterns: list[re.Pattern[str]], block: str) -> str | None:
    for pattern in patterns:
        match = pattern.search(block)
        if match:
            return match.group(0)
    return None


def guess_esporte(block_lower: str) -> str | None:
    hints = {
        "futebol": "Futebol",
        "soccer": "Futebol",
        "basquete": "Basquete",
        "basket": "Basquete",
        "esports": "eSports",
        "e-sports": "eSports",
        "tenis": "Tenis",
        "tennis": "Tenis",
    }
    for token, sport in hints.items():
        if token in block_lower:
            return sport
    return None


def parse_named_field(block: str, field_names: list[str]) -> str | None:
    joined = "|".join(re.escape(name) for name in field_names)
    pattern = re.compile(rf"(?:{joined})\s*[:|-]\s*([^\n]+)", re.IGNORECASE)
    match = pattern.search(block)
    if not match:
        return None
    return match.group(1).strip()


def parse_market(block: str) -> str | None:
    named = parse_named_field(block, ["mercado", "market"])
    if named:
        return named

    keyword_lines = (
        "resultado",
        "handicap",
        "escanteio",
        "gols",
        "finaliz",
        "chutes a gol",
        "cartoes",
        "over/under",
        "totais",
        "pontos por equipe",
        "quarto",
        "periodo",
    )
    for line in block.splitlines():
        lower = line.lower()
        if any(keyword in lower for keyword in keyword_lines):
            return line.strip()
    return None


def parse_event(block: str) -> str | None:
    for line in block.splitlines():
        match = EVENT_PATTERN.search(line)
        if match:
            left = " ".join(match.group("a").split())
            right = " ".join(match.group("b").split())
            return f"{left} vs {right}"
    return None


def parse_profit_pct(block: str) -> float | None:
    match = PROFIT_PATTERN.search(block)
    if not match:
        return None
    return parse_number(match.group(1))


def parse_start_time(block: str) -> str | None:
    value = find_first_match(DATE_TIME_PATTERNS, block)
    return value.strip() if value else None


def parse_line_value(block: str) -> str | None:
    return parse_named_field(block, ["linha", "line", "spread"])


def parse_bookmakers(block: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []

    stake_max_by_house: dict[str, float] = {}
    global_stake_max: float | None = None

    for line in block.splitlines():
        lower = line.lower()
        if "max" in lower or "limite" in lower:
            num_match = re.search(r"([0-9][0-9.,]*)", line)
            value = parse_number(num_match.group(1)) if num_match else None
            if value is None:
                continue
            house_match = re.match(r"^([A-Za-z0-9 ._()/:-]{2,40})", line)
            if house_match and ("max" in lower or "limite" in lower):
                stake_max_by_house[house_match.group(1).strip().lower()] = value
            else:
                global_stake_max = value

    for pattern in (ODD_INLINE_PATTERN, ODD_TEXT_PATTERN):
        for match in pattern.finditer(block):
            house = " ".join(match.group("casa").split())
            selection = " ".join(match.group("selecao").split())
            odd = parse_number(match.group("odd"))
            if odd is None or odd <= 1.0:
                continue

            house_key = house.lower()
            stake_max = stake_max_by_house.get(house_key, global_stake_max)
            confidence = "confirmado" if house_key in stake_max_by_house else "desconhecida"

            entries.append(
                {
                    "casa": house,
                    "selecao": selection,
                    "odd": round(odd, 4),
                    "stake": None,
                    "stake_max": stake_max,
                    "confianca_limite": confidence,
                }
            )

    if len(entries) >= 2:
        return deduplicate_bookmakers(entries)

    # Fallback when structured bookmaker lines are not available.
    odds: list[float] = []
    for match in FALLBACK_ODD_PATTERN.finditer(block):
        odd = parse_number(match.group(1))
        if odd is None:
            continue
        if 1.01 <= odd <= 50:
            odds.append(odd)

    unique_odds: list[float] = []
    for odd in odds:
        if odd not in unique_odds:
            unique_odds.append(odd)

    for idx, odd in enumerate(unique_odds[:4], start=1):
        entries.append(
            {
                "casa": f"CasaDesconhecida{idx}",
                "selecao": f"Lado {idx}",
                "odd": round(odd, 4),
                "stake": None,
                "stake_max": None,
                "confianca_limite": "desconhecida",
            }
        )

    return entries


def deduplicate_bookmakers(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, str, float]] = set()
    for entry in entries:
        key = (
            entry["casa"].strip().lower(),
            entry["selecao"].strip().lower(),
            float(entry["odd"]),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(entry)
    return deduped


def split_blocks(text: str) -> list[str]:
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return []

    event_indexes: list[int] = []
    for i, line in enumerate(lines):
        if EVENT_PATTERN.search(line):
            event_indexes.append(i)

    if not event_indexes:
        return ["\n".join(lines)]

    blocks: list[str] = []
    for pos, start_idx in enumerate(event_indexes):
        end_idx = event_indexes[pos + 1] if pos + 1 < len(event_indexes) else len(lines)
        block = "\n".join(lines[start_idx:end_idx]).strip()
        if block:
            blocks.append(block)
    return blocks


def build_opportunity(block: str, idx: int) -> dict[str, Any]:
    event = parse_event(block)
    sport = parse_named_field(block, ["esporte", "sport"]) or guess_esporte(block.lower())
    league = parse_named_field(block, ["liga", "league", "campeonato"])
    market = parse_market(block)
    line_value = parse_line_value(block)
    start_time = parse_start_time(block)
    profit_pct = parse_profit_pct(block)
    bookmakers = parse_bookmakers(block)

    missing_fields: list[str] = []
    if not event:
        missing_fields.append("evento")
    if not start_time:
        missing_fields.append("inicio_evento")
    if not market:
        missing_fields.append("mercado")
    if len([b for b in bookmakers if b.get("odd")]) < 2:
        missing_fields.append("odds")

    return {
        "opportunity_id": f"opp-{idx:03d}",
        "evento": event,
        "esporte": sport,
        "liga": league,
        "mercado": market,
        "linha": line_value,
        "inicio_evento": start_time,
        "lucro_bruto_pdf_pct": profit_pct,
        "bookmakers": bookmakers,
        "missing_fields": missing_fields,
        "raw_block": block,
    }


def build_payload(pdf_path: Path) -> dict[str, Any]:
    engine, text = extract_text(pdf_path)
    blocks = split_blocks(text)

    opportunities = [build_opportunity(block, idx + 1) for idx, block in enumerate(blocks)]

    return {
        "metadata": {
            "input_file": str(pdf_path),
            "extraction_engine": engine,
            "generated_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
            "raw_block_count": len(blocks),
        },
        "opportunities": opportunities,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Extract surebet opportunities from PDF")
    parser.add_argument("--input", required=True, help="Path to input PDF")
    parser.add_argument("--output", help="Optional output JSON path")
    parser.add_argument(
        "--pretty", action="store_true", help="Pretty-print JSON output (2 spaces)"
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    pdf_path = Path(args.input)

    if not pdf_path.exists():
        raise FileNotFoundError(f"Arquivo nao encontrado: {pdf_path}")

    payload = build_payload(pdf_path)
    indent = 2 if args.pretty else None
    json_text = json.dumps(payload, ensure_ascii=False, indent=indent)

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json_text + ("\n" if indent else ""), encoding="utf-8")
    else:
        print(json_text)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
