"""Field-aware BM25F with grounded consumer-credit aliases (recovered).

Recovered unchanged in behaviour from the M9-P3-PREP.2/.3 retrieval work of the private development history: `scale_benchmark/retrieval_optimization/field_sparse.py`, commit 9389f42.
Only the tokenizer import changed: the historical file imported `bm25_tokens` from the old private `nl2sql.retrieval`
module, which this repository does not contain, so the same 8-line tokenizer is carried here (`bm25_tokens`, below).

Four metadata fields are scored with independent length normalisation (table identity, introduction, column names, column descriptions) plus a small dictionary of
domain aliases and light morphology. Aliases are grounded consumer-credit terminology and standard abbreviations; they were written against the invented 100-table
catalog and its development workloads, not against Dataset A. The historical best configuration scores column descriptions at weight 0 (`use_col_descs=False`); column
descriptions are used at the column-selection stage instead (see index.py).
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

import numpy as np

_WORD = re.compile(r"[A-Za-z0-9]+(?:_[A-Za-z0-9]+)*")


def bm25_tokens(text: str) -> list[str]:
    """Lowercase only; no stemming or stopwords. A snake_case identifier yields itself AND its parts (exact and partial match)."""
    out = []
    for w in _WORD.findall(text):
        w = w.lower()
        out.append(w)
        if "_" in w:
            out.extend(w.split("_"))
    return out

ALIAS_VERSION = "fin-alias-v1"

# Grounded consumer-credit terminology & standard financial abbreviations ONLY
# (never encodes benchmark questions or specific gold table IDs).
DOMAIN_ALIASES: dict[str, tuple[tuple[str, float], ...]] = {
    # Standard abbreviations
    "dpd": (("days", 0.70), ("past", 0.70), ("due", 0.70), ("delinquency", 0.60)),
    "dti": (("debt", 0.75), ("income", 0.75), ("ratio", 0.65)),
    "ltv": (("loan", 0.65), ("value", 0.65), ("property", 0.55), ("collateral", 0.55)),
    "ead": (("exposure", 0.75), ("default", 0.75), ("drawn", 0.60)),
    "pd": (("probability", 0.75), ("default", 0.75)),
    "lgd": (("loss", 0.75), ("given", 0.65), ("default", 0.70), ("recovery", 0.55)),
    "apr": (("annual", 0.65), ("percentage", 0.65), ("rate", 0.70), ("interest", 0.60)),
    "ach": (("autopay", 0.65), ("bank", 0.55), ("payment", 0.60)),
    "kyc": (("identity", 0.70), ("verification", 0.70)),
    "fico": (("credit_score", 0.70), ("score", 0.65)),
    "pmi": (("mortgage", 0.65), ("insurance", 0.70)),
    # Entity / business synonym families
    "borrower": (("consumer", 0.75),),
    "borrowers": (("consumer", 0.75), ("consumers", 0.70)),
    "customer": (("consumer", 0.65),),
    "customers": (("consumer", 0.65), ("consumers", 0.60)),
    "obligor": (("consumer", 0.65), ("tradeline", 0.45)),
    "obligors": (("consumer", 0.65), ("ownership", 0.45)),
    "facility": (("tradeline", 0.65), ("account", 0.55)),
    "facilities": (("tradelines", 0.65), ("tradeline", 0.65), ("accounts", 0.55)),
    "revolving": (("credit_tradelines", 0.30), ("utilization", 0.35), ("tradeline", 0.50)),
    "arrears": (("delinquency", 0.70), ("past_due", 0.65), ("overdue", 0.60)),
    "overdue": (("delinquency", 0.65), ("past_due", 0.70), ("late", 0.50)),
    "late": (("delinquency", 0.55), ("past_due", 0.55)),
    "delinquent": (("delinquency", 0.70),),
    "salary": (("income", 0.70), ("payroll", 0.60), ("gross", 0.45)),
    "pay": (("income", 0.50), ("payment", 0.50), ("payroll", 0.50)),
    "earnings": (("income", 0.70), ("payroll", 0.55)),
    "compensation": (("income", 0.65),),
    "wage": (("income", 0.65), ("payroll", 0.65)),
    "dwelling": (("property", 0.60), ("residence", 0.65), ("demographics", 0.45)),
    "home": (("mortgage", 0.60), ("property", 0.60)),
    "housing": (("mortgage", 0.55), ("property", 0.55), ("residence", 0.55)),
    "car": (("auto", 0.70), ("vehicle", 0.70)),
    "vehicle": (("auto", 0.70),),
    "remittance": (("payment", 0.75),),
    "remittances": (("payment", 0.75), ("payments", 0.65)),
    "repayment": (("payment", 0.65), ("repayment", 0.65)),
    "repayments": (("payment", 0.65), ("payments", 0.65)),
    "installment": (("payment", 0.45), ("schedule", 0.45), ("tradeline", 0.40)),
    "headroom": (("limit", 0.65), ("available", 0.55)),
    "cap": (("limit", 0.60),),
    "caps": (("limit", 0.60), ("limits", 0.55)),
    "ceiling": (("limit", 0.60),),
    "ceilings": (("limit", 0.60), ("limits", 0.55)),
    "usage": (("utilization", 0.75),),
    "consumption": (("utilization", 0.55),),
    "scorecard": (("credit_score", 0.60), ("score", 0.60)),
    "rating": (("score", 0.55), ("grade", 0.50)),
    "ratings": (("score", 0.50), ("grade", 0.55), ("risk", 0.45)),
    "phone": (("telecom", 0.75),),
    "cellular": (("telecom", 0.75),),
    "wireless": (("telecom", 0.75),),
    "broadband": (("telecom", 0.70),),
    "energy": (("utility", 0.75),),
    "water": (("utility", 0.65),),
    "bank": (("lender", 0.70),),
    "banks": (("lender", 0.70), ("lenders", 0.65)),
    "lending": (("lender", 0.55), ("credit", 0.50)),
    "institution": (("lender", 0.65),),
    "institutions": (("lender", 0.65), ("lenders", 0.60)),
    "complaint": (("dispute", 0.70),),
    "complaints": (("dispute", 0.70), ("disputes", 0.65)),
    "contesting": (("dispute", 0.65),),
    "forbearance": (("hardship", 0.75),),
    "collector": (("collection", 0.65), ("agency", 0.55)),
    "agency": (("collection", 0.50), ("agencies", 0.50)),
    "pulls": (("inquiry", 0.70), ("inquiries", 0.65)),
    "pull": (("inquiry", 0.65),),
    "segment": (("tier", 0.50), ("segment", 0.70)),
    "segments": (("tier", 0.45), ("segments", 0.70)),
    "bracket": (("band", 0.65),),
    "brackets": (("band", 0.65), ("bands", 0.60)),
}

_STOPWORDS = frozenset({
    "the", "a", "an", "of", "and", "or", "to", "in", "for", "on", "by", "with",
    "is", "are", "as", "at", "this", "that", "from", "into", "their", "its",
    "what", "which", "how", "many", "show", "find", "list", "compute", "calculate",
    "report", "compare", "evaluate", "summarize", "measure", "track", "analyze",
    "count", "average", "total", "mean", "across", "per", "each", "all",
})


def _morph_base(tok: str) -> str | None:
    """Deterministic lightweight singular/lemma suffix reduction for tokens >= 4 chars."""
    if len(tok) < 4 or "_" in tok:
        return None
    if tok.endswith("ies") and len(tok) > 5:
        return tok[:-3] + "y"
    if tok.endswith(("sses", "ches", "shes", "xes")) and len(tok) > 5:
        return tok[:-2]
    if tok.endswith("s") and not tok.endswith(("ss", "us", "is")) and len(tok) > 4:
        return tok[:-1]
    return None


def field_tokens(text: str, *, include_morph: bool = False) -> list[str]:
    """Tokenize preserving snake_case + parts (optionally adding lightweight morphology)."""
    toks = bm25_tokens(text)
    if not include_morph:
        return toks
    out: list[str] = []
    for t in toks:
        out.append(t)
        base = _morph_base(t)
        if base and base not in _STOPWORDS:
            out.append(base)
    return out


def expand_query_weights(query: str, *, use_aliases: bool = True) -> dict[str, float]:
    """Compute weighted query term bag combining verbatim tokens (1.0), soft morphology (0.55), and aliases."""
    q_toks = bm25_tokens(query)
    weights: dict[str, float] = {}
    for t in q_toks:
        weights[t] = weights.get(t, 0.0) + 1.0
        base = _morph_base(t)
        if base and base not in _STOPWORDS:
            weights[base] = max(weights.get(base, 0.0), 0.55)
        if use_aliases and t in DOMAIN_ALIASES:
            for exp_tok, w in DOMAIN_ALIASES[t]:
                for part in bm25_tokens(exp_tok):
                    if part not in _STOPWORDS:
                        weights[part] = max(weights.get(part, 0.0), w * 0.85)
    return weights


@dataclass(frozen=True)
class FieldWeights:
    """Small justified set of BM25F field weights and length-normalization slopes."""

    w_identity: float = 0.85
    b_identity: float = 0.45
    w_intro: float = 1.00
    b_intro: float = 0.50
    w_col_names: float = 1.40
    b_col_names: float = 0.22
    w_col_descs: float = 0.0
    b_col_descs: float = 0.20
    k1: float = 1.4


@dataclass(frozen=True)
class CompactBM25F:
    """Q1: Pre-weighted BM25F inverted NumPy posting index (stateless & thread-safe)."""

    ids: tuple[str, ...]
    n: int
    vocab_doc_idx: dict[str, np.ndarray]
    vocab_weights: dict[str, np.ndarray]
    idf: dict[str, float]
    weights: FieldWeights
    alias_version: str = ALIAS_VERSION
    use_aliases: bool = True

    @classmethod
    def build_from_tables(
        cls,
        tables: list[dict[str, Any]],
        *,
        fw: FieldWeights | None = None,
        use_col_descs: bool = False,
        use_aliases: bool = True,
    ) -> "CompactBM25F":
        fw = fw or FieldWeights()
        sorted_tables = sorted(tables, key=lambda t: t["table_id"])
        ids_t = tuple(t["table_id"] for t in sorted_tables)
        n = len(ids_t)

        # Build distinct fields per table without duplicating table_id into identity twice
        cdesc_w = fw.w_col_descs if (use_col_descs and fw.w_col_descs > 0) else (0.40 if use_col_descs else 0.0)
        f_specs = (
            ("identity", fw.w_identity, fw.b_identity),
            ("intro", fw.w_intro, fw.b_intro),
            ("col_names", fw.w_col_names, fw.b_col_names),
            ("col_descs", cdesc_w, fw.b_col_descs),
        )

        field_tfs: dict[str, list[Counter]] = {fn: [] for fn, _, _ in f_specs}
        field_lens: dict[str, list[int]] = {fn: [] for fn, _, _ in f_specs}
        doc_vocab_union: list[set[str]] = []

        for t in sorted_tables:
            id_toks = field_tokens(t["table_id"])
            intro_toks = field_tokens(t.get("introduction") or t.get("description", ""))
            cname_toks = field_tokens(" ".join(c["name"] for c in t.get("columns", [])))
            cdesc_txt = " ".join(c.get("description", "") for c in t.get("columns", [])) if cdesc_w > 0 else ""
            cdesc_toks = field_tokens(cdesc_txt) if cdesc_txt else []

            per_f = {"identity": id_toks, "intro": intro_toks, "col_names": cname_toks, "col_descs": cdesc_toks}
            u_set: set[str] = set()
            for fn, toks in per_f.items():
                c = Counter(toks)
                field_tfs[fn].append(c)
                field_lens[fn].append(len(toks))
                u_set.update(c.keys())
            doc_vocab_union.append(u_set)

        avg_lens = {fn: (sum(ls) / max(n, 1)) or 1.0 for fn, ls in field_lens.items()}

        # Precompute per-document posting list with BM25F length-normalized pseudo-TF
        raw_doc: dict[str, list[int]] = defaultdict(list)
        raw_pseudo_tf: dict[str, list[float]] = defaultdict(list)

        for di in range(n):
            for term in doc_vocab_union[di]:
                pseudo_tf = 0.0
                for fn, w_f, b_f in f_specs:
                    if w_f <= 0.0:
                        continue
                    tf_f = field_tfs[fn][di].get(term, 0)
                    if tf_f:
                        norm = 1.0 - b_f + b_f * (field_lens[fn][di] / avg_lens[fn])
                        pseudo_tf += w_f * (tf_f / max(norm, 1e-6))
                if pseudo_tf > 0.0:
                    raw_doc[term].append(di)
                    raw_pseudo_tf[term].append(pseudo_tf)

        vocab_doc_idx: dict[str, np.ndarray] = {}
        vocab_weights: dict[str, np.ndarray] = {}
        idf: dict[str, float] = {}
        k1 = fw.k1
        k1_plus_1 = k1 + 1.0

        for term, d_list in raw_doc.items():
            ptf_list = raw_pseudo_tf[term]
            df = len(d_list)
            t_idf = math.log(1.0 + (n - df + 0.5) / (df + 0.5))
            idf[term] = t_idf
            scale = t_idf * k1_plus_1
            weights_arr = [scale * ptf / (k1 + ptf) for ptf in ptf_list]
            d_np = np.asarray(d_list, dtype=np.int32)
            w_np = np.asarray(weights_arr, dtype=np.float64)
            d_np.setflags(write=False)
            w_np.setflags(write=False)
            vocab_doc_idx[term] = d_np
            vocab_weights[term] = w_np

        return cls(
            ids=ids_t,
            n=n,
            vocab_doc_idx=vocab_doc_idx,
            vocab_weights=vocab_weights,
            idf=idf,
            weights=fw,
            use_aliases=use_aliases,
        )

    def memory_bytes(self) -> int:
        return sum(a.nbytes for a in self.vocab_doc_idx.values()) + sum(a.nbytes for a in self.vocab_weights.values())

    def search(self, query: str, k: int) -> list[tuple[str, float]]:
        if k <= 0 or self.n == 0:
            return []
        q_weights = expand_query_weights(query, use_aliases=self.use_aliases)
        if not q_weights:
            return []

        scores: np.ndarray | None = None
        v_idx = self.vocab_doc_idx
        v_w = self.vocab_weights
        for term, qw in q_weights.items():
            d_arr = v_idx.get(term)
            if d_arr is None:
                continue
            if scores is None:
                scores = np.zeros(self.n, dtype=np.float64)
            w_arr = v_w[term]
            if qw == 1.0:
                scores[d_arr] += w_arr
            else:
                scores[d_arr] += qw * w_arr

        if scores is None:
            return []

        nz = np.flatnonzero(scores > 0.0)
        if nz.size == 0:
            return []

        ids = self.ids
        if nz.size <= k:
            out = [(ids[int(i)], float(scores[i])) for i in nz]
            out.sort(key=lambda x: (-x[1], x[0]))
            return out

        nz_scores = scores[nz]
        kth = float(-np.partition(-nz_scores, k - 1)[k - 1])
        cand = nz[nz_scores >= kth - 1e-12]
        out = [(ids[int(i)], float(scores[i])) for i in cand]
        out.sort(key=lambda x: (-x[1], x[0]))
        return out[:k]
