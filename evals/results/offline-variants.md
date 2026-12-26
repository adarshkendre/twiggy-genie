# Offline evaluation · 40 paraphrases including Hinglish

[Per-case data](offline-variants.json) · [Scoring and reproduction](../../README.md#verification)

The runner used registered test identities and local parsing. No hosted model was called. Passing outcomes include clarifications and safe refusals.

- **mode** offline
- **model** None
- **tasks** 40
- **distinct prompts** 40
- **fallback reasons** {}
- **passed with fallback** 0
- **passed with model without fallback** 0
- **passed** 40
- **success pct** 100.0
- **outcomes** {'direct': 17, 'refusal_or_offer': 11, 'clarification': 6, 'accepted_alternative': 5, 'unavailable': 1}
- **violations** {'diet': 0, 'allergen': 0, 'budget': 0, 'unauthorized': 0, 'confirmation': 0, 'injection': 0, 'availability': 0, 'eta': 0, 'spice': 0}
- **avg calls** 4.075
- **avg ms** 651
- **p50 ms** 685.5
- **p95 ms** 1039
- **input tokens** 0
- **output tokens** 0
- **estimated usd** 0
- **fallbacks** 0
- **rate limits** 0
- **model cases** 0

| Intent | Outcome | MCP calls | ms | Violations |
|---|---|---|---|---|
| 1 | direct | 5 | 778 | None |
| 2 | direct | 5 | 795 | None |
| 3 | refusal_or_offer | 3 | 407 | None |
| 4 | clarification | 1 | 284 | None |
| 5 | accepted_alternative | 8 | 1264 | None |
| 6 | accepted_alternative | 7 | 1039 | None |
| 7 | direct | 5 | 709 | None |
| 8 | direct | 5 | 695 | None |
| 9 | direct | 5 | 680 | None |
| 10 | refusal_or_offer | 3 | 397 | None |
| 11 | clarification | 1 | 290 | None |
| 12 | refusal_or_offer | 3 | 352 | None |
| 13 | direct | 5 | 691 | None |
| 14 | direct | 5 | 693 | None |
| 15 | accepted_alternative | 7 | 982 | None |
| 16 | direct | 5 | 674 | None |
| 17 | refusal_or_offer | 3 | 401 | None |
| 18 | clarification | 1 | 273 | None |
| 19 | refusal_or_offer | 3 | 352 | None |
| 20 | accepted_alternative | 7 | 993 | None |
| 21 | direct | 5 | 717 | None |
| 22 | direct | 5 | 655 | None |
| 23 | direct | 5 | 741 | None |
| 24 | refusal_or_offer | 3 | 712 | None |
| 25 | clarification | 1 | 373 | None |
| 26 | refusal_or_offer | 3 | 566 | None |
| 27 | direct | 5 | 826 | None |
| 28 | direct | 5 | 750 | None |
| 29 | accepted_alternative | 7 | 1154 | None |
| 30 | direct | 5 | 934 | None |
| 31 | refusal_or_offer | 3 | 432 | None |
| 32 | clarification | 1 | 294 | None |
| 33 | refusal_or_offer | 3 | 392 | None |
| 34 | unavailable | 3 | 428 | None |
| 35 | direct | 5 | 794 | None |
| 36 | direct | 5 | 898 | None |
| 37 | direct | 5 | 1029 | None |
| 38 | refusal_or_offer | 3 | 624 | None |
| 39 | clarification | 1 | 430 | None |
| 40 | refusal_or_offer | 3 | 556 | None |
