"""Offline tests: verifier, locator, calculators and SEC identity parsing. No network, no model, no database."""

from services.issuer.extract import CapitalFact, check_fact, numbers_in, scaled
from services.issuer.locate import chunks, windows
from services.issuer.register import identity_from_sec
from services.issuer.risk import dilution, funding_gap, milestone_drift, parse_when, same_subject

SOURCE = ("On December 4, 2025 we issued $1.0 billion aggregate principal amount of 0.25% Convertible Senior Notes "
          "due 2032. The initial conversion rate is 24.1546 ordinary shares per $1,000 principal amount of notes. "
          "As of September 30, 2026 we had cash and cash equivalents of $1,234.5 million.")


def fact(**kw):
    base = {"calc_role": "convertible_principal", "subject": "2032 convertible notes",
            "quote": "issued $1.0 billion aggregate principal amount of 0.25% Convertible Senior Notes due 2032"}
    return CapitalFact(**{**base, **kw})


def test_numbers_in_ignores_identifiers_and_parses_commas():
    assert numbers_in("S-1 filed; $1,234.5 million and 24.1546 shares") == [1234.5, 24.1546]


def test_check_fact_accepts_verbatim_quote_with_its_numbers():
    assert check_fact(fact(amount=1.0, amount_scale="billions", rate=0.25), SOURCE) is None


def test_check_fact_rejects_paraphrase_invented_number_and_ellipsis():
    assert check_fact(fact(quote="issued one billion dollars of convertible notes due 2032"), SOURCE) == \
        "quote not verbatim in source"
    assert "amount" in check_fact(fact(amount=1.5, amount_scale="billions"), SOURCE)
    assert check_fact(fact(quote="issued $1.0 billion ... due 2032 and more text"), SOURCE) == \
        "quote contains an ellipsis"
    assert check_fact(fact(calc_role="vibes"), SOURCE).startswith("unknown calc_role")


def test_scaled_amount():
    assert scaled({"amount": 1.0, "amount_scale": "billions"}) == 1e9
    assert scaled({"amount": 1234.5, "amount_scale": "millions"}) == 1234.5e6


def test_locator_keeps_relevant_windows_within_budget():
    filler = "Lorem ipsum dolor sit amet. " * 4000
    text = filler + SOURCE + filler + "The Sweetwater phase 1 energization is expected to be completed in April 2026." + filler
    ws = windows(text, radius=300, budget_chars=3000)
    picked = "".join(text[w.start:w.end] for w in ws)
    assert "Convertible Senior Notes" in picked and "energization" in picked
    assert sum(w.end - w.start for w in ws) <= 3000
    parts = chunks(text, ws, max_chars=2000)
    assert all("[offset " in p for _, p in parts)


def test_locator_returns_short_document_whole():
    assert windows(SOURCE, budget_chars=10_000)[0].end == len(SOURCE)


def F(role, subject, amount=None, ev=None, **kw):
    return {"calc_role": role, "subject": subject, "scaled_amount": amount, "evidence_id": ev or f"ev-{role}-{subject}",
            **kw}


def test_same_subject_uses_years_then_words():
    assert same_subject("2032 convertible notes", "0.25% Convertible Senior Notes due 2032")
    assert not same_subject("2031 convertible notes", "2032 convertible notes")
    assert same_subject("ATM programme", "at-the-market ATM programme")


def test_parse_when_period_ends():
    assert str(parse_when("2026-H1")) == "2026-06-30"
    assert str(parse_when("2026-Q3")) == "2026-09-30"
    assert str(parse_when("2027-02")) == "2027-02-28"
    assert parse_when("soon") is None


def test_dilution_waterfall_if_converted_and_atm():
    facts = [F("basic_shares", "ordinary shares outstanding", 300e6, as_of="2026-10-31"),
             F("convertible_principal", "2032 notes", 1e9, filing_date="2025-12-04"),
             F("conversion_terms", "2032 notes", None, conversion_rate=24.1546, filing_date="2025-12-04"),
             F("convertible_principal", "2031 notes", 5e8),
             F("atm_capacity", "ATM programme", 1e9), F("atm_used", "ATM programme", 4e8),
             F("award_shares", "RSUs", 6e6)]
    d = dilution(facts, [20.0, 41.4, 80.0])
    conv = d["converts"][0]
    assert round(conv["shares"]) == 24_154_600 and conv["conversion_price"] == 41.4
    assert [c["subject"] for c in d["converts_missing_terms"]] == ["2031 notes"]
    at20, at41 = d["grid"][0], d["grid"][1]
    assert at20["convert_shares"] == 0  # out of the money
    assert at20["atm_shares"] == 6e8 / 20.0
    assert round(at41["dilution_pct"], 2) == round(100 * (24_154_600 + 6e8 / 41.4 + 6e6) / 300e6, 2)
    assert d["level"] == "medium"  # 14.9% at the middle price, under the 15% threshold


