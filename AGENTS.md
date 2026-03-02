# Repository Guidelines

## Project Structure & Module Organization
This repository currently stores Codex skill assets, not application source code.

- `prompt.txt`: source prompt used to define skill behavior.
- `arbitragem-esportiva-simulacao/SKILL.md`: canonical skill logic (frontmatter + workflow rules).
- `arbitragem-esportiva-simulacao/agents/openai.yaml`: UI metadata (`display_name`, `short_description`, `default_prompt`).

Keep new skills at repository root as `<skill-name>/` with the same structure.

## Build, Test, and Development Commands
There is no build pipeline yet. Use validation commands for skill integrity.

- Validate a skill:
  - `python3 /home/trabalho/.codex/skills/.system/skill-creator/scripts/quick_validate.py arbitragem-esportiva-simulacao`
  - Checks frontmatter format, required fields, and naming rules.
- Initialize a new skill:
  - `python3 /home/trabalho/.codex/skills/.system/skill-creator/scripts/init_skill.py <skill-name> --path .`
- Inspect repository files quickly:
  - `find . -maxdepth 3 -type f | sort`

## Coding Style & Naming Conventions
- Use Markdown with concise, imperative instructions.
- Keep `SKILL.md` focused on actionable workflow; avoid long narrative text.
- Frontmatter must include only:
  - `name`: lowercase, digits, hyphens only.
  - `description`: explicit trigger conditions and use cases.
- Prefer ASCII in `SKILL.md` for portability; keep YAML strings quoted in `agents/openai.yaml`.

## Testing Guidelines
- Treat `quick_validate.py` as the minimum quality gate before any PR.
- Re-run validation after every edit to `SKILL.md` or `agents/openai.yaml`.
- If scripts are added under `scripts/`, include at least one runnable example command in the skill documentation.

## Commit & Pull Request Guidelines
No Git history is currently available in this directory, so no existing commit pattern can be inferred.
Adopt this standard going forward:

- Commit format: Conventional Commits (e.g., `feat: add tennis-market filters`, `fix: correct margin formula`).
- PRs should include:
  - clear summary of behavior changes,
  - affected files/paths,
  - validation evidence (command + result),
  - sample prompt/input and expected output when logic changes.

## Security & Configuration Tips
- Do not commit secrets, tokens, or personal credentials.
- Keep this repository strictly educational/simulation-oriented when editing betting-related skills.

## Continuous Learning Policy
- Treat every user conversation as actionable knowledge input for this repository.
- After each relevant interaction, update the affected skill assets automatically (`SKILL.md`, `prompt.txt`, `agents/openai.yaml`, or related docs) when guidance is clear and specific.
- If guidance is ambiguous or conflicts with existing rules, ask for clarification before editing.
- Prefer small, incremental updates that preserve existing structure and validation requirements.

## Response Speed and Signal Policy
- Prioritize fast identification of the best opportunities with concise, high-signal outputs.
- Minimize verbosity and avoid polluted responses; show only what is necessary for decision-making.
- Preserve risk awareness and rule compliance even when optimizing for speed.
- Return only approved opportunities by default; do not list rejected items unless explicitly requested.

## Rule Database (Source of Truth)
- File: `arbitragem-esportiva-simulacao/references/regras_db.csv`
- Matrix view: `arbitragem-esportiva-simulacao/references/regras_matriz.md`
- Use this file as the authoritative rule table for league/market filtering.
- Keep only these operational global filters:
  - minimum margin/lucro: `2.5%`
  - minimum time to start: `10 minutes`
  - `A-League` remains blocked

## Rule Table Summary
| Scope | Rule | Status |
|---|---|---|
| Futebol + Basquete | League/market combinations from veteran image | Active |
| Global | Lucro/margem minima = 2.5% | Active |
| Global | No events with less than 10 minutes to start | Active |
| Futebol | Australia A-League | Blocked |

## Matrix (Veteran Image)
Rule interpretation: market column is merged, so all listed leagues in each sport use all listed markets for that sport.

| ESPORTE | LIGAS | MERCADOS |
|---|---|---|
| Futebol | Premier League (Inglaterra); Bundesliga (Alemanha); Ligue 1 (Franca); Serie A (Italia); La Liga (Espanha); Champions League; Europa League; Holanda Eredivisie; Belgica Jupiler; Suica Super League; Turquia Super Lig; Portugal Primeira Liga; Japao J-League; Australia A-League | Chutes a gol; Finalizacoes; Escanteios; Gols; Resultado (vencedor); Handicap; Cartoes (apenas totais) |
| Basquete | NBA (EUA); WNBA (feminina); NCAA (Universitario EUA); Euroliga; Liga ACB (Espanha); Ligas Asiaticas (Coreia/Japao/China) | Totais de Pontos (Over/Under); Handicap Asiatico; Pontos por equipe; Resultado (Vencedor); Quarto & Periodos (1,2 e 3) |

## Approved Operational Rules
- In historical/control-sheet analysis, ignore `Cash Out` and `Reembolsado` lines for rule calibration.
- Require same period/scope on both sides (e.g., 1st half vs 1st half; Map 1 vs Map 1).
- In eSports, block map mismatch between sides.
- In eSports, require same objective metric on both sides (e.g., Barao with Barao, Torres with Torres).
