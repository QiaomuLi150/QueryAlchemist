"""The manifest of the frozen evaluator: what it is built on, what it contains, how to run it, what it needs and what it cannot isolate.

The manifest records the base (the frozen runtime and its pack), a content hash of every evaluator file and the digest of every configuration. The commit and tree that hold the manifest are recorded
outside it (a document cannot contain the hash of the commit that holds it): see the freeze note beside the hand-off."""
from __future__ import annotations

import platform

from . import EVALUATOR_VERSION
from .configs import validate_all
from .identity import evaluator_files, runtime_identity
from .plan import MATRIX, REASONS

COMMANDS = [
    ("validate", "python -m evaluation.supplementary validate", "configuration validation against the runtime's real defaults; runtime and pack identity; no model call"),
    ("matrix", "python -m evaluation.supplementary matrix", "the applicability matrix"),
    ("plan", "python -m evaluation.supplementary plan --cases CASES.json [--reuse PROBE.json] [--out PLAN.json]", "the live, derived and offline evaluations the population requires, and a planning bound for the request cap"),
    ("preflight", "python -m evaluation.supplementary preflight [--model-url URL] [--embed-url URL] [--dsn DSN]", "read-only: model listings, GPU snapshot, database identity and read-only role, resources"),
    ("run", "python -m evaluation.supplementary run --authorized-by WHO --chat pkg.mod:factory --simulator pkg.mod:Class --dsn DSN --cases CASES.json --systems A1,A3,A4,C0,C1,C2 --ledger LEDGER.jsonl --cap N", "LIVE: the independent evaluator's campaign; refuses without --authorized-by; resumable; hard cap on wire attempts"),
    ("replay", "python -m evaluation.supplementary replay --ledger LEDGER.jsonl --dsn DSN [--scorer pkg.mod:Class] --out replay.json", "A0, A1, A2 outcomes derived from one live A1 attempt; no model call"),
    ("retrieval-dev", "python -m evaluation.supplementary retrieval-dev --assets DIR --embedder synthetic|openai [--authorized-by WHO] --out R.json", "E12 on exposed development material; a live embedder needs --authorized-by"),
    ("graph-dev", "python -m evaluation.supplementary graph-dev --assets DIR --out G.json", "E13 discovery, validation variants, mutation controls, scope probe, graph scale; no model call"),
    ("reuse-replay", "python -m evaluation.supplementary reuse-replay --assets DIR --out U.json", "E14 mixtures 0 to 100 percent, environment controls, oracle correctness, path costs; scripted model"),
    ("state-replay", "python -m evaluation.supplementary state-replay --out S.json", "E15 stale approval and stale artifacts, versioned against history-only behind the outer boundary; scripted model"),
    ("scale", "python evaluation/supplementary/scaleprobe.py --dim 2048 --out scale.json", "dense search mechanism cost; standalone; faiss when available (the Anaconda interpreter)"),
    ("verify", "python -m evaluation.supplementary verify [--manifest FILE]", "checks that every evaluator file and the runtime are exactly what the manifest recorded (exit 1 otherwise): the evaluator's acceptance of the freeze"),
    ("smoke", "python -m evaluation.supplementary smoke", "every deterministic path once, with test doubles"),
    ("manifest", "python -m evaluation.supplementary manifest --out SUPPLEMENTARY_COMPARATOR_MANIFEST.json", "this file"),
]

RESOURCES = {
    "retrieval_bm25_bm25f": "CPU only; milliseconds per request; no index beyond the runtime's own",
    "retrieval_dense_hybrid": ("one embedding per table document (100 for the original database) and one per query (plus one per expansion step); a 2048-dimension float32 index of 100 tables is 0.8 MiB; "
                               "development parameter selection over the exposed workloads is about 100 documents + 350 scenario messages + 300 Dataset A questions, a few hundred short texts in batches of 16; "
                               "the embedding service is shared and its GPU is busy (preflight records the conditions); no model is downloaded or fine-tuned"),
    "scale_probe": "numpy; 50,000 x 2048 float32 vectors need about 400 MiB; faiss is optional and present only in the Anaconda interpreter",
    "replay_and_controls": "a disposable PostgreSQL (the runtime's own loader), about a second to start; no GPU",
    "live_campaign": "owned by the independent evaluator: the model endpoint, the cap, the cases, the simulator and the scorer",
}

