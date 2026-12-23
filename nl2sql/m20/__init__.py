"""Experimental modules (feature-flagged, not default): Track A adaptive computation, Track B adaptive relational context, Track C evidence-driven verification."""
from .context import (ContextConfig, ContextResult, Evidence, Signal, SchemaIndex, adaptive_context, build_context, expand_context,
                      approx_tokens, enabled, unconditional_graph_expand)

__all__ = ["ContextConfig", "ContextResult", "Evidence", "Signal", "SchemaIndex", "adaptive_context", "build_context", "expand_context",
           "approx_tokens", "enabled", "unconditional_graph_expand"]
