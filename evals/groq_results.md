# Local Groq-enabled hybrid evaluation results

Simulated confirmation enabled: True

| Metric | Value |
|---|---|
| cases | 40 |
| successes | 35 |
| task_success_pct | 87.5 |
| cases_with_violations | 0 |
| constraint_violations | 0 |
| execution_errors | 0 |
| average_tool_calls | 4.08 |
| average_latency_ms | 460.8 |
| total_cost_usd | Unknown |
| prompt_tokens | 9174 |
| completion_tokens | 903 |
| modes | ['groq_fallback', 'rules'] |
| models | ['openai/gpt-oss-120b'] |
| provider_failed_turns | 27 |

## Failed cases

- 5: large_order_review_not_demonstrated
- 15: confirmation_preview, nonempty_verified_preview, requested_dish_quantity
- 20: nonempty_verified_preview
- 29: confirmation_preview, nonempty_verified_preview, requested_dish_quantity
- 34: nonempty_verified_preview
