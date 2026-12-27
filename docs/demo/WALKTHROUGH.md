# Longer technical walkthrough (15-20 minutes)

> [!NOTE]
> **Historical (v1.x).** This page describes the earlier seven-table consultant (`app/consultant_app.py`, `nl2sql/consultant/`) evaluated on a Home Credit-style synthetic sample. It is kept for the record and for reproducing v1.x results. The current system is described in [the system design](../SYSTEM_DESIGN.md).

For an engineering audience that wants the mechanism. Start with [../guide/ARCHITECTURE_GUIDE.md](../guide/ARCHITECTURE_GUIDE.md) diagrams open. Everything uses the scripted offline demo; say so first.

## 1. Framing (2 min)
Single-turn text-to-SQL versus an analytical objective: grain, measures, population, time, output contract, domain meaning, clarification, governed execution (architecture guide, section 1). The design answer is a separation of roles: model proposes, code checks and computes, person confirms.

## 2. Journey A, narrated through the architecture (6 min)
1. **Options**: the model lists a forecast as feasible; `consultant.py` verifies columns against the live catalogue and overrides feasibility where it is a matter of fact (`NEEDS_CALENDAR`).
2. **The plan is data**: open the `Edit the plan yourself` panel to show the typed fields. Point to `basis` per column and the quote check (`nl2sql/consultant/intent.py`, `requirements.find_quote`).
3. **Temporal reading**: show "more than 365 days before the application" read by `temporal.py` and compared with `days_credit < -365`; mention the closed grammar and "no opinion" outside it.
4. **Compile**: `compile.py` selects the operator family from the typed fields; no model call; show the SQL.
5. **Approval and gateway**: the approval digest; `Engine._authorized` and the grant; `EXPLAIN`-only before approval (show the PostgreSQL log if time: `tests/pg_monitor.py`).
6. **Verification scope**: `scope.py` rewriting; the pinned `REPEATABLE READ` snapshot (`Engine.snapshot`).
7. **Provenance and export**: the Checks tab, "How each column was verified", `specification.json`.

## 3. Journey B: why typed resolution (5 min)
Run B. Stop at step 1 to show the held plan and the unshown claimed quote. At step 3 show that the model request counter does not move. At step 5 make the parameter change while the statement awaits approval: the statement is discarded because the plan hash changed (`workspace._core`); the contract is recomputed and the plan is held again because the change contradicts "914 itself does not count".

## 4. Journey C: the honest part (3 min)
Show C2/C3. Explain `verify.py` recomputes the confirmed plan; the three correctness endpoints; why the grounding check can't catch a genuine quote on the wrong field. Then C4: a source-column fix is not a typed decision, so it costs a model call and a new approval.

## 5. Evidence and limits (3 min)
Evidence report sections 5.5 (paired ablation: successive contrasts p = 1.0, B0 vs B3 p = 0.625, no superiority), 5.6 (M25's independent regressions: the heuristic read silence as absence) and 5.7 (independent M26-F results, disposition B). Then [../guide/LIMITATIONS.md](../guide/LIMITATIONS.md) and [../guide/SECURITY.md](../guide/SECURITY.md).

## Likely deep questions
| Question | Where the answer is |
|---|---|
| Why not derive scope from the SQL? | ADR-0003; `docs/m22_4r2/DECISION.md` *(research archive, not in this repository)* |
| What exactly invalidates an approval? | ADR-0002, ADR-0005; `workspace._core` excludes title and display-only fields |
| How is workspace state replaced on an access change? | ADR-0004; `docs/m24q_r1/ARCHITECTURE.md` *(research archive, not in this repository)* |
| What would a real-model evaluation need? | `docs/m26f/ASSESSMENT_PROPOSAL.md` *(research archive, not in this repository; not authorized)* |
