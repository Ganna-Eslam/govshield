# Compute plan (Phase 2, Week 1: Heba)

The LLM never sees a row. It sees column **aliases and kinds** (`col_3: currency`) and the user's
question (after `detect`), and answers with a **compute plan**: a small JSON document. The plan is
checked twice, then run locally on the original table by `engine-data/`.

```
question --detect--> LLM --plan JSON--> parse_plan --> validate_plan --> execute_plan (local, Decimal)
                                          (shape)       (this table)          |
                                                                              v
                                                      raw result --> output protection (Week 2) --> user
```

## Plan format (version 1)

```json
{
  "version": 1,
  "filters":  [{"column": "col_3", "op": "ne", "value": "الإسكندرية"}],
  "group_by": ["col_2"],
  "metrics":  [{"op": "avg", "column": "col_4", "as": "avg_salary", "round": 2}],
  "order_by": [{"by": "avg_salary", "direction": "desc"}],
  "limit": 10
}
```

| Part | Allowed |
| --- | --- |
| `filters[].op` | `eq ne gt gte lt lte in not_in between is_null not_null` (all filters are AND) |
| `metrics[].op` | `count sum avg min max median pct_of_total` |
| `group_by` | category and date columns only |
| names (`column`, `as`, `by`) | `^[a-z][a-z0-9_]{0,31}$` |
| anything else | rejected: unknown fields, unknown ops, expressions, raw SQL/code |

`count` without a column counts rows; with a column it counts non-empty cells. `pct_of_total`
without a column is each group's share of the matched rows; with a column it is the share of that
column's sum. Result columns are `group_by` aliases followed by metric names.

## Rules the engine follows

- **Column kinds:** `number currency percent date category text id secret`. `id` and `secret`
  columns are refused everywhere (filters, groups, metrics). `sum avg median` need a numeric kind;
  `min max` also take dates; `group_by` takes category or date; `text` can only be filtered with
  `eq ne in not_in` or counted.
- **Numbers are Decimal.** `0.1 + 0.2` is `0.3`. Arabic digits (`١٢٣`), `٫` `٬` `٪`, `1,234.50`,
  `1.234,50`, `(50)`, `15%`, and currency words (`EGP`, `جنيه`, `ج.م`, `$`) are read. `1,234` is
  1234 and `12,5` is 12.5. `15%` is stored as 15, not 0.15. An unreadable cell counts as empty and
  is reported once as an `unparseable_cells` warning (a count, never the cell).
- **Dates:** `2025-04-03`, `2025/04/03`, `03/04/2025`, `03-04-2025`, Arabic digits. Day first:
  `03/04/2025` is 3 April.
- **Empty cells:** `None`, NaN, empty text, `-`, `N/A`, `null`, `لا يوجد`, `غير متوفر`. They are
  skipped by every aggregate. A comparison never matches an empty cell (not even `ne`). `sum avg
  median min max` of nothing is `null`; `count` of nothing is 0.
- **Division by zero:** `pct_of_total` with a zero total returns `null` and a `division_by_zero`
  warning. No exception, no `inf`.
- **Rounding:** half up. `avg` and `pct_of_total` default to 2 places (`round` 0 to 6 overrides).
  `sum min max median` are exact.
- **Text matching** (`eq`, `in`, `group_by`): case, spaces, diacritics, tatweel, `أ/إ/آ`→`ا` and
  `ى`→`ي` are ignored. `ة` and `ه` are different letters and stay different.
- **Order:** with no `order_by` the groups come out sorted by their keys. Empty values sort last.
- **Limits** (`govshield_data/limits.py`): plan 16 KB, table 200,000 rows, 10 filters, 8 metrics,
  3 group keys, 4 sort keys, 100 values in `in`, 200 characters per value, 1,000 output rows,
  complexity score 24.
- **Errors carry a code and a path only.** Never a value, never a column name, never the unknown
  field name the LLM invented. Safe to log and safe to send back to the LLM for a retry.

## Week 2: what stands between the engine and a person (or an LLM)

```
question --gate_question(detect)--> LLM (aliases + kinds + safe labels only) --> plan --> validate
   --> execute_plan (RAW, local) --> protect_result (OutputPolicy) --> ProtectedResult --> user
```

**Output protection** (`output_guard.py`, one call: `run_protected(plan, schema, df, policy)`):

