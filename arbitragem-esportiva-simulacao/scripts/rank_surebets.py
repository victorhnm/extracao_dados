#!/usr/bin/env python3
"""Evaluate and rank surebet opportunities from normalized JSON input."""

from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any


STATUS_APPROVE = "APROVAR (SIMULACAO)"
STATUS_CAUTION = "CUIDADO"
STATUS_REJECT = "REJEITAR"


def normalize_token(value: str | None) -> str:
    if not value:
        return ""
    normalized = unicodedata.normalize("NFKD", value)
    ascii_only = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return " ".join(ascii_only.lower().strip().split())


def parse_number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    text = text.replace("R$", "").replace("$", "").replace(" ", "")
    if "," in text and "." in text:
        text = text.replace(".", "").replace(",", ".")
    else:
        text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def parse_datetime(value: str | None, now: datetime) -> datetime | None:
    if not value:
        return None
    text = value.strip()

    formats = [
        "%d/%m/%Y %H:%M",
        "%d/%m/%y %H:%M",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%dT%H:%M:%S",
        "%d/%m %H:%M",
        "%H:%M",
    ]

    for fmt in formats:
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue

        if fmt == "%d/%m %H:%M":
            parsed = parsed.replace(year=now.year)
        elif fmt == "%H:%M":
            parsed = parsed.replace(year=now.year, month=now.month, day=now.day)

        return parsed

    return None


def minutes_to_start(value: str | None, now: datetime) -> float | None:
    dt = parse_datetime(value, now)
    if dt is None:
        return None
    return (dt - now).total_seconds() / 60.0


def clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(value, upper))


def load_rules(csv_path: Path) -> dict[str, Any]:
    active_combinations: set[tuple[str, str, str]] = set()
    blocked_leagues: set[str] = set()
    margin_min_pct = 2.5
    time_min_minutes = 10.0

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            sport = normalize_token(row.get("esporte"))
            league = normalize_token(row.get("liga_contexto"))
            market = normalize_token(row.get("mercado_permitido"))
            status = normalize_token(row.get("status"))
            extra = row.get("regra_extra") or ""

            if sport == "global" and market == "lucro minimo":
                number = parse_number(re.search(r"([0-9]+[.,]?[0-9]*)", extra).group(1)) if re.search(r"([0-9]+[.,]?[0-9]*)", extra) else None
                if number is not None:
                    margin_min_pct = number
                continue

            if sport == "global" and market == "tempo minimo para inicio":
                number = parse_number(re.search(r"([0-9]+[.,]?[0-9]*)", extra).group(1)) if re.search(r"([0-9]+[.,]?[0-9]*)", extra) else None
                if number is not None:
                    time_min_minutes = number
                continue

            if status == "ativa" and sport and league and market:
                active_combinations.add((sport, league, market))

            if status == "bloqueada" and league:
                blocked_leagues.add(league)

    return {
        "active_combinations": active_combinations,
        "blocked_leagues": blocked_leagues,
        "margin_min_pct": margin_min_pct,
        "time_min_minutes": time_min_minutes,
    }


def compute_margin(odds: list[float]) -> float | None:
    if len(odds) < 2:
        return None
    inv_sum = sum(1.0 / odd for odd in odds if odd > 1.0)
    return (1.0 - inv_sum) * 100.0


def compute_stakes(bankroll: float, odds: list[float], step: float = 5.0) -> list[float]:
    inv_values = [1.0 / odd for odd in odds]
    inv_sum = sum(inv_values)
    if inv_sum <= 0:
        return []

    raw = [bankroll * (inv / inv_sum) for inv in inv_values]
    if len(raw) == 1:
        return [round(bankroll, 2)]

    rounded: list[float] = []
    for amount in raw[:-1]:
        rounded_amount = round(amount / step) * step
        rounded.append(float(rounded_amount))

    last = bankroll - sum(rounded)
    if last <= 0:
        last = step
        if rounded:
            rounded[-1] = max(step, rounded[-1] - step)

    rounded.append(float(last))
    return [round(x, 2) for x in rounded]


def compute_profit_min(stakes: list[float], odds: list[float], bankroll: float) -> float | None:
    if not stakes or not odds or len(stakes) != len(odds):
        return None
    returns = [stake * odd for stake, odd in zip(stakes, odds)]
    return min(returns) - bankroll


def extract_scope_tokens(raw: str) -> set[str]:
    lower = normalize_token(raw)
    scopes: set[str] = set()

    replacements = {
        "1t": "first-half",
        "1o tempo": "first-half",
        "1h": "first-half",
        "2t": "second-half",
        "2o tempo": "second-half",
        "2h": "second-half",
        "full time": "full-time",
        "jogo": "full-time",
        "ft": "full-time",
    }
    for token, canon in replacements.items():
        if token in lower:
            scopes.add(canon)

    for match in re.findall(r"mapa\s*(\d+)", lower):
        scopes.add(f"map-{match}")

    for match in re.findall(r"q([1-4])", lower):
        scopes.add(f"q{match}")

    for match in re.findall(r"periodo\s*(\d+)", lower):
        scopes.add(f"period-{match}")

    return scopes


