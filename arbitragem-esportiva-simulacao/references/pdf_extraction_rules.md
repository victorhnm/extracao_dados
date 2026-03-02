# PDF Extraction Rules (Surebet)

Use estas regras como guia de extracao/normalizacao quando a entrada vier em PDF.

## Prioridade de leitura

1. `EVENTO`
2. `inicio_evento`
3. `mercado`
4. `odds`
5. `liga`, `esporte`, `linha`
6. `lucro_bruto_pdf_pct`

## Campos obrigatorios

- `evento`
- `inicio_evento`
- `mercado`
- pelo menos 2 odds

Se faltar campo obrigatorio:

1. pedir complemento curto e objetivo;
2. reprocessar a oportunidade;
3. se continuar ausente, classificar `REJEITAR` por `DADO AUSENTE`.
4. no script `rank_surebets.py`, usar `--strict-missing` para aplicar este bloqueio automaticamente.

## Padroes recomendados

- Evento:
  - `Time A vs Time B`
  - `Jogador A vs Jogador B`
  - aceitar tambem separador `x`
- Data/hora:
  - `dd/mm/yyyy hh:mm`
  - `dd/mm/yy hh:mm`
  - `yyyy-mm-dd hh:mm`
  - `dd/mm hh:mm`
  - `hh:mm` (usar dia atual quando necessario)
- Lucro bruto:
  - `Lucro bruto %: 3.2`
  - `Profit %: 3.2`
- Odds:
  - `Casa | Selecao @2.10`
  - `Casa Selecao odd 2.10`

## Normalizacao

- Converter virgula decimal para ponto durante o calculo.
- Preservar texto original em `raw_block` para auditoria.
- Mapear aliases de mercado para matriz oficial (`regras_db.csv`) antes de validar.

## Politica de conflito numerico

- Se `lucro_bruto_pdf_pct` divergir da margem calculada:
  - usar a margem calculada como fonte principal;
  - marcar flag `conflito_pdf_calculo` quando diferenca absoluta > `0.30 p.p.`.

## Politica de limite de stake

- `stake_max` confirmado e insuficiente: `REJEITAR`.
- `stake_max` ausente ou nao confiavel: `CUIDADO` (nao bloquear automaticamente).

## Ranking

Aplicar score hibrido:

- `margin_score = clamp((margem_pct - 2.5) / 7.5, 0, 1)`
- `completeness_score = preenchimento de campos obrigatorios`
- `stability_score = 1.0 (APROVAR), 0.6 (CUIDADO), 0.0 (REJEITAR)`
- `time_score = clamp(minutos_para_inicio / 120, 0, 1)`

`score_final = 0.50*margin_score + 0.25*completeness_score + 0.20*stability_score + 0.05*time_score`
