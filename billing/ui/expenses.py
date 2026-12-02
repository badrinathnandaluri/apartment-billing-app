"""Tab: the month's expenses and its balance. Can be done months after the bills went out.

Expenses save as you type. Months close oldest first, because each month's opening
balance is the previous month's closing balance.
"""

from __future__ import annotations

import streamlit as st

from billing.db.repo import LedgerError
from billing.domain import clean_expenses, compute_close, fmt_money
from billing.pdf.render import month_label
from billing.services import Ledger, MonthContext
from billing.ui import state, theme
from billing.ui.bills import draft_bills, same_as_saved


def _row_setter(row_id: str, field: str):
    def set_(d: dict, v: object) -> None:
        for r in d["expenses"]:
            if r["id"] == row_id:
                r[field] = v
    return set_


def _add_row(month: str, d: dict) -> None:
    d["expenses"].append(state.new_expense_row())
    state.mark_dirty(month)


def _remove_row(month: str, d: dict, row_id: str) -> None:
    d["expenses"] = [r for r in d["expenses"] if r["id"] != row_id]
    state.mark_dirty(month)


def _expenses_card(ctx: MonthContext, d: dict) -> None:
    m = ctx.month
    with theme.card("expenses"):
        theme.section(f"Expenses for {month_label(m)}", "saved as you type")
        h1, h2, _ = st.columns([2.2, 1.4, 0.45])
        h1.markdown('<div class="mhead">Expense</div>', unsafe_allow_html=True)
        h2.markdown('<div class="mhead">Amount ₹</div>', unsafe_allow_html=True)

        for row in list(d["expenses"]):
            rid = row["id"]
            kn, ka = state.wkey(m, "exp", rid, "name"), state.wkey(m, "exp", rid, "amount")
            state.seed(kn, row.get("name") or "")
            state.seed(ka, row.get("amount"))
            c1, c2, c3 = st.columns([2.2, 1.4, 0.45], vertical_alignment="center")
            with c1:
                st.text_input("Expense", key=kn, label_visibility="collapsed", placeholder="Expense name",
                              on_change=state.bind, args=(m, d, kn, _row_setter(rid, "name")))
            with c2:
                st.number_input("Amount", key=ka, label_visibility="collapsed", min_value=0.0, step=100.0,
                                format="%g", value=None, placeholder="amount",
                                on_change=state.bind, args=(m, d, ka, _row_setter(rid, "amount")))
            with c3:
                st.button("", key=state.wkey(m, "exp", rid, "del"), icon=":material/close:", type="tertiary",
                          help="Remove this expense", on_click=_remove_row, args=(m, d, rid))

        st.button("Add expense", icon=":material/add:", on_click=_add_row, args=(m, d), key=state.wkey(m, "exp_add"))
        exps = clean_expenses(state.expense_rows(d))
        theme.kv_block(theme.kv("Total expenses", fmt_money(sum((e.amount for e in exps), 0)),
                                note=f"{len(exps)} item(s)", cls="total"))
        st.caption("Names carry over from the last month that had expenses. Rows without a name or amount are ignored.")


@st.dialog("Close the month?")
def _confirm_close(ledger: Ledger, ctx: MonthContext, close) -> None:
    st.markdown(f"This locks **{month_label(ctx.month)}** and carries **{fmt_money(close.closing_balance)}** "
                f"forward as the next month's opening balance.")
    st.caption("The last closed month can be reopened later from the Dashboard, with your password.")
    c1, c2 = st.columns(2)
    if c1.button("Cancel", use_container_width=True):
        st.rerun()
    if c2.button("Close month", type="primary", use_container_width=True, icon=":material/lock:"):
        try:
            ledger.close_month(ctx.month, close)
        except LedgerError as e:
            st.error(str(e))
            return
        state.reset(ctx.month)
        st.session_state.pop("work_month", None)
        st.session_state["flash"] = f"{month_label(ctx.month)} closed. Closing balance {fmt_money(close.closing_balance)}."
        st.session_state["reload"] = True
        st.rerun()


def _balance_card(ledger: Ledger, ctx: MonthContext, d: dict) -> None:
    with theme.card("balance"):
        provisional = bool(ctx.earlier_open)
        theme.section("Balance", "provisional" if provisional else "")
        if ctx.status is None:
            theme.empty("Bills not saved yet",
                        "The balance appears once this month's bills are saved. Expenses can be noted already.")
            return

        bills = ledger.report(ctx.month).bills
        exps = clean_expenses(state.expense_rows(d))
        close = compute_close(ctx.opening_balance, exps, bills.total_water_bill, bills.total_collection)
        opening_note = (f"provisional until {month_label(ctx.earlier_open)} is closed" if provisional
                        else "from last month")
        theme.kv_block(
            theme.kv("Opening balance", fmt_money(close.opening_balance), note=opening_note),
            theme.kv("+ Collection", fmt_money(close.total_collection)),
            theme.kv("− Water cost", fmt_money(close.total_water_bill)),
            theme.kv("− Other expenses", fmt_money(close.total_variable_expenses), note=f"{len(exps)} item(s)"),
            theme.kv("Surplus this month" if close.net >= 0 else "Deficit this month", fmt_money(close.net), cls="total"),
            theme.kv("Closing balance", fmt_money(close.closing_balance), cls="grand"),
        )

        blocked = ""
        if provisional:
            blocked = f"Close {month_label(ctx.earlier_open)} first. Balances carry forward one month at a time."
        elif ctx.bills_editable:
            _, draft = draft_bills(ctx, d)
            if draft is not None and not same_as_saved(ctx, draft):
                blocked = "The bills were changed but not saved. Save them in **Bills & slips** first."
        if blocked:
            st.caption(blocked)
        elif not exps:
            st.info("No expenses entered yet. Close only when all of this month's expenses are in.",
                    icon=":material/info:")
        if st.button("Close month…", type="primary", use_container_width=True, disabled=bool(blocked),
                     icon=":material/lock:"):
            _confirm_close(ledger, ctx, close)
        st.caption("Once closed, the 2-page monthly report is on the Dashboard.")


def render(ledger: Ledger, ctx: MonthContext, d: dict) -> None:
    left, right = st.columns([1.25, 1], gap="medium")
    with left:
        _expenses_card(ctx, d)
    with right:
        _balance_card(ledger, ctx, d)
