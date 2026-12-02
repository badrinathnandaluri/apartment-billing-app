"""Tab: water cost + meter readings, in the order the books are worked.

1. Water cost (Manjeera + tankers) for the month.
2. Each flat's current reading. Previous readings are locked; bills update as you go.

Once a later month has been billed, this month's readings are locked (the next month's
previous readings came from them) and the tab shows what was billed.
"""

from __future__ import annotations

import streamlit as st

from billing.config import FLAT_NUMBERS
from billing.domain import BillResult, D, estimate_bills, fmt_money, fmt_units, water_total
from billing.pdf.render import month_label
from billing.services import Ledger, MonthContext
from billing.ui import state, theme

WIDTHS = [0.62, 1.05, 1.25, 0.72, 0.95, 0.95]


def _setter(field: str):
    def set_(d: dict, v: object) -> None:
        d[field] = v
    return set_


def _reading_setter(flat: str):
    def set_(d: dict, v: object) -> None:
        d["readings"][flat] = v
    return set_


def _cell(col, html: str) -> None:
    col.markdown(html, unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Water cost
# ---------------------------------------------------------------------------
def _water_card(ctx: MonthContext, d: dict) -> None:
    m = ctx.month
    with theme.card("water"):
        theme.section("Step 1 · Water cost this month", "Manjeera + tankers decides the cost per unit")
        k_mb, k_tc, k_tr = state.wkey(m, "manjeera"), state.wkey(m, "tanker_count"), state.wkey(m, "tanker_rate")
        state.seed(k_mb, d.get("manjeera"))
        state.seed(k_tc, int(d.get("tanker_count") or 0))
        state.seed(k_tr, d.get("tanker_rate"))
        c1, c2, c3, c4 = st.columns([1.2, 0.8, 1, 1.3], vertical_alignment="bottom")
        with c1:
            st.number_input("Manjeera (municipal) bill  ₹", key=k_mb, min_value=0.0, step=100.0, format="%g",
                            value=None, placeholder="e.g. 8,900",
                            on_change=state.bind, args=(m, d, k_mb, _setter("manjeera")))
        with c2:
            st.number_input("Tankers used", key=k_tc, min_value=0, step=1,
                            on_change=state.bind, args=(m, d, k_tc, _setter("tanker_count")))
        with c3:
            st.number_input("Cost per tanker  ₹", key=k_tr, min_value=0.0, step=50.0, format="%g",
                            value=None, placeholder="e.g. 550",
                            on_change=state.bind, args=(m, d, k_tr, _setter("tanker_rate")))
        mb, tc, tr = state.water_inputs(d)
        with c4:
            theme.kv_block(theme.kv("Total water cost", fmt_money(water_total(mb, tc, tr)),
                                    note=f"{fmt_money(mb)} + {tc} × {fmt_money(tr)}", cls="grand"))


def _water_card_locked(bills: BillResult) -> None:
    with theme.card("water"):
        theme.section("Water cost this month", "as billed")
        c1, c2, c3 = st.columns(3)
        with c1:
            theme.kv_block(theme.kv("Manjeera", fmt_money(bills.manjeera_bill)))
        with c2:
            theme.kv_block(theme.kv("Tankers", fmt_money(bills.tanker_total),
                                    note=f"{bills.tanker_count} × {fmt_money(bills.tanker_rate)}"))
        with c3:
            theme.kv_block(theme.kv("Total water cost", fmt_money(bills.total_water_bill), cls="grand"))


# ---------------------------------------------------------------------------
# Meter grid
# ---------------------------------------------------------------------------
def _header() -> None:
    cols = st.columns(WIDTHS, gap="small")
    for c, label in zip(cols, ["Flat", "Previous", "Current", "Units", "Water", "Total bill"]):
        _cell(c, f'<div class="mhead">{label}</div>')


def _flat_row(ctx: MonthContext, d: dict, flat: str, est) -> None:
    m = ctx.month
    prev = ctx.previous[flat]
    key = state.wkey(m, "reading", flat)
    state.seed(key, d["readings"].get(flat))
    c_flat, c_prev, c_cur, c_units, c_water, c_total = st.columns(WIDTHS, vertical_alignment="center", gap="small")
    _cell(c_flat, f'<span class="flat">{flat}</span>')
    _cell(c_prev, f'<div class="locked" title="Last month\'s reading (locked)">{theme.LOCK_SVG}{fmt_units(prev)}</div>')
    with c_cur:
        st.number_input(f"Current reading, flat {flat}", key=key, label_visibility="collapsed",
                        min_value=0.0, step=1.0, format="%g", value=None, placeholder=f"≥ {fmt_units(prev)}",
                        on_change=state.bind, args=(m, d, key, _reading_setter(flat)))

    cur = d["readings"].get(flat)
    if cur is None:
        last = ctx.previous_usage.get(flat)
        _cell(c_units, f'<div class="num dim">{f"<small>last {fmt_units(last)}</small>" if last is not None else "–"}</div>')
        _cell(c_water, '<div class="num dim">–</div>')
        _cell(c_total, '<div class="num dim">–</div>')
        return
    units = D(cur) - prev
    if units < 0:
        _cell(c_units, f'<div class="num bad">{fmt_units(units)}</div>')
        _cell(c_water, '<div class="num bad">below</div>')
        _cell(c_total, '<div class="num bad">previous</div>')
        return
    line = est.lines.get(flat)
    _cell(c_units, f'<div class="num">{fmt_units(units)}</div>')
    if line:
        _cell(c_water, f'<div class="num">{fmt_money(line.water_bill)}</div>')
        _cell(c_total, f'<div class="num">{fmt_money(line.total_bill)}</div>')
    else:
        _cell(c_water, '<div class="num dim"><small>needs water cost</small></div>')


def _flat_row_locked(line) -> None:
    c_flat, c_prev, c_cur, c_units, c_water, c_total = st.columns(WIDTHS, vertical_alignment="center", gap="small")
    _cell(c_flat, f'<span class="flat">{line.flat}</span>')
    _cell(c_prev, f'<div class="locked">{theme.LOCK_SVG}{fmt_units(line.previous)}</div>')
    _cell(c_cur, f'<div class="locked">{theme.LOCK_SVG}{fmt_units(line.current)}</div>')
    _cell(c_units, f'<div class="num">{fmt_units(line.units)}</div>')
    _cell(c_water, f'<div class="num">{fmt_money(line.water_bill)}</div>')
    _cell(c_total, f'<div class="num">{fmt_money(line.total_bill)}</div>')


def _grid(row_fn, flats_by_side) -> None:
    left, right = st.columns(2, gap="medium")
    for side, name, floors in ((left, "a", "12"), (right, "b", "34")):
        with side, theme.card(f"meters_{name}"):
            _header()
            for floor in floors:
                theme.md(f'<div class="floor">Floor {floor}</div>')
                for item in flats_by_side(floor):
                    row_fn(item)


# ---------------------------------------------------------------------------
def render(ledger: Ledger, ctx: MonthContext, d: dict) -> None:
    if not ctx.bills_editable:
        report = ledger.report(ctx.month)
        st.info(f"{month_label(ctx.month)}'s bills went out and **{month_label(ctx.latest)}** was billed from "
                f"these readings, so they're locked. Expenses for this month can still be added.",
                icon=":material/lock:")
        _water_card_locked(report.bills)
        b = report.bills
        theme.kpi_row(
            theme.kpi("Total units", fmt_units(b.total_units), "all 12 flats"),
            theme.kpi("Cost per unit", fmt_money(b.cost_per_unit), "as billed"),
            theme.kpi("Total collection", fmt_money(b.total_collection), "incl. maintenance", hero=True),
        )
        st.markdown("")
        lines = {ln.flat: ln for ln in b.lines}
        _grid(_flat_row_locked, lambda floor: [lines[f] for f in FLAT_NUMBERS if f.startswith(floor) and f in lines])
        return

    _water_card(ctx, d)
    mb, tc, tr = state.water_inputs(d)
    pairs = state.readings_pairs(d, ctx.previous)
    est = estimate_bills(mb, tc, tr, pairs, fallback_units=ctx.previous_usage)
    entered_units = sum((ln.units for ln in est.lines.values()), D(0))

    cpu_label = "Cost per unit" if est.exact else "Cost per unit (estimate)"
    cpu_sub = ("final, rounded up" if est.exact else
               "uses last month's usage for flats not entered yet" if est.cost_per_unit else "enter the water cost above")
    theme.kpi_row(
        theme.kpi("Readings entered", f"{est.entered} / {len(FLAT_NUMBERS)}",
                  "all in" if est.exact else f"{len(FLAT_NUMBERS) - est.entered} to go", "up" if est.exact else ""),
        theme.kpi(cpu_label, fmt_money(est.cost_per_unit) if est.cost_per_unit else "–", cpu_sub),
        theme.kpi("Total units" if est.exact else "Units so far", fmt_units(entered_units),
                  "all 12 flats" if est.exact else f"{len(est.lines)} flat(s) entered"),
        theme.kpi("Total collection" if est.exact else "Collection so far",
                  fmt_money(sum((ln.total_bill for ln in est.lines.values()), D(0))), "incl. maintenance", hero=True),
    )
    st.markdown("")
    theme.section("Step 2 · Meter readings", "copy this month's row from the meter book")
    _grid(lambda flat: _flat_row(ctx, d, flat, est),
          lambda floor: [f for f in FLAT_NUMBERS if f.startswith(floor)])
    st.caption("Press **Enter** or **Tab** after each reading; the bill updates instantly and the draft saves itself. "
               "Cost per unit rounds up to the next rupee; each total rounds up to the next ₹5. "
               "Then go to **Bills & slips**.")
