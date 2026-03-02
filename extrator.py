# extract_surebet_rows.py
# Python 3.10+
#
# Instale:
#   pip install pytesseract opencv-python pandas numpy pillow
#
# Você precisa instalar o Tesseract fora do pip:
# - Windows: https://github.com/UB-Mannheim/tesseract/wiki
# - Mac: brew install tesseract
# - Linux: sudo apt-get install tesseract-ocr tesseract-ocr-por
#
# Uso:
#   python extract_surebet_rows.py --input ./imgs --out out.tsv
#
# Saída: linhas TSV sem cabeçalho no formato (ordem fixa):
# SEMANA | DATA_APOSTA | HORA_APOSTA | DATA_EVENTO | HORA_EVENTO | CASA | CASA_AJUSTADA | ESPORTE
# EVENTO | MERCADO | SELECAO | LINHA | VALOR | ODD | RETORNO_POTENCIAL | STATUS
# RESULTADO | RETORNO_REAL | CASA_STATUS | LUCRO

import argparse
import os
import re
from datetime import datetime
from typing import List, Dict, Optional, Tuple

import cv2
import numpy as np
import pytesseract


# ==========================
# CONFIG
# ==========================
BOOKS = [
    "Betano", "Betnacional", "bet365", "Pinnacle", "KTO", "Unibet", "Novibet",
    "BetBoom", "PixBet", "EstrelaBet", "Stoiximan", "Blaze", "Bet7k", "Cassino",
    "Superbet", "BetWarrior", "Lotogreen", "PinBet"
]

SPORTS_HINTS = [
    ("Basquete", "Basquete"),
    ("NBA", "Basquete (NBA)"),
    ("NCAAB", "Basquete (NCAAB)"),
    ("Futebol", "Futebol"),
    ("Têni", "Tênis"),
    ("League of Legends", "eSports (LoL)"),
    ("LoL", "eSports (LoL)"),
    ("Dota 2", "eSports (Dota 2)"),
    ("Hóquei", "Hóquei"),
]

# Match: (2026-02-25 21:30 -03:00) or (2026-02-25 21:30)
RE_EVENT_DT = re.compile(r"(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2})")
RE_EVENT_DT_BR = re.compile(r"(\d{2}/\d{2}/\d{4})\s+(\d{2}:\d{2})")

# Odds like 1.869, 2.040, 3.15, 1.53
RE_ODD = re.compile(r"\b\d{1,2}\.\d{2,3}\b|\b\d{1,2},\d{2,3}\b")

# Stakes like 706.00, 550, 153.00, 49.00 (surebet usually uses dot)
RE_MONEY = re.compile(r"\b\d{1,4}(?:[.,]\d{2})?\b")

# Lines like 15.5 / 0.5 / 2.5 / -1.5
RE_LINE = re.compile(r"[-+]?\d{1,3}[.,]\d|[-+]?\d{1,3}")

# Odds followed by bullet status (filled/empty)
RE_ODD_BULLET = re.compile(r"(\d{1,2}[.,]\d{2,3})\s*([●○])")

# ==========================
# IMAGE / OCR
# ==========================
def preprocess(img_bgr: np.ndarray) -> np.ndarray:
    # Resize to improve OCR
    scale = 2.0
    img = cv2.resize(img_bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # Mild denoise
    gray = cv2.bilateralFilter(gray, 9, 75, 75)

    # Adaptive threshold
    thr = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                cv2.THRESH_BINARY, 31, 5)
    return thr


def ocr_text(img_bgr: np.ndarray, lang: str = "por+eng") -> str:
    img = preprocess(img_bgr)
    config = r"--oem 3 --psm 6"
    txt = pytesseract.image_to_string(img, lang=lang, config=config)
    # Normalize whitespace
    txt = re.sub(r"[ \t]+", " ", txt)
    txt = re.sub(r"\n{2,}", "\n", txt).strip()
    return txt


# ==========================
# PARSING HELPERS
# ==========================
def now_date_time() -> Tuple[str, str]:
    dt = datetime.now()
    return dt.strftime("%d/%m/%Y"), dt.strftime("%H:%M:%S")


def to_br_decimal(x: float) -> str:
    # 1.869 -> 1,869
    s = f"{x:.2f}"
    # Keep 3 decimals when needed
    return s.replace(".", ",")


