"""R2 scripted operational qualification (execution modes T0 to T2; no language model).

scripted_endpoint: a local OpenAI-compatible server that answers from a scenario script, with fault injection and a wire ledger.
oracles:           independent execution of statements, canonical row hashes, the three correctness tiers, raw CSV checks and the denied-name scanner.
manifest:          the screenshot and artifact manifest and its checker (execution_mode and mode_label on every entry).
Nothing here is part of the runtime; a scripted endpoint exercises the real model client, the gateway, the checks, the approval and the export, and says nothing about model behaviour."""