ISOLATION_LIMITATIONS = [
    "A0 and A1 differ from A2 in what they decide, not in what they may do: all three execute through the runtime's governed session (PostgreSQL dry run, approval, read-only role, statement timeout, row cap). Approval binding and the verification report cannot change the result of an unaltered statement, so their value is measured by the deterministic controls, not by the live comparison.",
    "A0 has no semantic static checks, but the gateway's dry run still refuses statements PostgreSQL cannot plan; those are counted as gateway rejections, not as governance decisions.",
    "A0 and A2 are derived from A1 receipts. A live A0 or A2 attempt is not exactly repeatable even at temperature 0 on a shared server; the derivation is checked, not assumed.",
    "A3 and A4 differ only by verified executable reuse. Where no template can match, they are the same run; the harness schedules A4 only where the reuse probe says a template could apply (and always for recurring cases).",
    "The runtime's model client retries transient errors twice by default. The evaluator sets transport retries to 0 (an evaluator deviation from the shipped client behaviour, applied to every arm) so that the request ledger counts wire attempts exactly; a nonzero setting is allowed and every attempt is then counted.",
    "Dense and hybrid retrieval use exact in-memory search over one document per table. Their latency is not the performance of a production vector database, and no production vector database was tried. Dense results depend on the embedding model, which is the only one available here and is served from a shared GPU.",
    "Parameters of the dense and hybrid rankers are set on exposed development material (Dataset A and the development split of B and C) and frozen before the independent workload; those workloads were used throughout earlier development, so development numbers are not held-out evidence.",
    "Graph validation variants are filters on the runtime checker's findings. They show what the checker would have flagged, on controls built from the declared graph or mutated from exposed gold SQL; they are not measurements of model-written SQL until the evaluator's proposals are replayed through them.",
    "The retrieval case-level gold (required tables) of the independent population is the evaluator's; the harness never sees it. A required-table label is a judgement about analytical need, and a declared path is not proof that a join is appropriate or that it preserves the grain.",
    "C0 and C1 carry the runtime's own consulting guidance without the typed-action protocol; a different prompt could do better or worse. They are a fair, not an exhaustive, conversational baseline.",
    "C2's history-only state is isolated by a shadow versioned workspace and an outer boundary. It measures how often the unsafe proposal would have occurred, never whether it can execute: nothing stale ever runs in any arm.",
    "Reuse mixtures are controlled eligibility shares, a sensitivity axis, not estimates of how often analysts recur. The matcher's perfect behaviour on constructed variants is a property of the literal-matching policy, not evidence about natural requests.",
    "Per-hit costs recorded by an earlier campaign are used in a projection only when the pack digest, model and defaults are identical to the current run; otherwise the projection needs the evaluator's live measurement.",
    "GPU memory of the embedding service cannot be attributed on a shared GPU; the harness records a snapshot of the conditions, not the service's footprint.",
]


def build_manifest() -> dict:
    return {"evaluator_version": EVALUATOR_VERSION, "kind": "evaluator-only comparator harnesses for the supplementary study (E11 to E16); not part of the product",
            "base": {"runtime": runtime_identity(), "note": "the runtime is the published v2.0.0 runtime, unchanged; every comparator is built from its components"},
            "configurations": validate_all(), "applicability_matrix": MATRIX, "applicability_reasons": REASONS, "commands": [{"name": n, "command": c, "purpose": p} for n, c, p in COMMANDS],
            "resource_requirements": RESOURCES, "isolation_limitations": ISOLATION_LIMITATIONS, "interfaces": {"CaseInput": "case_id, category, turns, meta (public metadata only)",
                                                                                                           "UserSimulator": "next_message(transcript, case, turn_idx), on_proposal(proposal, case)",
                                                                                                           "Scorer": "score(case_id, arm, publication) -> {correct: bool|None, ...}"},
            "python": {"version": platform.python_version(), "executable_note": "tests run in the NL2SQL venv (numpy 2.x, psycopg, sqlglot, openai); scaleprobe also runs in the Anaconda interpreter (numpy 1.26, faiss)"},
            "evaluator_files": evaluator_files()}