| Rule | Default | Notes |
| --- | --- | --- |
| Hide groups with fewer rows than `min_group_size` | 5 (never below 2) | Also applies to a no-`group_by` answer: "average salary of one person" is hidden |
| Hide a single cell resting on fewer than `min_group_size` non-empty values | 5 | A group of 6 where 5 salaries are empty: its average is one person's salary |
| Hide rows whose group label looks like an identifier | built-in scan, or pass `label_is_sensitive=` (wrap `detect`) | phone, national ID, email, IBAN, URL, IP, 9+ digits |
| Drop `pct_of_total` columns if any group OR any share cell was hidden | on | The shares would add up to less than 100 (or the reader subtracts the shown ones from 100) and give the hidden part away |
| Remove `min` / `max` / `median` columns | on (`extremes_min_size=None`) | They can be one real person's value. Set `extremes_min_size=N` to show them only for groups with at least N values (N >= `min_group_size`) |
| Sort on visible values only | on | `order_by` on a removed column is ignored; hidden cells sort last |
| Apply `limit` after hiding | on | So a small group cannot be cut off before the guard sees it |
| Row / column caps | 50 / 10 | |
| Notice in Arabic or English | `lang="ar"` | Says what was hidden and why; never says how big a hidden group is |

`ComputeResult` (raw) keeps its group sizes for the guard only; `ProtectedResult` has none. Raw
rows do not print in `repr`, and the raw dump method is `to_raw_dict()` on purpose.

**LLM adapter** (`llm.py`, `planner.py`, `question_gate.py`):

- `request_plan(question, schema, provider, detect)` is the one entry point. The LLM receives
  `{"columns": {alias: {kind, label?}}, "question": masked text}` and a JSON Schema of the plan.
  `label` is the column header, shown only if `detect` found nothing in it (without it the LLM could
  not tell which column "average salary" means). `id` and `secret` columns are not listed at all.
- The question goes through `detect` first; findings become `[PHONE_1]`-style placeholders and the
  originals stay in `GatedQuestion.replacements`, on this machine. If `detect` fails, or still finds
  something in the masked text, nothing is sent (closed-fail).
- Structured output: `AnthropicProvider` sends the plan schema (flattened, no `$ref`) as the input
  schema of a tool (`submit_plan`; `cannot_answer` is the second tool, `tool_choice: auto`, because newer
  models reject forced tool use).
  That shapes the reply; it is NOT the safety layer. `parse_plan` and `validate_plan` still decide,
  and a plan the API accepted can still be rejected locally. Not yet run against the live API.
- Providers: `MockLLM` (tests; records everything it was sent) and `AnthropicProvider` (key in
  `GOVSHIELD_LLM_API_KEY`, model in `GOVSHIELD_LLM_MODEL`, optional `GOVSHIELD_LLM_TIMEOUT`;
  retries 429/5xx/timeouts with backoff; no key = no call; errors carry a code only). Another
  provider only needs `complete(system, user, schema) -> dict`.
- The LLM may answer `{"cannot_answer": true}` (`PlanDeclined`). Anything else must pass `parse_plan`
  and `validate_plan`, so an injected "return the original rows" can only ever become a refused plan.

## Agent loop (Week 3): `govshield_data/agent.py`

    agent = Agent(provider, detect, table_check=scan_for_secrets, alias_values=alias_values)
    proposal = agent.propose(question, schema, df)               # asks the model, computes nothing
    answer = agent.execute(proposal, schema, df, guard=guard)    # after the user approves; local only

- **Observe:** secrets check on the whole table, `detect()` on the question, table values replaced
  (`value_aliases`). Any failure sends nothing.
- **Plan:** one call, then the validator. A refused or unreadable plan is asked again (3 attempts, 5 at
  most); the model gets the refusal codes and positions only. Auth and timeout errors stop at once.
- **Execute:** differencing guard (one per table per session), then `run_protected`.
- **No re-plan after approval:** a blocked or hidden result is final, so the loop never searches for a
  way around a guard.
- The differencing guard has its own `min_group` (default 5). Keep it equal to the output policy's.

## Comparison without / with the Agent (Week 4)

    python eval/agent_compare/compare.py             # needs GOVSHIELD_LLM_API_KEY / _MODEL
    python eval/agent_compare/compare.py --dry-run   # checks the script only

25 questions on the 45-row made-up table. Both modes share every guard, so leaks should be equal and
only the answers can differ. **Not yet run against a real model**, so there is no quality result.

## Still open

- **Differencing across questions:** `engine-data/differencing.py` blocks two nested sets that differ by
  fewer than 5 rows. It does **not** block adding several results: per-department totals (a 3-person
  department hidden) followed by the company total still gives that department's total by subtraction.
- **`median`** now follows the `min`/`max` rule (removed by default). Team to confirm.
- **Placeholders** in filter values are restored locally by `request_plan`; an unmatched one is refused
  (`UNRESOLVED_PLACEHOLDER`).
- **Column kinds:** `classify_column` is a conservative stand-in. Hend's classifier plugs in with
  `TableSchema.from_dataframe(df, classifier)`, same `(name, values) -> kind` signature.
- **`table_load` (Omnia):** the engine takes any DataFrame (strings are fine). When her function
  lands: `df = table_load(path)`, then `TableSchema.from_dataframe(df, classify)`.
