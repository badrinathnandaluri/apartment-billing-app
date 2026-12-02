"""Gnapika Residency: water & maintenance ledger.

    streamlit run app.py

Layout:  billing/domain.py (math)  ·  billing/db/ (pool, retries, schema, SQL)
         billing/services.py (use-cases)  ·  billing/pdf/ (documents)  ·  billing/ui/ (screens)
"""

from __future__ import annotations

from datetime import date

import streamlit as st

st.set_page_config(page_title="Gnapika Ledger", page_icon="💧", layout="wide", initial_sidebar_state="collapsed")

from billing.config import BUILDING_NAME  # noqa: E402
from billing.db.engine import DatabaseUnavailable  # noqa: E402
from billing.pdf.render import month_label  # noqa: E402
from billing.services import Ledger  # noqa: E402
from billing.ui import auth, bills, dashboard, expenses, gate, readings, setup, state, theme  # noqa: E402

# In the order the month is worked: readings -> bills & slips go out -> expenses (often months later).
TABS = ["Dashboard", "Meter readings", "Bills & slips", "Expenses & balance"]


class SessionLedger(Ledger):
    """Caches reads for this browser session; any write (or Refresh) clears the cache.

    Keeps typing snappy: entering a reading re-renders from memory instead of
    re-querying a database that may be a continent away.
    """

    def _cache(self) -> dict:
        if st.session_state.pop("reload", False):
            st.session_state["db_cache"] = {}
        return st.session_state.setdefault("db_cache", {})

    def _memo(self, key: str, fn):
        c = self._cache()
        if key not in c:
            c[key] = fn()
        return c[key]

    def months(self):
        return self._memo("months", super().months)

    def has_initial(self):
        return self._memo("has_initial", super().has_initial)

    def context(self, month):
        return self._memo(f"ctx:{month}", lambda: super(SessionLedger, self).context(month))

    def report(self, month):
        return self._memo(f"report:{month}", lambda: super(SessionLedger, self).report(month))

    def balances(self):
        return self._memo("balances", super().balances)


def next_month(ym: str) -> str:
    y, m = map(int, ym.split("-"))
    return f"{y + (m == 12):04d}-{m % 12 + 1:02d}"


def month_choices(months: list[dict]) -> tuple[list[str], str, dict[str, str]]:
    """Months the user can work on, the default one, and each one's status.

    * every month whose bills are out but whose expenses are still pending (oldest first)
    * the next month to bill; with no history yet, a few months to pick the first one from
    The default is the next month to bill: getting the slips out on time comes first.
    """
    status = {r["month_year"]: r["status"] for r in months}
    open_ = sorted(m for m, s in status.items() if s == "open")
    if months:
        new = [next_month(months[0]["month_year"])]
    else:
        t = date.today()
        start = f"{t.year - (t.month == 1):04d}-{(t.month - 2) % 12 + 1:02d}"   # last month
        new = [start]
        for _ in range(3):
            new.append(next_month(new[-1]))
    return open_ + new, new[0], status


def header(month: str | None, ctx_status: str | None, choices: list[str], status: dict[str, str] | None = None):
    """Draws the top bar. Returns (chosen month, slot for the draft-sync chip)."""
    sync_slot = None
    c_brand, c_month, c_actions = st.columns([1.3, 2, 0.9], vertical_alignment="center")
    c_brand.markdown(
        f'<div class="ab-brand"><div class="ab-logo">G</div><div><div class="ab-title">{theme.esc(BUILDING_NAME)}</div>'
        f'<div class="ab-sub">Water &amp; maintenance ledger</div></div></div>', unsafe_allow_html=True)

    with c_month:
        if month:
            row = st.container(horizontal=True, vertical_alignment="center", gap="small")
            # Labels must not depend on status: a label that changes under a selected option goes stale.
            month = row.selectbox("Month", choices, key="work_month", label_visibility="collapsed", width=190,
                                  format_func=month_label,
                                  help="The next month to bill, plus every month still waiting for its expenses.")
            if ctx_status == "open":
                badge = theme.pill("Bills out · expenses pending", "warn")
            else:
                badge = theme.pill("New month · not billed yet", "info")
            row.markdown(badge, unsafe_allow_html=True)
            sync_slot = row.empty()

    with c_actions:
        bar = st.container(horizontal=True, horizontal_alignment="right", gap="small")
        if bar.button("Refresh", icon=":material/refresh:", type="tertiary", help="Reload data from the database"):
            st.session_state["reload"] = True
            st.rerun()
        if bar.button("Sign out", icon=":material/logout:", type="tertiary"):
            auth.logout()
            st.rerun()
    return month, sync_slot


def main(notice: gate.RetryNotice) -> None:
    ledger = gate.ledger(notice, cls=SessionLedger)

    if not ledger.has_initial():
        header(None, None, [])
        setup.render(ledger)
        return

    months = ledger.months()
    choices, default, status = month_choices(months)
    if st.session_state.get("work_month") not in choices:
        st.session_state["work_month"] = default
    month = st.session_state["work_month"]
    month, sync_slot = header(month, status.get(month), choices, status)
    ctx = ledger.context(month)
    d = state.draft(ctx)
    notice.clear()

    if flash := st.session_state.pop("flash", None):
        st.toast(flash, icon=":material/check_circle:")

    tabs = st.tabs(TABS, key="nav", on_change="rerun", default=TABS[0] if any(
        r["status"] == "closed" for r in months) else TABS[1])
    t_dash, t_read, t_bills, t_exp = tabs
    if t_dash.open:
        with t_dash:
            dashboard.render(ledger, months)
    if t_read.open:
        with t_read:
            readings.render(ledger, ctx, d)
    if t_bills.open:
        with t_bills:
            bills.render(ledger, ctx, d)
    if t_exp.open:
        with t_exp:
            expenses.render(ledger, ctx, d)

    if auth.using_plain_password():
        st.caption("🔐 Tip: replace `app_password` with `app_password_hash` in your secrets "
                   "(run `python scripts/hash_password.py`).")

    # Last, so the screen is already drawn while the draft is written.
    state.autosave(ledger, month)
    text, tone = state.sync_status(month)
    sync_slot.markdown(theme.pill(text, tone), unsafe_allow_html=True)


theme.apply()
if auth.require_login():
    _notice = gate.RetryNotice()
    try:
        main(_notice)
    except DatabaseUnavailable as err:
        _notice.clear()
        gate.outage_screen(err)
