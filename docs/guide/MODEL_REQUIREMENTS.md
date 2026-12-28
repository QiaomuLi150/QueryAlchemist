# Model requirements (v2)

The consultation application runs on a scripted demo model by default. To use a real model, point it at an OpenAI-compatible chat-completions endpoint. This page states what the client sends, what it assumes, and the one model it has been measured with. For everything else the honest answer is: unknown.

## Configuration

| Variable | Meaning | Default |
|---|---|---|
| `NL2SQL_LLM_URL` | base URL of the endpoint (for example `http://localhost:8006/v1`). **Setting it switches the application from the demo model to the endpoint.** | unset: scripted demo model |
| `NL2SQL_LLM_MODEL` | model name sent in the request | `Qwen/Qwen3.8-27B-INT4` (the author's deployment: set it) |
| `NL2SQL_LLM_API_KEY` | credential sent to the endpoint. Unset or empty sends the constant `EMPTY`, which local servers ignore. The value is never logged, shown, exported or put in provenance; errors from the endpoint are scrubbed of it. | unset |
| `NL2SQL_LLM_TIMEOUT` | seconds per attempt (the page uses 230 unless set; the turn deadline of 240 s bounds every turn) | 90 (client), 230 (page) |
| `NL2SQL_LLM_RETRIES` | retries for connection errors, 429 and 5xx (a timeout is not retried) | 2 |
| `QA_TOKENIZER_DIR` | a local tokenizer directory for exact token counts; otherwise counts are estimated | unset |
| `QA_EXECUTION_MODE` | `T2` declares that the endpoint is a **scripted** server (a test double), so every export and the page say `scripted endpoint (T2)` instead of `live (T3)` | unset: `T3` |

## The request

`POST {NL2SQL_LLM_URL}/chat/completions` with `temperature: 0`, `max_tokens` (3,000 on the page), `response_format: {"type": "json_schema", "json_schema": {"name": "out", "schema": ..., "strict": true}}`, and `chat_template_kwargs: {"enable_thinking": false}` in the body. The endpoint must support **strict JSON-schema output**. The `chat_template_kwargs` field is a vLLM extension; a server that rejects unknown body fields will refuse every request and cannot be used without a code change (not yet made).

## Window

The client assumes a **16,384-token window**: at most 13,384 tokens of input and 3,000 for the reply. A request that cannot fit is refused by the sender with the stop reason `context_budget`, before it leaves the machine. A model with a smaller window will fail; a larger one is not used.

## What has been measured

Only Qwen3.8-27B (BF16, served by vLLM) has been measured, on a shared and loaded host: about 8 tokens per second per stream and a median of about 21 s per request. Nothing is known about other models, other servers, other databases or real users. A development-demonstration qualification (not a benchmark) is planned for the release candidate and has not been run.

## Labels

Every delivered export carries `execution_mode` (`T1` scripted demo model, `T2` scripted endpoint, `T3` live), `model_id`, the software version, the runtime commit and the institutional pack digest. The page caption states the mode. Never describe a `T1` or `T2` run as a live model's behaviour.
