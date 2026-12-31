"""Splink (Fellegi–Sunter) on DuckDB with the same hand-set priors as ``resolve.PRIORS``.

~150 people is too few to train m-probabilities unsupervised, so priors are configured; once enough
``resolution_judgements`` exist they are used as pairwise labels to estimate m (``estimate_m_from_labels``).
"""

from __future__ import annotations

from collections.abc import Iterable

from services.kg.resolve import PRIOR_MATCH, PRIORS, PersonRecord


def _frame(records: Iterable[PersonRecord]):
    import pandas as pd

    rows = []
    for r in records:
        rows.append({"unique_id": r.id, "first": r.first or None, "last": r.last or None,
                     "org": sorted(r.orgs)[0] if r.orgs else None,
                     "github": r.handles.get("github"), "x": r.handles.get("x")})
    return pd.DataFrame(rows)


def splink_probabilities(records: list[PersonRecord], labels: list[tuple[str, str, bool]] | None = None
                         ) -> dict[tuple[str, str], float]:
    try:
        import splink.comparison_library as cl
        from splink import DuckDBAPI, Linker, SettingsCreator, block_on
    except ImportError:
        return {}
    if len(records) < 2:
        return {}

    def mu(*levels: str) -> tuple[list[float], list[float]]:
        return [PRIORS[lv][0] for lv in levels], [PRIORS[lv][1] for lv in levels]

    m_first, u_first = mu("first_exact", "first_close", "first_diff")
    m_last, u_last = mu("last_exact", "last_diff")
    m_org, u_org = mu("org_overlap", "org_none")
    m_h, u_h = mu("handle_equal", "handle_none")
    settings = SettingsCreator(
        link_type="dedupe_only",
        comparisons=[
            cl.JaroWinklerAtThresholds("first", [0.88]).configure(m_probabilities=m_first, u_probabilities=u_first),
            cl.ExactMatch("last").configure(m_probabilities=m_last, u_probabilities=u_last),
            cl.ExactMatch("org").configure(m_probabilities=m_org, u_probabilities=u_org),
            cl.ExactMatch("github").configure(m_probabilities=m_h, u_probabilities=u_h),
        ],
        blocking_rules_to_generate_predictions=[block_on("last")],
        probability_two_random_records_match=PRIOR_MATCH,
        retain_intermediate_calculation_columns=False,
    )
    api = DuckDBAPI()
    linker = Linker(api.register(_frame(records)), settings, log_level=40)
    df = linker.inference.predict(threshold_match_probability=0.0).as_pandas_dataframe()
    out = {}
    for _, row in df.iterrows():
        a, b = sorted((row["unique_id_l"], row["unique_id_r"]))
        out[(a, b)] = round(float(row["match_probability"]), 4)
    return out