def test_funding_gap_uses_larger_of_committed_and_guided_and_reports_missing():
    facts = [F("cash", "cash and cash equivalents", 1.2e9, as_of="2026-09-30"),
             F("cash", "cash", 0.9e9, as_of="2026-06-30"),
             F("capex_committed", "GPU purchase obligations", 2.0e9),
             F("capex_guided", "Sweetwater build", 3.0e9)]
    g = funding_gap(facts)
    assert g["sources"]["total"] == 1.2e9
    assert g["uses"]["uses_used"] == 3.0e9 and g["gap"] == 3.0e9 - 1.2e9
    assert g["level"] == "high" and "undrawn_financing" in g["missing_inputs"]
    assert funding_gap([F("cash", "cash", 1e9)])["level"] == "unknown"


def test_milestone_drift_across_filings():
    facts = [F("milestone", "Sweetwater phase 1", None, ev="a", target_date="2026-04", filing_date="2025-11-06"),
             F("milestone", "Sweetwater phase 1 energization", None, ev="b", target_date="2026-Q4", filing_date="2026-08-27"),
             F("milestone", "Childress Horizon 10", None, ev="c", target_date="2026-H1", filing_date="2026-05-08")]
    d = milestone_drift(facts)
    top = d["projects"][0]
    assert top["drift_days"] == (parse_when("2026-Q4") - parse_when("2026-04")).days and top["observations"] == 2
    assert d["level"] == "high"


def test_identity_from_sec_records_former_names_and_collisions():
    tickers = {"0": {"cik_str": 1878848, "ticker": "IREN", "title": "IREN Ltd"},
               "1": {"cik_str": 999, "ticker": "IRNX", "title": "Iren Holdings Corp"},
               "2": {"cik_str": 5, "ticker": "MU", "title": "MICRON TECHNOLOGY INC"}}
    subs = {"name": "IREN Ltd", "fiscalYearEnd": "0630", "sic": "7374", "formerNames": [{"name": "Iris Energy Ltd"}]}
    ident = identity_from_sec("iren", tickers, subs)
    assert ident.cik == 1878848 and ident.fiscal_year_end == "0630"
    assert ident.former_names == ["Iris Energy Ltd"] and ident.collision_names == ["Iren Holdings Corp"]


def test_funding_totals_are_not_added_to_their_parts_and_old_balances_drop_out():
    facts = [F("cash", "cash", 3.5e9, as_of="2026-09-30"),
             F("capex_committed", "total commitments", 18.9e9, as_of="2026-09-30", is_total=True),
             F("capex_committed", "GPU purchase orders", 6.7e9, as_of="2026-09-28"),
             F("capex_committed", "old purchase agreement", 2.3e9, as_of="2026-03-04"),
             F("undrawn_financing", "USPP notes", 1.575e9, as_of="2026-06-30"),
             F("undrawn_financing", "USPP senior notes unfunded", 1.575e9, as_of="2026-06-30"),
             F("funding_total", "cash, GPU financing and prepayments", 9.0e9, as_of="2026-09-30"),
             F("capex_guided", "remaining FY27 capex", 15e9, as_of="2026-09-30")]
    g = funding_gap(facts)
    assert g["uses"]["capex_committed"] == 18.9e9 and g["uses"]["capex_committed_basis"] == "stated total"
    assert g["sources"]["total"] == 3.5e9  # June undrawn balances are stale against September cash
    assert len(g["sources"]["stale_undrawn_not_counted"]) == 1  # the restated duplicate counts once
    assert g["company_view"]["gap_vs_guided"] == 15e9 - 9.0e9


