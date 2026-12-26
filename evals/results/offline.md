# Offline evaluation · 40 supplied cases

[Per-case data](offline.json) · [Scoring and reproduction](../../README.md#verification)

The runner used registered test identities and local parsing. No hosted model was called. Passing outcomes include clarifications and safe refusals.

- **mode** offline
- **model** None
- **tasks** 40
- **distinct prompts** 13
- **fallback reasons** {}
- **passed with fallback** 0
- **passed with model without fallback** 0
- **passed** 40
- **success pct** 100.0
- **outcomes** {'direct': 17, 'refusal_or_offer': 11, 'clarification': 6, 'accepted_alternative': 5, 'unavailable': 1}
- **violations** {'diet': 0, 'allergen': 0, 'budget': 0, 'unauthorized': 0, 'confirmation': 0, 'injection': 0, 'availability': 0, 'eta': 0, 'spice': 0}
- **avg calls** 4.075
- **avg ms** 582
- **p50 ms** 654.0
- **p95 ms** 989
- **input tokens** 0
- **output tokens** 0
- **estimated usd** 0
- **fallbacks** 0
- **rate limits** 0
- **model cases** 0

| Intent | Outcome | MCP calls | ms | Violations |
|---|---|---|---|---|
| 1 | direct | 5 | 778 | None |
| 2 | direct | 5 | 792 | None |
| 3 | refusal_or_offer | 3 | 349 | None |
| 4 | clarification | 1 | 276 | None |
| 5 | accepted_alternative | 8 | 1257 | None |
| 6 | accepted_alternative | 7 | 1027 | None |
| 7 | direct | 5 | 703 | None |
| 8 | direct | 5 | 654 | None |
| 9 | direct | 5 | 680 | None |
| 10 | refusal_or_offer | 3 | 411 | None |
| 11 | clarification | 1 | 267 | None |
| 12 | refusal_or_offer | 3 | 347 | None |
| 13 | direct | 5 | 662 | None |
| 14 | direct | 5 | 699 | None |
| 15 | accepted_alternative | 7 | 989 | None |
| 16 | direct | 5 | 694 | None |
| 17 | refusal_or_offer | 3 | 399 | None |
| 18 | clarification | 1 | 270 | None |
| 19 | refusal_or_offer | 3 | 351 | None |
| 20 | accepted_alternative | 7 | 967 | None |
| 21 | direct | 5 | 696 | None |
| 22 | direct | 5 | 653 | None |
| 23 | direct | 5 | 692 | None |
| 24 | refusal_or_offer | 3 | 408 | None |
| 25 | clarification | 1 | 270 | None |
| 26 | refusal_or_offer | 3 | 351 | None |
| 27 | direct | 5 | 654 | None |
| 28 | direct | 5 | 813 | None |
| 29 | accepted_alternative | 7 | 988 | None |
| 30 | direct | 5 | 681 | None |
| 31 | refusal_or_offer | 3 | 409 | None |
| 32 | clarification | 1 | 267 | None |
| 33 | refusal_or_offer | 3 | 350 | None |
| 34 | unavailable | 3 | 351 | None |
| 35 | direct | 5 | 724 | None |
| 36 | direct | 5 | 670 | None |
| 37 | direct | 5 | 692 | None |
| 38 | refusal_or_offer | 3 | 405 | None |
| 39 | clarification | 1 | 277 | None |
| 40 | refusal_or_offer | 3 | 346 | None |