def parse_event_datetime(text: str) -> Tuple[Optional[str], Optional[str]]:
    m = RE_EVENT_DT.search(text)
    if m:
        yyyy_mm_dd, hh_mm = m.group(1), m.group(2)
        d = datetime.strptime(yyyy_mm_dd, "%Y-%m-%d").strftime("%d/%m/%Y")
        return d, hh_mm

    m2 = RE_EVENT_DT_BR.search(text)
    if m2:
        return m2.group(1), m2.group(2)

    return None, None


def week_label(date_str: str) -> str:
    try:
        d = datetime.strptime(date_str, "%d/%m/%Y")
        wk = d.isocalendar().week
        return f"SEMANA {wk}"
    except Exception:
        return ""


def detect_sport(text: str) -> str:
    for needle, normalized in SPORTS_HINTS:
        if needle.lower() in text.lower():
            return normalized
    return "—"


def detect_event_name(text: str) -> str:
    # Heuristic: find line with " - " between teams or player name line above sport
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    # prefer lines that look like "Team A - Team B" or "A — B"
    for ln in lines:
        if " - " in ln and len(ln) < 80:
            return ln
        if " — " in ln and len(ln) < 80:
            return ln.replace(" — ", " - ")
    # fallback: first non-empty line
    return lines[0] if lines else "—"


def extract_books(text: str) -> List[str]:
    found = []
    low = text.lower()
    for b in BOOKS:
        if b.lower() in low:
            found.append(b)
    # dedupe preserving order
    out = []
    for b in found:
        if b not in out:
            out.append(b)
    return out


def extract_odds(text: str) -> List[str]:
    odds = RE_ODD.findall(text)
    # normalize comma to dot for computation later
    norm = []
    for o in odds:
        norm.append(o.replace(",", "."))
    return norm


def extract_stakes(text: str) -> List[str]:
    # surebet stake inputs are usually 2-4 digits, often with .00
    candidates = RE_MONEY.findall(text)
    # filter out odds-like small decimals and percent / time fragments by range
    stakes = []
    for c in candidates:
        v = c.replace(",", ".")
        try:
            f = float(v)
        except:
            continue
        if 10 <= f <= 50000 and f not in (2026.0, 2.0, 3.0):  # crude filters
            stakes.append(v)
    return stakes


def extract_casa_statuses(text: str) -> List[str]:
    statuses: List[str] = []
    for _, bullet in RE_ODD_BULLET.findall(text):
        if bullet == "●":
            statuses.append("Errada")
        elif bullet == "○":
            statuses.append("Certa")
    return statuses


def parse_market_selection_line(text: str) -> Tuple[str, str, str]:
    """
    Best-effort. For surebet screenshot, market & selection appear in left/right blocks:
    Example:
      "Acima 17.5 - chutes 1º o time"
      "Abaixo 17.5 - chutes 1º o time"
      "Total ≥21 ... ponto, rebote ou assistência"
      "H1(-2.5) 1º set"
    We'll just infer selection phrase and numeric line from that phrase.
    """
    low = text.lower()

    # try to capture common phrases in surebet UI
    # pick the first "Acima ..." or "Abaixo ..." or "Total ≥" or "H1(" / "H2("
    m = re.search(r"(acima\s+[-+]?\d+[.,]?\d*[^ \n]*)", low)
    if not m:
        m = re.search(r"(abaixo\s+[-+]?\d+[.,]?\d*[^ \n]*)", low)
    if not m:
        m = re.search(r"(total\s*[≥>]\s*[-+]?\d+[.,]?\d*)", low)
    if not m:
        m = re.search(r"(h[12]\([^)]+\))", low)

    selection = "—"
    line = "—"
    if m:
        selection = m.group(1).strip()
        # extract line number
        lm = re.search(r"[-+]?\d+[.,]?\d*", selection)
        if lm:
            line = lm.group(0).replace(".", ",")  # BR decimal

    # market: try keywords
    market = "—"
    if "escante" in low:
        market = "Escanteios"
    elif "chutes no alvo" in low:
        market = "Chutes no alvo"
    elif "chutes" in low:
        market = "Chutes"
    elif "cart" in low:
        market = "Cartões"
    elif "rebote" in low and "assist" in low and "ponto" in low:
        market = "Pontos+Rebotes+Assistências (Tempo Extra)"
    elif "rebote" in low:
        market = "Rebotes (Tempo Extra)"
    elif "assist" in low:
        market = "Assistências (Tempo Extra)"
    elif "bar" in low and "mapa" in low:
        market = "Barões 1º mapa"

    # clean selection text: title-case-ish
    selection_out = selection.replace("total", "Total").replace("acima", "Acima").replace("abaixo", "Abaixo")
    return market, selection_out, line