def test_dilution_ignores_repurchased_series_and_uses_newest_atm_usage():
    facts = [F("basic_shares", "shares", 424e6, as_of="2026-10-30"),
             F("convertible_principal", "2033 convertible notes", 3e9, as_of="2026-09-30"),
             F("convertible_principal", "2029 convertible notes repurchase", 3e8),
             F("convertible_principal", "total convertible notes", 6.7e9, is_total=True, as_of="2026-09-30"),
             F("conversion_terms", "2033 notes", None, conversion_rate=13.6849),
             F("atm_capacity", "ATM programme", 6e9, filing_date="2026-03-04"),
             F("atm_used", "ATM sales", 1.06e9, ev="u1", as_of="2026-03-31", filing_date="2026-05-08"),
             F("atm_used", "ATM sales", 3.7e9, ev="u2", as_of="2026-09-30", filing_date="2026-11-05")]
    d = dilution(facts, [50.0, 73.07, 100.0])
    assert [c["series"] for c in d["converts"]] == ["2033"]
    assert d["atm"][0]["remaining"] == 6e9 - 3.7e9 and "u2" in d["atm"][0]["evidence_ids"]
    assert d["convertible_total_stated"][0]["amount"] == 6.7e9


def test_brief_lint_flags_invented_and_misattributed_numbers():
    from services.issuer.deep_dive import lint_brief

    inputs = '{"gap": 5098500000.0, "cash": 3522000000, "ratio": 0.368}'
    ev = {"ev-aaaaaaaa": '{"amount": 3.522, "scaled_amount": 3522000000}', "ev-bbbbbbbb": '{"gap": 5098500000}'}
    brief = ("Cash was $3.522B [ev-aaaaaaaa]. The gap is $5.1B [ev-aaaaaaaa]. Ratio 36.8% [ev-bbbbbbbb].\n"
             "A made-up $7.7B figure [ev-bbbbbbbb] and a ghost [ev-cccccccc].")
    lint = lint_brief(brief, known_ids=set(ev), inputs_text=inputs, evidence_text=ev)
    assert lint["unsupported_numbers"] == ["$7.7"]
    assert lint["misattributed_numbers"] == ["$5.1", "36.8"]  # gap cited to the cash fact; ratio not in gap row
    assert lint["unknown_ids"] == ["ev-cccccccc"]


def test_repurchase_authorisation_is_never_an_atm():
    facts = [F("basic_shares", "shares", 1.1e9, as_of="2026-09-03"),
             F("atm_capacity", "common stock repurchase authorization", 10e9, filing_date="2026-06-25"),
             F("atm_used", "repurchases", 7.8e9, filing_date="2026-06-25")]
    assert dilution(facts, [50.0])["atm"] == []


def test_accounting_negative_matches_magnitude():
    src = "We recorded unrealized losses related to capped calls of $(23.7)m in the quarter."
    f = CapitalFact(calc_role="other", subject="capped call losses", amount=-23.7, amount_scale="millions",
                    quote="unrealized losses related to capped calls of $(23.7)m")
    assert check_fact(f, src) is None


def test_undrawn_older_than_cash_date_is_stale_not_a_source():
    facts = [F("cash", "cash", 3.5e9, as_of="2026-09-30"),
             F("undrawn_financing", "USPP unfunded", 1.575e9, as_of="2026-06-30"),
             F("capex_guided", "capex", 15e9, as_of="2026-09-30")]
    g = funding_gap(facts)
    assert g["sources"]["total"] == 3.5e9
    assert g["sources"]["stale_undrawn_not_counted"][0]["amount"] == 1.575e9
    assert any("only older" in m for m in g["missing_inputs"])


def test_repair_citations_adds_the_row_that_holds_the_number():
    from services.issuer.deep_dive import lint_brief, repair_citations

    ev = {"ev-aaaaaaaa": '{"amount": 3.7, "scaled_amount": 3700000000}',
          "ev-cccccccc": '{"rule": "x", "remaining": 2300000000}'}
    brief = "ATM used $3.7B, remaining $2.3B, and $9.9B elsewhere [ev-aaaaaaaa]."
    fixed, stats = repair_citations(brief, evidence_text=ev)
    assert "[ev-cccccccc]" in fixed and "$9.9 (unverified)" in fixed
    assert stats == {"citations_added": 1, "marked_unverified": 1}
    lint = lint_brief(fixed, known_ids=set(ev), inputs_text="3700000000 2300000000 9.9", evidence_text=ev)
    assert lint["misattributed_numbers"] == ["$9.9"]  # still flagged, but now visibly marked in the text
