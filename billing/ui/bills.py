"""Tab: save the month's bills and print the bills sheet / slips. Doesn't need expenses."""

from __future__ import annotations

import streamlit as st

from billing.db.repo import LedgerError
from billing.domain import D, bill_issues, clean_expenses, compute_bills, fmt_money, fmt_units
from billing.pdf.render import bills_pdf, month_label, slips_pdf
from billing.services import Ledger, MonthContext
from billing.ui import state, theme


def draft_bills(ctx: MonthContext, d: dict):
    """(issues, BillResult | None) for what's typed in the draft."""
    mb, tc, tr = state.water_inputs(d)
    pairs = state.readings_pairs(d, ctx.previous)
    issues = bill_issues(mb, tc, tr, pairs)
    return issues, (compute_bills(mb, tc, tr, pairs) if not issues else None)


def same_as_saved(ctx: MonthContext, bills) -> bool:
    rec = ctx.record
    if not rec or bills is None:
        return False
    if D(rec["total_collection"]) != bills.total_collection or D(rec["cost_per_unit"]) != bills.cost_per_unit \
            or D(rec["manjeera_bill"]) != bills.manjeera_bill or int(rec["tanker_count"]) != bills.tanker_count \
            or D(rec["tanker_rate"]) != bills.tanker_rate:
        return False
    return all(ctx.saved_readings.get(ln.flat) == ln.current for ln in bills.lines)


def _downloads(m: str, bills) -> None:
    c1, c2 = st.columns(2)
    c1.download_button("Bills sheet", bills_pdf(m, bills), f"bills_{m}.pdf", "application/pdf",
                       use_container_width=True, icon=":material/description:", on_click="ignore", type="primary")
    c2.download_button("Cut-out slips", slips_pdf(m, bills), f"slips_{m}.pdf", "application/pdf",
                       use_container_width=True, icon=":material/content_cut:", on_click="ignore")


def _summary(bills) -> None:
    theme.kv_block(
        theme.kv("Total water cost", fmt_money(bills.total_water_bill),
                 note=f"{fmt_money(bills.manjeera_bill)} + tankers {fmt_money(bills.tanker_total)}"),
        theme.kv("Total units", fmt_units(bills.total_units)),
        theme.kv("Cost per unit", fmt_money(bills.cost_per_unit),
                 note=f"{fmt_money(bills.total_water_bill)} ÷ {fmt_units(bills.total_units)}, rounded up"),
        theme.kv("Total collection", fmt_money(bills.total_collection), cls="grand"),
    )


def _flat_table(bills) -> None:
    rows = "".join(
        theme.kv(f"Flat {ln.flat}", fmt_money(ln.total_bill),
                 note=f"{fmt_units(ln.units)} × {fmt_money(bills.cost_per_unit)} + {fmt_money(bills.maintenance)}")
        for ln in bills.lines)
    theme.md(rows)


def render(ledger: Ledger, ctx: MonthContext, d: dict) -> None:
    m = ctx.month

    # Bills already out and locked (a later month was billed from these readings)
    if not ctx.bills_editable:
        report = ledger.report(m)
        left, right = st.columns([1, 1.15], gap="medium")
        with left, theme.card("bills_done"):
            theme.step(1, f"Bills for {month_label(m)}", "Saved and locked", "done")
            _summary(report.bills)
            _downloads(m, report.bills)
        with right, theme.card("bills_flats"):
            theme.section("Each flat", "as billed")
            _flat_table(report.bills)
        return

    issues, bills = draft_bills(ctx, d)
    saved_current = same_as_saved(ctx, bills)
    bills_saved = ctx.status == "open"

    left, right = st.columns([1, 1.15], gap="medium")
    with left, theme.card("bills_save"):
        theme.step(3, "Save bills & print slips", "Expenses are not needed for this step",
                   "done" if saved_current else "on")
        mb, tc, tr = state.water_inputs(d)
        pairs = state.readings_pairs(d, ctx.previous)
        entered = sum(1 for _, c in pairs.values() if c is not None)
        theme.md(
            theme.check(D(mb) + tc * D(tr) > 0, "Water cost entered (Manjeera / tankers)")
            + theme.check(entered == len(pairs), f"All meter readings entered ({entered}/{len(pairs)})")
            + theme.check(not any("below previous" in i for i in issues), "No reading below last month's")
        )
        for i in issues:
            st.caption(f"• {i}")
        if bills:
            _summary(bills)
            if bills_saved and not saved_current:
                st.warning("Readings or water cost changed since the bills were saved. Save again so the slips match.",
                           icon=":material/sync_problem:")
            if saved_current:
                theme.md('<div class="saved-note">✓ Bills saved. Print the sheet or slips and circulate them.</div>')
                _downloads(m, bills)
            elif st.button("Save changes to bills" if bills_saved else "Save bills", type="primary",
                           use_container_width=True, icon=":material/save:"):
                try:
                    ledger.save_bills(m, bills, clean_expenses(state.expense_rows(d)))
                    st.session_state["flash"] = f"Bills for {month_label(m)} saved. Print the slips."
                    st.session_state["reload"] = True
                    st.rerun()
                except LedgerError as e:
                    st.error(str(e))
        else:
            st.caption("Finish the water cost and all 12 readings in **Meter readings** first.")

    with right, theme.card("bills_flats"):
        theme.section("Each flat", "what goes on the slips")
        if bills:
            _flat_table(bills)
        else:
            theme.empty("Nothing to show yet", "The per-flat bills appear here once all readings are in.")