def build_rows_from_surebet(text: str) -> List[Dict[str, str]]:
    """
    Tries to build two rows (left & right) from a surebet screenshot.
    This is heuristic: it assumes exactly 2 outcomes.
    """
    data_aposta, hora_aposta = now_date_time()
    data_evento, hora_evento = parse_event_datetime(text)
    if not data_evento:
        data_evento, hora_evento = "—", "—"

    esporte = detect_sport(text)
    evento = detect_event_name(text)

    books = extract_books(text)
    odds = extract_odds(text)
    stakes = extract_stakes(text)
    statuses = extract_casa_statuses(text)

    # Heuristic pairing:
    # Usually order: Book1 odd1 stake1, Book2 odd2 stake2
    casa1 = books[0] if len(books) > 0 else "—"
    casa2 = books[1] if len(books) > 1 else "—"

    odd1 = odds[0] if len(odds) > 0 else "—"
    odd2 = odds[1] if len(odds) > 1 else "—"

    # stakes: pick first two biggest-ish; surebet has stake inputs + "aposta total"
    # We'll try to find two values that sum near total if present; otherwise first two.
    stake_vals = []
    for s in stakes:
        try:
            stake_vals.append(float(s))
        except:
            pass
    stake_vals_sorted = stake_vals[:]
    # keep original order by scanning text for numbers is hard; best-effort: take two largest under 20000
    stake_vals_sorted = sorted([v for v in stake_vals_sorted if v < 20000], reverse=True)

    v1 = stake_vals_sorted[0] if len(stake_vals_sorted) > 0 else None
    v2 = stake_vals_sorted[1] if len(stake_vals_sorted) > 1 else None

    # if we accidentally picked "aposta total", try alternative: smallest two > 10
    if v1 and v2 and (v1 + v2) > 1.4 * max(v1, v2) and (v1 + v2) in stake_vals_sorted:
        pass  # already reasonable
    else:
        stake_vals_sorted2 = sorted([v for v in stake_vals if 10 <= v <= 50000])
        if len(stake_vals_sorted2) >= 3:
            # last number may be total. pick two before last.
            v1, v2 = stake_vals_sorted2[-3], stake_vals_sorted2[-2]

    valor1 = f"{v1:.0f}" if v1 is not None else ""
    valor2 = f"{v2:.0f}" if v2 is not None else ""

    # Market/Selection/Line: best effort (same for both; selection differs usually)
    market, selection_hint, line = parse_market_selection_line(text)

    # Try to split selection for two sides if both "Acima" and "Abaixo" exist
    low = text.lower()
    sel1 = "—"
    sel2 = "—"
    if "acima" in low and "abaixo" in low:
        m1 = re.search(r"(acima\s+[-+]?\d+[.,]?\d*)", low)
        m2 = re.search(r"(abaixo\s+[-+]?\d+[.,]?\d*)", low)
        if m1: sel1 = m1.group(1).title().replace(".", ",")
        if m2: sel2 = m2.group(1).title().replace(".", ",")
        # line from either
        lm = re.search(r"[-+]?\d+[.,]?\d*", sel1)
        if lm: line = lm.group(0).replace(".", ",")
    else:
        # fallback selection from hint; second is unknown
        sel1 = selection_hint
        sel2 = "—"

    # Compute retorno potencial if possible
    def calc_ret(valor: str, odd: str) -> str:
        try:
            v = float(valor.replace(",", "."))
            o = float(odd.replace(",", "."))
            return f"{v*o:.2f}".replace(".", ",")
        except:
            return ""

    retorno1 = calc_ret(valor1, odd1) if valor1 and odd1 != "—" else ""
    retorno2 = calc_ret(valor2, odd2) if valor2 and odd2 != "—" else ""

    casa_status1 = statuses[0] if len(statuses) > 0 else ""
    casa_status2 = statuses[1] if len(statuses) > 1 else ""

    rows = [
        dict(DATA_APOSTA=data_aposta, HORA_APOSTA=hora_aposta,
             DATA_EVENTO=data_evento, HORA_EVENTO=hora_evento,
             CASA=casa1, ESPORTE=esporte, EVENTO=evento,
             MERCADO=market, SELECAO=sel1, LINHA=line,
             VALOR=valor1, ODD=odd1.replace(".", ","), RETORNO_POTENCIAL=retorno1,
             STATUS="Em Aberto", RESULTADO="—", CASA_STATUS=casa_status1),
        dict(DATA_APOSTA=data_aposta, HORA_APOSTA=hora_aposta,
             DATA_EVENTO=data_evento, HORA_EVENTO=hora_evento,
             CASA=casa2, ESPORTE=esporte, EVENTO=evento,
             MERCADO=market, SELECAO=sel2, LINHA=line,
             VALOR=valor2, ODD=odd2.replace(".", ","), RETORNO_POTENCIAL=retorno2,
             STATUS="Em Aberto", RESULTADO="—", CASA_STATUS=casa_status2),
    ]
    return rows


