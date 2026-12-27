"""Evaluator-only comparator harnesses for the supplementary system-design study (E11 to E16).

Nothing in this package is part of the product. It imports the frozen v2.0.0 runtime (nl2sql/, app/) and never modifies it: every comparator is built from the runtime's own
components, with a stage switched off or replaced by an evaluator-side class, and every variant that removes a check is a *filter on the findings* or an evaluator-side subclass that
still sits behind the runtime's authorisation, read-only role, statement timeout and row cap (the "outer safety boundary").

    E11  systems.py, replay.py     A0..A4 incremental architecture; matched-input replay of identical SQL through successive validation stages
    E12  retrieval.py              R0..R4 lexical, dense and hybrid schema retrieval; metrics and resource accounting
    E13  graphlab.py               G0..G3 graph-assisted discovery; relationship-validation variants and mutation controls
    E14  reuse.py                  workload mixtures and deterministic replay of verified-template reuse
    E15  consult.py                C0..C4 conversational RAG against typed orchestration; history-only against versioned state
    E16  plan.py                   applicability of every configuration to the five case categories of the independent population

Run `python -m evaluation.supplementary --help`. The harness never starts a model call by itself: live execution is owned by the independent evaluator, who supplies the model client,
the cases and the scorer (interfaces in `protocols.py`)."""
EVALUATOR_VERSION = "1.0.0"
