"""Function allowlist for model- or user-written SQL (closes the M21 limitation: check_sql did not restrict functions).

sqlglot gives ordinary SQL functions (sum, coalesce, round, extract ...) their own node types; everything it does not know - which includes every
PostgreSQL server/admin function (pg_sleep, pg_read_file, set_config, dblink, lo_export, pg_terminate_backend, query_to_xml ...) - parses as an
Anonymous call. Anonymous calls are refused unless listed here, and schema-qualified calls are always refused.
"""
from __future__ import annotations

import sqlglot
from sqlglot import expressions as exp

SAFE = frozenset("""
age array_agg array_length array_position array_to_string bit_and bit_or bool_and bool_or btrim cardinality cbrt ceil ceiling char_length
character_length clock_timestamp concat_ws corr covar_pop covar_samp cume_dist date_bin date_part date_trunc decode dense_rank div encode every
exp factorial first_value floor format initcap isfinite json_agg json_build_object jsonb_agg jsonb_build_object justify_days justify_interval
lag last_value lead left length ln log log10 lower lpad ltrim make_date make_interval md5 mod mode now ntile nth_value octet_length overlay
percent_rank percentile_cont percentile_disc pi position power quote_literal rank regr_avgx regr_avgy regr_count regr_intercept regr_r2
regr_slope regr_sxx regr_sxy regr_syy regexp_matches regexp_replace regexp_split_to_array repeat replace reverse right round row_number
rpad rtrim scale sign split_part sqrt starts_with stddev stddev_pop stddev_samp string_agg string_to_array strpos substr substring to_char
to_date to_number to_timestamp translate trim trim_scale trunc unnest upper var_pop var_samp variance width_bucket
""".split())


def check_functions(sql: str) -> str | None:
    """None when every function call is acceptable, else the reason."""
    try:
        trees = sqlglot.parse(sql, read="postgres")
    except Exception as e:  # noqa: BLE001
        return f"unparseable: {str(e)[:80]}"
    for tree in trees:
        if tree is None:
            continue
        for node in tree.find_all(exp.Anonymous):
            name = (node.name or "").lower()
            if name not in SAFE:
                return f"function not allowed: {name}"
        for dot in tree.find_all(exp.Dot):
            if isinstance(dot.expression, exp.Func):
                return "schema-qualified function calls are not allowed"
    return None