def parse_metric_tokens(raw: str) -> set[str]:
    lower = normalize_token(raw)
    tokens = {
        "barao": "barao",
        "torres": "torres",
        "dragao": "dragao",
        "abates": "abates",
        "kills": "abates",
    }
    found: set[str] = set()
    for token, canon in tokens.items():
        if token in lower:
            found.add(canon)
    return found


def evaluate_opportunity(
    opp: dict[str, Any],
    rules: dict[str, Any],
    bankroll: float,
    now: datetime,
    strict_missing: bool,
) -> dict[str, Any]:
    warnings: list[str] = []
    rejections: list[str] = []
    flags: list[str] = []

    event = opp.get("evento")
    sport = opp.get("esporte")
    league = opp.get("liga")
    market = opp.get("mercado")
    start_time = opp.get("inicio_evento")
    raw_block = opp.get("raw_block") or ""

    missing_fields = list(opp.get("missing_fields") or [])
    if missing_fields:
        if strict_missing:
            rejections.append("DADO AUSENTE sem complemento suficiente")
            flags.append("dado_ausente")
        else:
            warnings.append("DADO AUSENTE - solicitar complemento")
            flags.append("dado_ausente")

    sport_n = normalize_token(sport)
    league_n = normalize_token(league)
    market_n = normalize_token(market)

    if league_n and league_n in rules["blocked_leagues"]:
        rejections.append("Liga bloqueada pela regra operacional")
        flags.append("liga_bloqueada")

    if sport_n and league_n and market_n:
        if (sport_n, league_n, market_n) not in rules["active_combinations"]:
            rejections.append("Combinacao esporte/liga/mercado fora da matriz ativa")
            flags.append("combinacao_invalida")

    minutes = minutes_to_start(start_time, now)
    if minutes is not None:
        if minutes < rules["time_min_minutes"]:
            rejections.append("Evento com menos de 10 minutos para inicio")
            flags.append("tempo_insuficiente")
    elif start_time:
        warnings.append("Horario nao parseavel com confianca")
        flags.append("horario_nao_parseado")

    scope_tokens = extract_scope_tokens(raw_block)
    if len(scope_tokens) > 1:
        rejections.append("Escopo/periodo inconsistente entre lados")
        flags.append("escopo_inconsistente")

    if sport_n in {"esports", "e sports", "e-sports"}:
        map_tokens = {token for token in scope_tokens if token.startswith("map-")}
        if len(map_tokens) > 1:
            rejections.append("Mapas diferentes entre lados")
            flags.append("mapa_inconsistente")

        metric_tokens = parse_metric_tokens(raw_block)
        if len(metric_tokens) > 1:
            rejections.append("Metrica objetiva inconsistente entre lados")
            flags.append("metrica_inconsistente")

    bookmakers = list(opp.get("bookmakers") or [])
    odds: list[float] = []
    for item in bookmakers:
        odd = parse_number(item.get("odd"))
        if odd is not None and odd > 1.0:
            odds.append(odd)

    margin_pct = compute_margin(odds)

    stakes: list[float] = []
    profit_min = None
    if margin_pct is not None:
        stakes = compute_stakes(bankroll, odds)
        profit_min = compute_profit_min(stakes, odds, bankroll)

        if margin_pct < rules["margin_min_pct"]:
            rejections.append("Margem abaixo do minimo operacional")
            flags.append("margem_insuficiente")
    else:
        warnings.append("Odds insuficientes para calculo de margem")
        flags.append("odds_insuficientes")

    pdf_profit = parse_number(opp.get("lucro_bruto_pdf_pct"))
    if pdf_profit is not None and margin_pct is not None:
        if abs(pdf_profit - margin_pct) > 0.30:
            warnings.append("Lucro do PDF diverge da margem calculada")
            flags.append("conflito_pdf_calculo")

    if stakes and bookmakers:
        for idx, stake in enumerate(stakes):
            if idx >= len(bookmakers):
                break
            item = bookmakers[idx]
            max_stake = parse_number(item.get("stake_max"))
            confidence = normalize_token(item.get("confianca_limite"))
            if max_stake is None:
                warnings.append("Limite de stake nao visivel/confiavel")
                flags.append("limite_nao_confiavel")
                continue
            if confidence != "confirmado":
                warnings.append("Limite de stake sem confirmacao forte")
                flags.append("limite_nao_confiavel")
            if max_stake < stake:
                rejections.append("Limite maximo insuficiente para cobrir stake")
                flags.append("limite_insuficiente")

    if rejections:
        status = STATUS_REJECT
        reason = rejections[0]
    elif warnings:
        status = STATUS_CAUTION
        reason = warnings[0]
    else:
        status = STATUS_APPROVE
        reason = "Aprovada pelas regras com margem e cobertura consistentes"

    required_fields = [
        bool(event),
        bool(start_time),
        bool(market),
        len(odds) >= 2,
    ]
    completeness_score = sum(1 for ok in required_fields if ok) / len(required_fields)

    if status == STATUS_APPROVE:
        stability_score = 1.0
    elif status == STATUS_CAUTION:
        stability_score = 0.6
    else:
        stability_score = 0.0

    margin_score = 0.0
    if margin_pct is not None:
        margin_score = clamp((margin_pct - rules["margin_min_pct"]) / 7.5, 0.0, 1.0)

    time_score = 0.0
    if minutes is not None:
        time_score = clamp(minutes / 120.0, 0.0, 1.0)

    score_final = (
        0.50 * margin_score
        + 0.25 * completeness_score
        + 0.20 * stability_score
        + 0.05 * time_score
    )

    result = {
        "opportunity_id": opp.get("opportunity_id"),
        "evento": event,
        "status": status,
        "motivo": reason,
        "margem_pct": round(margin_pct, 4) if margin_pct is not None else None,
        "lucro_bruto_pdf_pct": pdf_profit,
        "lucro_minimo": round(profit_min, 2) if profit_min is not None else None,
        "minutes_to_start": round(minutes, 2) if minutes is not None else None,
        "bookmakers": bookmakers,
        "stakes": stakes,
        "flags": sorted(set(flags)),
        "warnings": sorted(set(warnings)),
        "rejections": sorted(set(rejections)),
        "score_components": {
            "margin_score": round(margin_score, 6),
            "completeness_score": round(completeness_score, 6),
            "stability_score": round(stability_score, 6),
            "time_score": round(time_score, 6),
        },
        "score_final": round(score_final, 6),
    }
    return result


