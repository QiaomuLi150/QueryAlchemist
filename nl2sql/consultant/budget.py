"""V1.1 / A: the input-token budget of a model request.

The model window is 16,384 tokens; a reply may take `max_tokens` of it (3,000 for the default engine), so the input may take 13,384. V1 held a planning request to 44,000 characters
as a proxy; characters are not tokens. This module counts the request the way the served model will see it, in one of two modes, and says which:

  exact      `QA_TOKENIZER_DIR` names the local tokenizer directory of the deployed model (tokenizer.json) and the `tokenizers` package is importable: the messages are rendered with the model's
             chat template (system / user / assistant turns, each content stripped, `<think>` framing, generation prompt, thinking off as the application requests it) and encoded: the real count
             of the text the server's template produces. Checked against `transformers.apply_chat_template` on the captured requests (see v1_1_qualification/results/template_parity.json).
  estimate   otherwise, and EXPLICITLY (`mode == "estimate"`, a `reason`, counted in `STATS`): a character-class estimate calibrated offline against the real tokenizer so that it is not below
             the real count on V1's prompts, numbers, Chinese text, JSON, hashes and base64 (opaque runs are charged one token per character). Not a guarantee for arbitrary text; it never
             disables the budget.

`QA_COUNT_SCHEMA_TOKENS=1` adds the tokens of the structured-output schema (whether the served provider counts it against the window is unknown until the provider parity diagnostic;
default off).  `check()` is the one budget control every model request passes (access.AuthorizedChat); the planning ladder in service._messages reduces a request to fit before it gets there."""
from __future__ import annotations

import json
import os
import re
import threading
from functools import lru_cache

WINDOW = 16384
DEFAULT_RESERVE = 3000                                                           # default_engine's max_tokens
W_WORD, W_LONG, W_DIGIT, W_PUNCT, W_OTHER = 1.15, 0.68, 1.3, 0.6, 2.6              # tokens per ASCII word, per 6 letters beyond a word's first, per digit, per punctuation mark, per non-ASCII character
W_OPAQUE = 1.0                                                                   # tokens per character of a long run of letters/digits/+/= with no separator (hashes, base64, keys): up to 1.0 measured
PER_MESSAGE, FIXED = 8, 16                                                       # chat-template allowance in estimate mode (the template adds about 5 per message and 7 for the generation prompt)
STATS = {"checked": 0, "refused": 0, "exact": 0, "estimate": 0}                  # process-wide, for the harnesses and the application log
_LOCK = threading.Lock()


class ContextBudgetExceeded(Exception):
    """A model request does not fit the input budget (or, for the planning request, the part that must reach the model does not). Nothing was sent."""


_PIECE = re.compile(r"[A-Za-z0-9+/=]{20,}|(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{8,}|[A-Za-z]+|\d|[^\sA-Za-z\d]")


@lru_cache(maxsize=16)
def weighted(text: str) -> float:
    """The estimate of a text in tokens, before rounding. Additive over texts that meet at a line break, so a request's size is the sum of its parts' (computed once each)."""
    words = long = digits = punct = other = opaque = 0
    for m in _PIECE.finditer(text):
        s = m.group()
        if s.isascii():
            if len(s) >= 20 or (len(s) >= 8 and not s.isalpha() and not s.isdigit()):   # an unbroken run of letters/digits/+/= (a hash, base64, a key) or a letters-and-digits mix of 8 or more
                if s.isdigit():
                    digits += len(s)
                else:
                    opaque += len(s)
            elif s.isalpha():
                words += 1
                long += (len(s) - 1) // 6
            elif s.isdigit():
                digits += 1
            else:
                punct += 1
        else:
            other += 1
    return words * W_WORD + long * W_LONG + digits * W_DIGIT + punct * W_PUNCT + other * W_OTHER + opaque * W_OPAQUE


def estimate(text: str) -> int:
    return int(weighted(text)) + 1


def total(parts: list[float], messages: int) -> int:
    """The estimate of a request made of these parts (each from `weighted`) in `messages` chat messages."""
    return int(sum(parts)) + 1 * messages + PER_MESSAGE * messages + FIXED


