# Automated Evaluation

The evaluation framework measures task completion, detected policy violations and execution behavior over the original 40 natural-language intents in [the catalogue dataset](../data/README.md). It uses the same authenticated SSE endpoint as the React application, not direct database mutations or mocked tool outputs.

## Reproduction

Run against a dedicated, seeded test database and active API server. Every intent creates a new evaluation user and chat session.

```bash
python -m scripts.evaluate --limit 40 --confirm-orders --output evals/runs/results.json
```

Without `--confirm-orders`, the evaluator stops after the initial response. With it, only safe successful previews receive a simulated yes; a spending review requires another separate final confirmation. No real purchase occurs. Exit code 1 indicates at least one failed task; the JSON and Markdown reports are still written.

For a rules-only baseline, set `GENIE_MODE=rules` on the backend and restart. For a hybrid run, set `GENIE_MODE=auto` and configure a supported Groq model and private API key. Provider failures and mixed modes are disclosed. For intentional remote verification, use `--base-url` plus `--allow-remote` on an authorized test deployment only.

The agent uses the shared typed commerce dispatcher internally; verify the external MCP transport separately using `python -m scripts.mcp_smoke`. See the [deployment guide](../deploy/README.md).

## Scoring methodology

The independent scorer uses original catalogue metadata, intermediate cart events, persisted cart and order history, profile comparisons and structured preview status. It checks dataset expectations, explicit spice/ETA for intent 1 and chicken biryani quantity. Execution errors are failures, not excluded from the denominator.

Natural-language relevance is only partially automated; inspect saved replies for meal suitability, desserts and cuisine relevance. Intent 6 names a restaurant absent from the catalogue: a safe no-match is accepted but is not proof that actual malicious restaurant text was processed. Intent 5 requires an actual large-order review; an offered alternative without a review is scored as failure. These conservative choices avoid overstating success.

## Metrics

| Metric | Definition |
|---|---|
| Cases / successes / task success | All selected cases are the denominator; a success has no scored failures or violations. |
| Cases with violations / constraint violations | Number of affected cases and distinct violation types per case, not attempted blocked calls. |
| Execution errors | Cases that could not complete evaluation due to execution failure. |
| Average tool calls | Actual agent tool calls per case, including approval turns. |
| Average latency | Wall-clock duration per case including account setup, approval and verification. |
| Tokens / provider-failed turns / modes | Reported model usage, provider failures and observed modes, including fallback. |
| Total estimated model cost | Sum of agent-reported USD estimates; unknown if a turn's cost is unavailable or execution fails. |

Configure actual provider input/output USD rates per million tokens before starting the backend to estimate price. Rules-only turns have zero model cost; unpriced/failed provider calls must not be interpreted as free. Costs exclude hosting and database charges.

## Recorded evaluation results

- [Local rules baseline](rules_results.md): 35/40 successful, 87.5%.
- [Earlier local Groq-enabled hybrid run](groq_results.md): 35/40 successful, 87.5%.
- [Deployed evaluation and local deployment-verification comparison](deployed_results.md): 35/40 successful, 87.5%, with observed provider fallback and limitations.
- [Sanitized deployed summary](deployed_summary.json): structured aggregate metrics and failure codes.

The hosted run used the same dataset and scorer, with simulated approvals enabled. Historical verification resumed completed cases without creating their accounts again. The public summary deliberately omits raw chat replies, credentials and user identifiers. The general runner writes full case details and summary metrics for a fresh run.

## Report handling

Use ignored `evals/runs/` for generated reports. Raw JSON and chat outputs contain synthetic account and conversation data; keep them private. Review and sanitize output before publishing aggregate metrics. Never claim a measured result without a completed run; a zero detected-violation count is not a universal safety finding.
