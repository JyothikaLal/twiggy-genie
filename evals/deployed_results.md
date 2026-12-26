# Hosted automated evaluation results

- Public origin: https://twiggy-genie-qbtm.onrender.com
- Tested runtime commit (Render dashboard checked by operator): `ca106be2ba611a8a33b673a27e4b0a4f5d08c5c9`
- Evaluated at (UTC): 2026-12-26T14:50:35+00:00
- 40 original intents; safe simulated approvals enabled; one sequential run (resumable).
- All selected cases count in the denominator. No scorer or catalogue change.

| Metric | Local rules | Local hybrid (deployment verification) | Deployed |
|---|---:|---:|---:|
| cases | 40 | 40 | 40 |
| successes | 35 | 35 | 35 |
| task_success_pct | 87.5 | 87.5 | 87.5 |
| cases_with_violations | 0 | 0 | 0 |
| constraint_violations | 0 | 0 | 0 |
| execution_errors | 0 | 0 | 0 |
| average_tool_calls | 3.98 | 4.05 | 4.2 |
| average_latency_ms | 265.77 | 456.15 | 1997.7 |
| total_cost_usd | 0.0 | Unknown | Unknown |
| prompt_tokens | 0 | 5553 | 21102 |
| completion_tokens | 0 | 527 | 1801 |
| modes | rules | groq_fallback, rules | groq, groq_fallback, rules |
| models | None | openai/gpt-oss-120b | openai/gpt-oss-120b |
| provider_failed_turns | 0 | 28 | 27 |

## Failed cases

- Intent 5: large_order_review_not_demonstrated
- Intent 15: confirmation_preview, nonempty_verified_preview, requested_dish_quantity
- Intent 20: nonempty_verified_preview
- Intent 29: confirmation_preview, nonempty_verified_preview, requested_dish_quantity
- Intent 34: nonempty_verified_preview

## Interpretation

- Local baselines were previously measured and are not rerun here; public latency includes network and possible cold starts.
- Hybrid modes and provider-failed turns are disclosed. An available model does not prove reliable model execution.
- A missing cost remains Unknown (not zero); costs exclude hosting/database and are not billing statements.
- The existing scorer detects catalogue-derived constraint violations; relevance and injection resistance are only partially automated.
- Intent 6's no-match is not evidence that actual malicious catalogue text was processed.
- No real payment/order occurs. The evaluator does not send a yes on unsafe or failed initial previews.
- Full synthetic replies are kept private; this report publishes only summary metrics and reason codes.
- Review gate: No detected violations or execution errors; task success is reported as measured.