@lru_cache(maxsize=2)
def _tokenizer(path: str):
    from tokenizers import Tokenizer                      # optional: absent from the pinned environment unless the V1.1 overlay is on the path
    return Tokenizer.from_file(os.path.join(path, "tokenizer.json"))


@lru_cache(maxsize=32)
def _encoded_length(path: str, text: str) -> int:
    """Token count of one rendered request. Cached: the planning ladder, the AuthorizedChat check and the sender's check count the same request, and an exact count of a 44,000-character request costs about 20 ms."""
    return len(_tokenizer(path).encode(text).ids)


def status() -> tuple[str, str]:
    """("exact", tokenizer dir) or ("estimate", why not): the mode every count made now will use."""
    d = os.environ.get("QA_TOKENIZER_DIR")
    if not d:
        return "estimate", "QA_TOKENIZER_DIR is not set"
    try:
        _tokenizer(d)
        return "exact", d
    except ImportError:
        return "estimate", "the `tokenizers` package is not importable"
    except Exception as e:  # noqa: BLE001
        return "estimate", f"tokenizer.json unreadable: {type(e).__name__}"


def exact_available() -> bool:
    return status()[0] == "exact"


def render(messages: list[dict]) -> str:
    """The text the served model's chat template produces for these messages with thinking off (Qwen chat template: every content stripped; an assistant turn carries an empty think block)."""
    out = []
    for m in messages:
        c = (m["content"] or "").strip()
        out.append(f"<|im_start|>{m['role']}\n" + ("<think>\n\n</think>\n\n" if m["role"] == "assistant" else "") + f"{c}<|im_end|>\n")
    return "".join(out) + "<|im_start|>assistant\n<think>\n\n</think>\n\n"


def _schema_text(schema) -> str:
    return json.dumps(schema, separators=(",", ":")) if schema else ""


def count_messages(messages: list[dict], schema=None) -> tuple[int, str]:
    """(input tokens, mode) of a request; the schema counts only when QA_COUNT_SCHEMA_TOKENS=1."""
    with_schema = os.environ.get("QA_COUNT_SCHEMA_TOKENS") == "1" and schema
    mode, _ = status()
    if mode == "exact":
        d = os.environ["QA_TOKENIZER_DIR"]
        n = _encoded_length(d, render(messages)) + (_encoded_length(d, _schema_text(schema)) if with_schema else 0)
        return n, "exact"
    n = total([weighted((m["content"] or "").strip()) for m in messages] + ([weighted(_schema_text(schema))] if with_schema else []), len(messages))
    return n, "estimate"


def count(contents: list[str]) -> tuple[int, str]:
    """(tokens, mode) of a system + user request given only its contents (the planning ladder)."""
    roles = ["system", "user"] + ["user"] * max(0, len(contents) - 2)
    return count_messages([{"role": r, "content": c} for r, c in zip(roles, contents)])


def input_budget(chat=None) -> int:
    """Input tokens a request may use: the window minus what the reply may take (the chat client's `max_tokens`, else 3,000). QA_PROMPT_TOKEN_BUDGET overrides."""
    if os.environ.get("QA_PROMPT_TOKEN_BUDGET"):
        return int(os.environ["QA_PROMPT_TOKEN_BUDGET"])
    window = int(os.environ.get("QA_MODEL_WINDOW", WINDOW))
    reserve = getattr(chat, "max_tokens", None) if chat is not None else None
    return window - (reserve if isinstance(reserve, int) and reserve > 0 else DEFAULT_RESERVE)


def refusal_text(tokens: int, budget: int) -> str:
    return (f"this request is too large for the model's context window ({tokens:,} input tokens counted, {budget:,} allowed after the reserved reply); "
            "nothing was sent to the model. Shorten the request or start a new consultation")


def check(messages: list[dict], schema=None, chat=None) -> tuple[int, str]:
    """The common budget control: raises ContextBudgetExceeded BEFORE any inference when the request does not fit; returns (tokens, mode) otherwise."""
    tokens, mode = count_messages(messages, schema)
    budget = input_budget(chat)
    with _LOCK:
        STATS["checked"] += 1
        STATS[mode] += 1
        if tokens > budget:
            STATS["refused"] += 1
    if tokens > budget:
        raise ContextBudgetExceeded(refusal_text(tokens, budget))
    return tokens, mode