def row_to_tsv(r: Dict[str, str], row_idx: int) -> str:
    semana = week_label(r.get("DATA_APOSTA", ""))
    retorno_real = f"=M{row_idx}*N{row_idx}"
    cols = [
        "SEMANA", "DATA_APOSTA", "HORA_APOSTA", "DATA_EVENTO", "HORA_EVENTO",
        "CASA", "CASA_AJUSTADA", "ESPORTE", "EVENTO", "MERCADO",
        "SELECAO", "LINHA", "VALOR", "ODD", "RETORNO_POTENCIAL",
        "STATUS", "RESULTADO", "RETORNO_REAL", "CASA_STATUS", "LUCRO"
    ]
    row = dict(r)
    row.setdefault("SEMANA", semana)
    row.setdefault("CASA_AJUSTADA", "")
    row.setdefault("RETORNO_REAL", retorno_real)
    row.setdefault("CASA_STATUS", "")
    row.setdefault("LUCRO", "")
    return "\t".join(row.get(c, "") for c in cols)


# ==========================
# MAIN
# ==========================
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True, help="Pasta com imagens (.png/.jpg)")
    ap.add_argument("--out", default="out.tsv", help="Arquivo TSV de saída")
    ap.add_argument("--tesseract", default="", help="Caminho do tesseract.exe (Windows)")
    ap.add_argument("--lang", default="por+eng", help="Línguas do OCR, ex: por+eng")
    args = ap.parse_args()

    if args.tesseract:
        pytesseract.pytesseract.tesseract_cmd = args.tesseract

    in_dir = args.input
    paths = []
    for fn in os.listdir(in_dir):
        if fn.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
            paths.append(os.path.join(in_dir, fn))
    paths.sort()

    all_rows: List[Dict[str, str]] = []

    for p in paths:
        img = cv2.imread(p)
        if img is None:
            print(f"[WARN] Não consegui ler: {p}")
            continue
        txt = ocr_text(img, lang=args.lang)

        # Heuristic: if it's surebet screenshot, build two rows
        if "pt.surebet.com" in txt.lower() or "surebet" in txt.lower():
            rows = build_rows_from_surebet(txt)
            all_rows.extend(rows)
        else:
            # fallback: dump raw text for manual
            data_aposta, hora_aposta = now_date_time()
            all_rows.append(dict(
                DATA_APOSTA=data_aposta, HORA_APOSTA=hora_aposta,
                DATA_EVENTO="—", HORA_EVENTO="—",
                CASA="—", ESPORTE=detect_sport(txt), EVENTO=detect_event_name(txt),
                MERCADO="—", SELECAO="—", LINHA="—",
                VALOR="", ODD="", RETORNO_POTENCIAL="",
                STATUS="—", RESULTADO="—", CASA_STATUS=""
            ))

    row_start = 2
    with open(args.out, "w", encoding="utf-8") as f:
        row_idx = row_start
        for r in all_rows:
            f.write(row_to_tsv(r, row_idx) + "\n")
            row_idx += 1

    print(f"[OK] Gerado: {args.out} ({len(all_rows)} linhas)")


if __name__ == "__main__":
    main()