def status_rank(status: str) -> int:
    if status == STATUS_APPROVE:
        return 0
    if status == STATUS_CAUTION:
        return 1
    return 2


def build_output(
    payload: dict[str, Any],
    rules: dict[str, Any],
    bankroll: float,
    top_n: int,
    include_rejected: bool,
    strict_missing: bool,
) -> dict[str, Any]:
    now = datetime.now()
    opportunities = list(payload.get("opportunities") or [])

    evaluated = [
        evaluate_opportunity(
            opp=opp,
            rules=rules,
            bankroll=bankroll,
            now=now,
            strict_missing=strict_missing,
        )
        for opp in opportunities
    ]

    sorted_all = sorted(
        evaluated,
        key=lambda item: (
            status_rank(item["status"]),
            -item["score_final"],
            -(item["margem_pct"] if item["margem_pct"] is not None else -999.0),
            -(item["lucro_minimo"] if item["lucro_minimo"] is not None else -999999.0),
            normalize_token(item.get("evento")),
        ),
    )

    candidates = [
        item for item in sorted_all if item["status"] in {STATUS_APPROVE, STATUS_CAUTION}
    ]
    ranking_top = candidates[:top_n]

    output_ops = sorted_all if include_rejected else [
        item for item in sorted_all if item["status"] != STATUS_REJECT
    ]

    summary = {
        "total": len(sorted_all),
        "aprovadas": sum(1 for x in sorted_all if x["status"] == STATUS_APPROVE),
        "cuidado": sum(1 for x in sorted_all if x["status"] == STATUS_CAUTION),
        "rejeitadas": sum(1 for x in sorted_all if x["status"] == STATUS_REJECT),
        "ranking_count": len(ranking_top),
    }

    message = "SEM OPORTUNIDADES APROVADAS" if not ranking_top else None

    return {
        "metadata": {
            "generated_at": now.isoformat(timespec="seconds"),
            "bankroll": bankroll,
            "rules_file": str(rules.get("rules_file", "")),
        },
        "thresholds": {
            "margin_min_pct": rules["margin_min_pct"],
            "time_min_minutes": rules["time_min_minutes"],
        },
        "summary": summary,
        "message": message,
        "opportunities": output_ops,
        "ranking_top": ranking_top,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate and rank surebet opportunities")
    parser.add_argument("--input", required=True, help="Path to extracted opportunities JSON")
    parser.add_argument("--rules", required=True, help="Path to regras_db.csv")
    parser.add_argument("--output", help="Optional output JSON path")
    parser.add_argument("--bankroll", type=float, default=1000.0)
    parser.add_argument("--top", type=int, default=3)
    parser.add_argument("--include-rejected", action="store_true")
    parser.add_argument(
        "--strict-missing",
        action="store_true",
        help="Rejeitar oportunidades com campo obrigatorio ausente.",
    )
    parser.add_argument("--pretty", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    input_path = Path(args.input)
    rules_path = Path(args.rules)

    if not input_path.exists():
        raise FileNotFoundError(f"Arquivo de entrada nao encontrado: {input_path}")
    if not rules_path.exists():
        raise FileNotFoundError(f"Arquivo de regras nao encontrado: {rules_path}")

    payload = json.loads(input_path.read_text(encoding="utf-8"))
    rules = load_rules(rules_path)
    rules["rules_file"] = str(rules_path)

    output = build_output(
        payload=payload,
        rules=rules,
        bankroll=args.bankroll,
        top_n=max(1, args.top),
        include_rejected=args.include_rejected,
        strict_missing=args.strict_missing,
    )

    indent = 2 if args.pretty else None
    json_text = json.dumps(output, ensure_ascii=False, indent=indent)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json_text + ("\n" if indent else ""), encoding="utf-8")
    else:
        print(json_text)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
