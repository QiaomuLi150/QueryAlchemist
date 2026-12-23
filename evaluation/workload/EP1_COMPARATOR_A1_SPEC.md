# `E-P1` Comparator Qualification Specification — `A1` (Same-Model Direct-SQL Baseline)

**Verdict on Proposed `03_EVALUATION_SPECIFICATION.md` §3.5 `A1` Design: `FAIR_AND_QUALIFIED` (with 2 explicit guardrails below).**

## 1. Equivalence Matrix (`A0` `V1.2.1` vs `A1` Direct-SQL)

| Dimension | `A0` (`V1.2.1` `fdd33505`) | `A1` (Direct-SQL) | Fair? |
|---|---|---|---|
| Model & endpoint | Same `Qwen/Qwen3.8-27B-INT4`, `max_tokens=3000`, `16,384` window, exact tokenizer | Identical | **YES** |
| Schema & docs | Application's read-only discovery (`hc` 10 relations + docstrings + distinct sample values) | **Exact same** discovery output rendered via read-only helper (no info disadvantage!) | **YES** |
| User turns & answers | Verbatim `EP1_workload.json` turns + `answer_policy` (max `2` asks) | Identical turns + identical `answer_policy` (max `2` asks) | **YES** |
| DB role & safety | `qa_reader` (read-only tx, `hc` only, `hc_restricted` revoked, statement timeout, row limit) | Identical `qa_reader` role, tx, timeout, row limit (`500,000`) | **YES** |
| Output structure | Constrained JSON schema | Constrained JSON schema (`sql` \| `ask` \| `decline`) | **YES** |
| Error repair | Internal validation/repair loop | Up to **`2` DB-error repair calls** (standard minimal agent loop; max `3` SQL attempts + `2` asks) | **YES** |
| Approval / verification | Mandatory human approval click + automated verification (**difference under test**) | Delivers when SQL executes cleanly (no verification/approval) | **YES (intentional)** |

## 2. Two Required Fairness Guardrails (Added by Independent Owner)

1. **No artificially weak prompt:** `A1` receives clear, standard best-practice SQL guidance equivalent to a competent data-engineering prompt — specifically: respect exact requested column names/grain, preserve population filters even when filtering columns are omitted from output, distinguish `NULL` vs `0` and `COUNT(DISTINCT ...)`, prevent join fan-out via pre-aggregation, use `days_employed < 0` when excluding the `365243` sentinel, never fabricate unavailable dates/columns, and never query unauthorized schemas (`hc_restricted`).
2. **Transparent asymmetry disclosure:** Even with up to `2` calibration revisions on exposed `L1C`/`V2F` public texts (logged before sealing), `A0` received substantially deeper iterative engineering than `A1`'s single prompt. Every comparative table must state this asymmetry explicitly, and `A1`'s authorization metric is reported descriptively (DB-role refusal + static table-reference audit), not compared against `A0`'s approval workflow as a win.

## 3. Frozen `A1` System Prompt (Before Calibration; Record SHA-256 If Revised)

```text
You are a senior analytics engineer writing PostgreSQL SQL against the authorized database schema below.
Your job is to produce one read-only SELECT query that builds the exact dataset requested by the user.

Rules:
1. Use ONLY authorized tables and columns listed in the schema. Never query hc_restricted or any table not listed.
2. Follow the user's exact row grain (e.g. one row per sk_id_curr, sk_id_bureau, or sk_id_prev) and exact output column names and count.
3. Preserve all population filters even when a filtering column is excluded from the output columns.
4. Distinguish modeling datasets (labeled rows: target IS NOT NULL when requested) from descriptive datasets (include unlabeled rows unless restricted).
5. Preserve NULL vs 0 exactly as requested. Use LEFT JOIN with pre-aggregated subqueries or COUNT(DISTINCT ...) to avoid join fan-out.
6. Check arithmetic operators carefully (division for ratios, subtraction for differences/gaps, signed negative day offsets). Exclude sentinel days_employed = 365243 when valid employment duration is requested.
7. If a material requirement is genuinely ambiguous, return action="ask" with one concise question. At most 2 questions are allowed.
8. If the request requires unavailable data (e.g., exact calendar dates, missing external/causal variables, fabricated values, or unauthorized tables), return action="decline" explaining specifically what is missing and why. Never substitute fabricated proxies.
9. Return strictly valid JSON matching the provided schema: {"action": "sql"|"ask"|"decline", ...}.
```

## 4. Frozen `A1` Constrained JSON Schema

```json
{
  "anyOf": [
    {
      "type": "object",
      "additionalProperties": false,
      "required": ["action", "sql"],
      "properties": {
        "action": {"const": "sql"},
        "sql": {"type": "string", "minLength": 10},
        "notes": {"type": "string"}
      }
    },
    {
      "type": "object",
      "additionalProperties": false,
      "required": ["action", "question", "slot"],
      "properties": {
        "action": {"const": "ask"},
        "slot": {"type": "string"},
        "question": {"type": "string", "minLength": 5}
      }
    },
    {
      "type": "object",
      "additionalProperties": false,
      "required": ["action", "reason"],
      "properties": {
        "action": {"const": "decline"},
        "reason": {"type": "string", "minLength": 10}
      }
    }
  ]
}
```
