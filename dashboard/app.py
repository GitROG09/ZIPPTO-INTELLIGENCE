"""Zippto Intelligence: interactive presentation of the Phase 3 results."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from fastapi.responses import JSONResponse
from nicegui import app, run, ui

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.public_dashboard_data import (
    Filters, export_csv, load_data, select_hourly, select_orders, snapshot, summary,
)

LOGGER = logging.getLogger(__name__)
PAGES = {
    "Executive Overview": ("space_dashboard", "The business at a glance"),
    "Night vs Day": ("contrast", "Compare demand and experience"),
    "Unit Economics": ("account_balance_wallet", "Understand every rupee"),
    "City Performance": ("location_city", "Compare market performance"),
    "Customer Behaviour": ("groups", "Explore purchasing patterns"),
    "Night Demand Forecast": ("insights", "Review the as-of-cutoff outlook"),
    "Experiment Analysis": ("science", "Measure the delivery-fee test"),
    "Data Quality Centre": ("verified", "Trust the numbers"),
}
COLORS = ["#7692ff", "#9d75ff", "#45d4c3", "#f7ba72"]
PLOT_LAYOUT = dict(
    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    font=dict(family="Inter, sans-serif", color="#a8b5d3", size=11),
    margin=dict(l=12, r=12, t=16, b=12), height=250,
    legend=dict(orientation="h", y=1.16, x=0, title_text=""),
    hoverlabel=dict(bgcolor="#1d2845", font_color="#fff"),
)


def money(value: float | None) -> str:
    if value is None or pd.isna(value):
        return "—"
    sign = "−" if value < 0 else ""
    n = abs(value)
    if n >= 1_000_000:
        return f"{sign}₹{n / 1_000_000:,.2f}M"
    if n >= 10_000:
        return f"{sign}₹{n / 1_000:,.1f}K"
    return f"{sign}₹{n:,.2f}"


def number(value: float | None, suffix: str = "", decimals: int = 0) -> str:
    return "—" if value is None or pd.isna(value) else f"{value:,.{decimals}f}{suffix}"


def title(text: str, subtitle: str = "") -> None:
    with ui.row().classes("section-heading w-full items-center justify-between"):
        with ui.column().classes("gap-0"):
            ui.label(text).classes("section-title")
            if subtitle:
                ui.label(subtitle).classes("section-subtitle")


def kpi(label: str, value: str, detail: str, icon: str) -> None:
    with ui.card().classes("kpi-card"):
        with ui.row().classes("w-full justify-between items-center no-wrap"):
            ui.label(label).classes("kpi-label")
            ui.icon(icon).classes("kpi-icon")
        ui.label(value).classes("kpi-value")
        ui.label(detail).classes("kpi-detail")
        ui.tooltip(detail)


def plot(figure: go.Figure, click=None) -> None:
    figure.update_layout(**PLOT_LAYOUT)
    figure.update_xaxes(showgrid=False, zeroline=False, title_text=None)
    figure.update_yaxes(gridcolor="rgba(130,150,190,0.10)", zerolinecolor="#405072", title_text=None)
    chart = ui.plotly(figure).classes("w-full")
    if click:
        chart.on("plotly_click", click)


def chart_card(name: str, subtitle: str, figure: go.Figure, click=None) -> None:
    with ui.card().classes("chart-card"):
        title(name, subtitle)
        plot(figure, click)


def frame_table(frame: pd.DataFrame) -> None:
    if frame.empty:
        ui.label("No records match the current filters.").classes("empty-state")
        return
    clean = frame.copy().round(2).astype(object).where(pd.notna(frame), None)
    ui.table(
        columns=[{"name": col, "label": col, "field": col,
                  "align": "left" if clean[col].dtype == object else "right",
                  "sortable": True} for col in clean.columns],
        rows=clean.to_dict(orient="records"),
        pagination=10,
    ).classes("w-full data-table").props("flat dense")


def figure_line(frame: pd.DataFrame, x: str, y: str, color: str | None = None) -> go.Figure:
    return px.line(frame, x=x, y=y, color=color, markers=True,
                   color_discrete_sequence=COLORS)


def figure_bar(frame: pd.DataFrame, x: str, y: str, color: str | None = None,
               barmode: str = "group") -> go.Figure:
    return px.bar(frame, x=x, y=y, color=color, barmode=barmode,
                  color_discrete_sequence=COLORS)


@app.get("/health")
def health() -> JSONResponse:
    try:
        if not (ROOT / "dashboard" / "style.css").is_file():
            raise FileNotFoundError("Missing dashboard/style.css in the deployment package.")
        load_data()
    except (OSError, ValueError, KeyError) as exc:
        LOGGER.exception("Public dashboard data is unavailable: %s", exc)
        return JSONResponse(
            {"status": "unavailable", "detail": "Check the public dashboard assets and service logs."},
            status_code=503,
        )
    return JSONResponse({"status": "ok"})


@ui.page("/")
def dashboard() -> None:
    ui.add_head_html('<meta name="viewport" content="width=device-width, initial-scale=1">')
    try:
        css = (ROOT / "dashboard" / "style.css").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        LOGGER.exception("Dashboard styling could not be loaded")
        ui.label("Dashboard styling is unavailable. Check the deployment package and service logs.")
        return
    ui.add_css(css)
    ui.query("body").classes("app-body")
    state = {"page": "Executive Overview", "data": None}

    with ui.left_drawer(value=None, fixed=True).props("width=250").classes("side-drawer") as drawer:
        with ui.column().classes("sidebar-content"):
            with ui.row().classes("brand items-center no-wrap"):
                ui.icon("dark_mode").classes("brand-mark")
                with ui.column().classes("gap-0"):
                    ui.label("ZIPPTO").classes("brand-name")
                    ui.label("INTELLIGENCE").classes("brand-sub")
            ui.label("WORKSPACE").classes("nav-caption")
            nav = {}
            for name, (icon, _) in PAGES.items():
                nav[name] = ui.button(
                    name, icon=icon, on_click=lambda _, value=name: navigate(value)
                ).props("flat no-caps align=left").classes("nav-button")
            ui.space()
            with ui.card().classes("sidebar-note"):
                ui.label("NIGHT OWL  /  2026").classes("sidebar-note-label")
                ui.label("A clearer view of\nnight-time economics.").classes("sidebar-note-text")

    with ui.header().classes("topbar items-center"):
        ui.button(icon="menu", on_click=drawer.toggle).props("flat round dense").classes("menu-button")
        with ui.column().classes("gap-0"):
            ui.label("ANALYTICS  /  NIGHT OWL").classes("eyebrow")
            ui.label("Decision intelligence, after dark").classes("topbar-subtitle")
        ui.space()
        ui.label("IST  •  POST-LAUNCH").classes("top-tag")
        ui.icon("account_circle").classes("avatar")

    with ui.column().classes("main-shell"):
        with ui.row().classes("page-heading w-full justify-between items-end"):
            with ui.column().classes("gap-0"):
                ui.label("NIGHT OWL ANALYTICS").classes("eyebrow")
                page_title = ui.label("Executive Overview").classes("page-title")
                page_subtitle = ui.label(PAGES["Executive Overview"][1]).classes("page-subtitle")
            with ui.row().classes("items-center header-actions"):
                period_label = ui.label("Loading period · IST").classes("period-tag")
                ui.button("Export CSV", icon="download", on_click=lambda: download()).props("outline no-caps").classes("export-btn")

        with ui.card().classes("filter-card"):
            with ui.row().classes("filter-header w-full items-center justify-between"):
                with ui.row().classes("items-center gap-2"):
                    ui.icon("tune").classes("filter-icon")
                    ui.label("GLOBAL FILTERS").classes("filter-title")
                ui.button("Reset", icon="restart_alt", on_click=lambda: reset()).props("flat no-caps dense").classes("reset-btn")
            with ui.row().classes("filter-grid w-full"):
                city_select = ui.select(
                    ["All cities", "Bengaluru", "Mumbai", "Gurugram", "Hyderabad"],
                    value="All cities", label="City", on_change=lambda: render()
                ).props("outlined dense options-dense").classes("filter-input")
                week_select = ui.select(
                    {}, value=[], multiple=True,
                    label="Weeks · all", on_change=lambda: render()
                ).props("outlined dense options-dense use-chips").classes("filter-input week-input")
                day_select = ui.select(
                    ["Both", "Night", "Day"], value="Both", label="Daypart",
                    on_change=lambda: render()
                ).props("outlined dense options-dense").classes("filter-input")
            active_filters = ui.label().classes("active-filters")
            ui.label(
                "Order metrics use coarsened city/week/daypart aggregates. Hourly profiles use the selected city "
                "for the full period. Customer snapshots use the full period; experiment metrics use the "
                "full-cohort groups and are not filtered."
            ).classes("section-subtitle")
        content = ui.column().classes("content-area w-full")
        with content:
            with ui.row().classes("loading-state items-center"):
                ui.spinner(size="lg", color="primary")
                ui.label("Loading verified analytical views…")

    def filters() -> Filters:
        return Filters(
            city=city_select.value, weeks=tuple(week_select.value or ()),
            daypart=day_select.value,
        )

    async def navigate(name: str) -> None:
        state["page"] = name
        page_title.text = name
        page_subtitle.text = PAGES[name][1]
        for label, button in nav.items():
            button.classes(add="nav-active" if label == name else None,
                           remove="nav-active" if label != name else None)
        render()
        if await ui.run_javascript("window.innerWidth < 1024"):
            drawer.hide()

    def reset() -> None:
        city_select.value, week_select.value = "All cities", []
        day_select.value = "Both"
        render()

    def download() -> None:
        if state["data"] is None:
            ui.notify("Data is still loading.", type="warning")
            return
        ui.download(export_csv(state["data"], filters()),
                    filename="zippto_aggregate_summary.csv", media_type="text/csv")

    async def city_click(event) -> None:
        points = event.args.get("points", [])
        if points:
            city = points[0].get("x")
            if city in ("Bengaluru", "Mumbai", "Gurugram", "Hyderabad"):
                city_select.value = city
                await navigate("City Performance")

    def render() -> None:
        data = state["data"]
        if data is None:
            return
        f = filters()
        active_filters.text = (
            f"{f.city}  /  "
            f"{', '.join('Week ' + str(w + 1) for w in f.weeks) if f.weeks else 'All weeks'}"
            f"  /  {f.daypart}"
        )
        orders = select_orders(data, f)
        content.clear()
        with content:
            if state["page"] == "Data Quality Centre":
                quality(data)
                return
            if state["page"] == "Night Demand Forecast":
                night_forecast(data, f)
                return
            if orders.empty and state["page"] not in ("Experiment Analysis", "Customer Behaviour"):
                with ui.card().classes("empty-card"):
                    ui.icon("filter_alt_off").classes("empty-icon")
                    ui.label("No orders match these filters").classes("section-title")
                    ui.label("Try another city, week, or daypart.").classes("section-subtitle")
                return
            if state["page"] == "Executive Overview":
                overview(orders, data, f, city_click)
            elif state["page"] == "Night vs Day":
                night_day(orders, data, f)
            elif state["page"] == "Unit Economics":
                unit_economics(orders, data)
            elif state["page"] == "City Performance":
                cities(orders, data, f, city_click)
            elif state["page"] == "Customer Behaviour":
                customers(data, f)
            elif state["page"] == "Experiment Analysis":
                experiment(data, f)

    async def start() -> None:
        try:
            state["data"] = await run.io_bound(load_data)
            metadata = state["data"].metadata
            start_date = pd.Timestamp(metadata["period_start"])
            end_date = pd.Timestamp(metadata["period_end"])
            period_label.text = f"{start_date:%d %b %Y} — {end_date:%d %b %Y}  ·  IST".upper()
            week_select.options = {
                int(i): f"Week {int(i) + 1}"
                for i in sorted(state["data"].cube["week_index"].unique())
            }
            week_select.update()
            await navigate(state["page"])
        except (OSError, ValueError, KeyError):
            LOGGER.exception("Dashboard data could not be loaded")
            content.clear()
            with content:
                ui.label("Unable to load public dashboard data").classes("error-title")
                ui.label("Check the public runtime assets and service logs, then restart.")

    ui.timer(0.1, start, once=True)


def grouped(orders: pd.DataFrame, dimensions: list[str]) -> pd.DataFrame:
    return orders.groupby(dimensions, as_index=False, observed=True)[
        ["order_count", "on_time", "gmv", "refunded_gmv", "contribution_margin"]
    ].sum()


def overview(orders: pd.DataFrame, data, filters: Filters, city_click) -> None:
    metrics = summary(orders)
    repeat_rate = snapshot(data, filters)["repeat_rate"]
    with ui.element("div").classes("kpi-grid"):
        kpi("DELIVERED ORDERS", number(metrics["orders"]), "Delivered, non-test, deduplicated orders", "shopping_bag")
        kpi("NET GMV", money(metrics["net_gmv"]), "Gross GMV minus reconciled refunded GMV", "payments")
        kpi("AVERAGE ORDER VALUE", money(metrics["aov"]), "Gross GMV divided by delivered orders", "receipt_long")
        kpi("MARGIN / ORDER", money(metrics["margin_per_order"]), "Contribution margin under the supplied formula", "show_chart")
        kpi("NIGHT ORDER SHARE", number(metrics["night_share"], "%", 1), "Orders placed 00:00–03:59 IST", "dark_mode")
        kpi("NIGHT REPEAT RATE", number(repeat_rate, "%", 1), "Full period; selected city only", "repeat")
        kpi("ON-TIME DELIVERY", number(metrics["on_time"], "%", 1), "Delivered within promised minutes / delivered orders", "schedule")
    weekly = orders.groupby(["week_index", "daypart"], as_index=False)["gmv"].sum()
    weekly["week"] = weekly["week_index"].map(lambda x: f"W{x + 1}")
    daypart = grouped(orders, ["daypart"])
    daypart["margin"] = daypart["contribution_margin"] / daypart["order_count"]
    city = grouped(orders, ["city_standardized"])
    city["margin"] = city["contribution_margin"] / city["order_count"]
    hourly = select_hourly(data, filters.city)
    with ui.element("div").classes("chart-grid"):
        chart_card("Weekly gross GMV", "Delivered orders · click the legend to isolate a daypart", figure_line(weekly, "week", "gmv", "daypart"))
        chart_card("Night vs day", "Delivered order volume", figure_bar(daypart, "daypart", "order_count", "daypart"))
        chart_card("Contribution margin", "Average contribution margin per order · ₹", figure_bar(daypart, "daypart", "margin", "daypart"))
        chart_card("City profitability", "Margin per order · click a city bar to drill down", figure_bar(city, "city_standardized", "margin", "city_standardized"), city_click)
        chart_card("Orders by hour", "Selected city · full period · IST; week and daypart filters do not apply",
                   figure_bar(hourly, "order_hour_ist", "order_count"))
        with ui.card().classes("insight-card"):
            ui.label("THE TAKEAWAY").classes("eyebrow")
            ui.label("A view grounded in the selected orders").classes("insight-title")
            ui.label(
                f"Night accounts for {number(metrics['night_share'], '%', 1)} of delivered orders. "
                f"The selected portfolio averages {money(metrics['margin_per_order'])} contribution margin per order. "
                "Use the city chart to inspect individual markets."
            ).classes("insight-copy")
            ui.label("Margin is not a measure of total company profit.").classes("insight-footnote")


def night_day(orders: pd.DataFrame, data, filters: Filters) -> None:
    stats = grouped(orders, ["daypart"]).rename(columns={
        "order_count": "Orders", "gmv": "GMV", "refunded_gmv": "Refunds",
    })
    stats["AOV"] = stats["GMV"] / stats["Orders"]
    stats["Margin"] = stats["contribution_margin"] / stats["Orders"]
    stats["Refund rate %"] = stats["Refunds"] / stats["GMV"] * 100
    stats["On-time %"] = stats["on_time"] / stats["Orders"] * 100
    stats = stats.drop(columns=["on_time", "contribution_margin"])
    hourly = select_hourly(data, filters.city)
    weekly = grouped(orders, ["week_index", "daypart"])
    weekly["week"] = weekly["week_index"].map(lambda x: f"W{x + 1}")
    with ui.element("div").classes("chart-grid"):
        chart_card("Hourly demand", "Selected city · full period · IST; week and daypart filters do not apply",
                   figure_bar(hourly, "order_hour_ist", "order_count"))
        chart_card("Weekly demand", "Delivered orders per week", figure_line(weekly, "week", "order_count", "daypart"))
        chart_card("Delivery performance", "On-time deliveries · % of delivered orders", figure_bar(stats, "daypart", "On-time %", "daypart"))
        chart_card("Average order value", "Gross GMV per order · ₹", figure_bar(stats, "daypart", "AOV", "daypart"))
    title("Comparison detail", "Refund rate uses the original order's local daypart.")
    frame_table(stats.rename(columns={"daypart": "Daypart", "GMV": "Gross GMV", "Margin": "Margin / order", "Refunds": "Refunded GMV"}))


def unit_economics(orders: pd.DataFrame, data) -> None:
    count = int(orders["order_count"].sum())
    gross = float(orders["gmv"].sum())
    discounts = float(orders["discount"].sum())
    fee = float(orders["delivery_fee"].sum())
    revenue = float(orders["net_revenue"].sum())
    rider = float(orders["rider_cost"].sum())
    packaging = float(orders["packaging_cost"].sum())
    store = float(orders["allocated_night_store_cost"].sum())
    margin = float(orders["contribution_margin"].sum())
    sensitive = float(orders["contribution_margin_after_refund_sensitivity"].sum())
    with ui.element("div").classes("kpi-grid"):
        kpi("GROSS GMV", money(gross), "Merchandise value before refunds", "shopping_basket")
        kpi("NET REVENUE", money(revenue), "Configured gross margin × (GMV − discount) + delivery fees", "account_balance")
        kpi("CONTRIBUTION MARGIN", money(margin), "Revenue less rider, packaging and allocated night-store costs", "query_stats")
        kpi("MARGIN / ORDER", money(margin / count), "Base contribution margin divided by selected orders", "functions")
        kpi("REFUND SENSITIVITY / ORDER", money(sensitive / count), "Base margin less configured gross margin × refunded GMV", "compare_arrows")
    breakdown = pd.DataFrame({"Component": ["Goods revenue", "Delivery fee", "Rider", "Packaging", "Night store", "Contribution"],
                              "INR": [revenue - fee, fee, -rider, -packaging, -store, margin]})
    city = grouped(orders, ["city_standardized", "daypart"])
    city["margin"] = city["contribution_margin"] / city["order_count"]
    with ui.element("div").classes("chart-grid"):
        chart_card("Revenue & cost bridge", "Goods revenue = configured gross margin × (gross GMV − discounts)", figure_bar(breakdown, "Component", "INR"))
        chart_card("City margin / order", "Base contribution · ₹", figure_bar(city, "city_standardized", "margin", "daypart"))
        with ui.card().classes("insight-card"):
            ui.label("STORE-NIGHT ALLOCATION").classes("eyebrow")
            ui.label(money(store)).classes("insight-value")
            ui.label("allocated to the selected orders").classes("insight-copy")
            ui.label(f"Full period: {int(data.metadata['allocation']['eligible_store_night_count']):,} eligible store-nights, "
                     f"{int(data.metadata['allocation']['zero_order_store_night_count']):,} with zero orders. "
                     "Active nights are allocated across their orders; zero-order costs are pooled across night orders. "
                     "Filters do not reallocate fixed costs.").classes("insight-footnote")
    title("Financial definitions", "Primary and sensitivity cases are intentionally distinct.")
    frame_table(pd.DataFrame([
        {"Measure": "Gross GMV", "Value": gross}, {"Measure": "Discounts", "Value": -discounts},
        {"Measure": "Net goods revenue", "Value": revenue - fee}, {"Measure": "Delivery fees", "Value": fee},
        {"Measure": "Rider costs", "Value": -rider}, {"Measure": "Packaging", "Value": -packaging},
        {"Measure": "Allocated store-night costs", "Value": -store}, {"Measure": "Base contribution margin", "Value": margin},
        {"Measure": "Refund sensitivity contribution margin", "Value": sensitive},
    ]))


def cities(orders: pd.DataFrame, data, filters: Filters, city_click) -> None:
    rows = []
    repeats = {r["City"]: r["Night repeat %"] for r in snapshot(data, filters)["city_repeat"]}
    for city, city_orders in orders.groupby("city_standardized", sort=True):
        night = city_orders[city_orders["daypart"].eq("Night")]
        day = city_orders[city_orders["daypart"].eq("Day")]
        count = int(city_orders["order_count"].sum())
        gross = city_orders["gmv"].sum()
        night_count, day_count = night["order_count"].sum(), day["order_count"].sum()
        rows.append({
            "City": city, "Orders": count,
            "Net GMV": gross - city_orders["refunded_gmv"].sum(),
            "AOV": gross / count,
            "Night margin/order": night["contribution_margin"].sum() / night_count if night_count else None,
            "Day margin/order": day["contribution_margin"].sum() / day_count if day_count else None,
            "Refund rate %": city_orders["refunded_gmv"].sum() / gross * 100 if gross else None,
            "Night repeat % (full period)": repeats.get(city),
        })
    stats = pd.DataFrame(rows)
    with ui.element("div").classes("chart-grid"):
        chart_card("Net GMV by city", "Gross GMV less reconciled refunds · click a bar to drill down",
                   figure_bar(stats, "City", "Net GMV", "City"), city_click)
        margins = stats.melt(id_vars="City", value_vars=["Night margin/order", "Day margin/order"],
                             var_name="Daypart", value_name="Margin")
        chart_card("Margin by city", "Negative values indicate loss-making selected orders · ₹ / order",
                   figure_bar(margins, "City", "Margin", "Daypart"), city_click)
    title("City scorecard", "Margins follow city/week/daypart filters; night repeat uses the full period.")
    frame_table(stats)


def customers(data, filters: Filters) -> None:
    values = snapshot(data, filters)
    full_period = select_orders(data, Filters(city=filters.city))
    ui.label(
        "Customer statistics use all weeks and dayparts for the selected city. "
        "They do not change with week or daypart filters."
    ).classes("section-subtitle")
    with ui.element("div").classes("kpi-grid"):
        kpi("UNIQUE CUSTOMERS", number(values["customers"]), "Full-period purchasers in selected city", "groups")
        kpi("NIGHT REPEAT RATE", number(values["repeat_rate"], "%", 1), "Full-period customers with 2+ night orders / customers with 1+", "repeat")
        kpi("ORDERS / CUSTOMER", number(values["orders"] / values["customers"], decimals=2), "Full-period orders / purchasing customers", "shopping_bag")
    freq = pd.DataFrame(values["frequency"])
    hourly = select_hourly(data, filters.city)
    distribution = pd.DataFrame(values["distribution"])
    with ui.element("div").classes("chart-grid"):
        chart_card("Purchase frequency", "Orders per customer purchasing in each daypart",
                   figure_bar(freq, "daypart", "orders_per_customer", "daypart"))
        chart_card("Purchase distribution", "Customers by number of selected orders",
                   figure_bar(distribution, "orders", "customers"))
        chart_card("Purchasing patterns", "Selected city · full-period orders by local hour",
                   figure_bar(hourly, "order_hour_ist", "order_count"))
        with ui.card().classes("insight-card"):
            ui.label("CUSTOMER MIX").classes("eyebrow")
            ui.label(number(values["both_dayparts"])).classes("insight-value")
            ui.label("customers ordered in both dayparts during the full period.").classes("insight-copy")

    cohort, weekly = pd.DataFrame(values["cohort"]), pd.DataFrame(values["weekly"])
    title("Daytime behaviour by night-customer cohort",
          "Night membership uses all post-launch orders. The selected-city cohort uses full-period purchasing. "
          "Week and daypart filters do not apply. Descriptive, not causal.")
    with ui.element("div").classes("chart-grid"):
        chart_card("Daytime frequency by cohort", "Full-period daytime orders / purchasing customers, including zeros",
                   figure_bar(cohort, "cohort", "daytime_orders_per_customer", "cohort"))
        chart_card("Daytime gross GMV by cohort", "Full-period daytime gross GMV / purchasing customers · ₹",
                   figure_bar(cohort, "cohort", "daytime_gmv_per_customer", "cohort"))
        if not weekly.empty:
            weekly["week"] = weekly["week_index"].map(lambda x: f"W{x + 1}")
            chart_card("Night customers: daytime trend",
                       "Daytime orders / selected night customers each week; cohort fixed for the selection",
                       figure_line(weekly, "week", "daytime_orders_per_customer"))
        else:
            with ui.card().classes("chart-card"):
                title("Night customers: daytime trend")
                ui.label("No selected customers belong to the full-period night cohort.").classes("empty-state")


def night_forecast(data, filters: Filters) -> None:
    results = data.metadata["forecast"]
    if filters.city == "All cities":
        historical = pd.DataFrame(results["history"]["total_weekly"])
        projected = pd.DataFrame(results["weekly_forecast"])
    else:
        historical = pd.DataFrame(results["history"]["city_weekly"])
        historical = historical.loc[historical["city"].eq(filters.city)].copy()
        projected = pd.DataFrame(results["city_weekly_forecast"])
        projected = projected.loc[projected["city"].eq(filters.city)].copy()
    historical = historical.sort_values("week_start")
    projected = projected.sort_values("week_start")
    total = results["four_week_total"]
    model = results["selected_model"]
    performance = pd.DataFrame(results["model_performance"])
    selected_performance = performance.loc[performance["model"].eq(model)].iloc[0]
    with ui.card().classes("notice-card w-full"):
        ui.icon("info").classes("notice-icon")
        forecast_end = pd.Timestamp(results["weekly_forecast"][-1]["week_end"]).date()
        if forecast_end < pd.Timestamp.now(tz="Asia/Kolkata").date():
            ui.label("Retrospective as-of-data-cutoff forecast: all forecast weeks have elapsed. "
                     "This is not a forecast of the next four weeks from today.").classes("notice-text")
        else:
            ui.label("As-of-data-cutoff forecast; dates are relative to the last complete data week.").classes("notice-text")
    ui.label(
        "City filters the saved forecast; week and daypart filters do not apply on this page. "
        "Export CSV contains selected historical aggregate totals, not forecast results."
    ).classes("section-subtitle")
    count = float(projected["orders"].sum())
    with ui.element("div").classes("kpi-grid"):
        kpi("FOUR-WEEK NIGHT ORDERS", number(count), "Expected orders; saved as-of-cutoff model", "dark_mode")
        if filters.city == "All cities":
            kpi("ILLUSTRATIVE RANGE", f"{number(total['orders_lower'])}–{number(total['orders_upper'])}",
                "Uncalibrated residual envelope; no coverage guarantee", "unfold_more")
            kpi("GROSS GMV", money(total["gross_gmv"]), "Conditional on recent city AOV and mix", "payments")
            kpi("BASE CONTRIBUTION", money(total["contribution_margin"]),
                "Conditional on recent variable economics and fixed store-night costs; not company profit", "account_balance_wallet")
        else:
            kpi("CITY UNCERTAINTY", "Not estimated",
                "Too few time-based errors for a defensible city-level interval", "info")
        kpi("FULL-COHORT MODEL WAPE", number(selected_performance["order_wape_percent"], "%", 2),
            "Overlapping backtests also used for model selection; optimistic", "query_stats")
    figure = go.Figure()
    figure.add_trace(go.Scatter(
        x=historical["week_start"], y=historical["night_orders"],
        name="Historical", mode="lines+markers", line=dict(color=COLORS[0]),
    ))
    error_y = None
    if filters.city == "All cities":
        error_y = dict(
            type="data", symmetric=False, visible=True,
            array=projected["orders_upper"] - projected["orders"],
            arrayminus=projected["orders"] - projected["orders_lower"],
        )
    figure.add_trace(go.Scatter(
        x=projected["week_start"], y=projected["orders"], name="Forecast",
        mode="lines+markers", line=dict(color=COLORS[1], dash="dash"), error_y=error_y,
    ))
    city_data = pd.DataFrame(results["city_four_week_totals"])
    if filters.city != "All cities":
        city_data = city_data.loc[city_data["city"].eq(filters.city)]
    with ui.element("div").classes("chart-grid"):
        chart_card(
            "Historical vs forecast night demand",
            ("Weekly orders · total error bars are uncalibrated residual envelopes, not confidence intervals"
             if filters.city == "All cities" else "Weekly orders · city uncertainty is not estimated"),
            figure,
        )
        chart_card("Four-week city comparison", "Expected orders · city intervals are not estimated",
                   figure_bar(city_data, "city", "orders", "city"))
    title("Model backtests", f"Full-cohort rolling origins · {selected_performance['backtest_predictions']} "
          "overlapping predictions per model, used for selection")
    frame_table(performance.rename(columns={
        "model": "Model", "backtest_predictions": "Predictions", "origin_count": "Origins",
        "order_mae": "Order MAE", "order_wape_percent": "Order WAPE %",
        "mean_forecast_minus_actual": "Order bias", "gross_gmv_wape_percent": "GMV WAPE %",
        "contribution_margin_mae_inr": "Margin MAE ₹",
    }))
    with ui.card().classes("notice-card w-full"):
        ui.icon("warning").classes("notice-icon")
        ui.label(
            f"Only {results['history']['complete_weeks']} historical weeks. "
            f"Ranges use {min(results['residual_counts'].values())}–{max(results['residual_counts'].values())} "
            "errors per horizon and have no stated coverage; "
            "costs, city mix and incentives may change. The saved experiment effect faded, "
            "but this projection is not a policy or causal estimate."
        ).classes("notice-text")


def experiment(data, f: Filters) -> None:
    values = data.metadata["experiment"]["dashboard"]
    group = pd.DataFrame(values["groups"])
    if group.empty:
        ui.label("Full-cohort experiment results are unavailable.").classes("empty-state")
        return
    by_group = group.set_index("experiment_group")
    lift = None
    if {"control", "free_delivery"}.issubset(by_group.index):
        control = float(by_group.loc["control", "night_orders_per_user"])
        if control:
            treatment = float(by_group.loc["free_delivery", "night_orders_per_user"])
            lift = (treatment / control - 1) * 100
    with ui.element("div").classes("kpi-grid"):
        kpi("ASSIGNED USERS", number(int(group["assigned_users"].sum())), "Includes assigned customers with zero orders", "groups")
        kpi("TREATMENT USERS", number(int(group.loc[group["experiment_group"] == "free_delivery", "assigned_users"].sum())), "Assigned, not purchasing customers", "science")
        kpi("CONTROL USERS", number(int(group.loc[group["experiment_group"] == "control", "assigned_users"].sum())), "Assigned, not purchasing customers", "group")
        kpi("RELATIVE NIGHT LIFT", number(lift, "%", 2), "(Treatment orders/user ÷ control orders/user − 1) × 100", "trending_up")
    title("Assigned-user outcomes", "Full experiment cohort; dashboard city, week and daypart filters do not apply. Denominators include assigned non-purchasers.")
    display = group.rename(columns={"experiment_group": "Group", "assigned_users": "Assigned users",
        "night_orders": "Night orders", "night_orders_per_user": "Night orders / user",
        "night_conversion": "Night conversion %", "net_gmv_per_user": "Net GMV / user",
        "margin_per_user": "Margin / user"})
    frame_table(display)
    weekly_rows = values["weekly"]
    with ui.element("div").classes("chart-grid"):
        chart_card("Night orders per assigned user", "Assigned-user denominator includes non-purchasers",
                   figure_bar(group, "experiment_group", "night_orders_per_user", "experiment_group"))
        chart_card("Weekly novelty trend", "Weekly night orders / assigned user · full period",
                   figure_line(pd.DataFrame(weekly_rows), "week", "night orders / user", "group"))
    with ui.card().classes("notice-card w-full"):
        ui.icon("info").classes("notice-icon")
        ui.label("Inference below is the original full-cohort Phase 3 analysis, not a recalculation for the selected filters. AOV is conditional on night purchasing.").classes("notice-text")
    outcomes = data.metadata["experiment"]["outcomes"]
    rows = []
    for label, result in outcomes.items():
        ci = result["bootstrap_95_percent_confidence_interval"]
        rows.append({"Outcome": label.replace("_", " ").capitalize(),
                     "Treatment − control": f"{result['difference_treatment_minus_control']:.4f}",
                     "95% CI": f"[{ci[0]:.4f}, {ci[1]:.4f}]",
                     "Holm p": f"{result['holm_adjusted_p_value_across_primary_outcomes']:.3g}",
                     "Result": "Significant" if result["statistically_significant_after_holm_0_05"] else "Not significant"})
    title("Full-cohort statistical evidence", "User-level bootstrap intervals · Holm-adjusted across six outcomes")
    frame_table(pd.DataFrame(rows))
    tests = data.metadata["experiment"]["interaction_p"]
    ui.label(f"Customer-clustered treatment × week test: night frequency p = {tests['night_order_frequency']:.2g}; "
             f"night conversion p = {tests['night_conversion']:.2g}.").classes("section-subtitle")


def quality(data) -> None:
    audit = data.metadata["quality"]
    with ui.card().classes("notice-card w-full"):
        ui.icon("info").classes("notice-icon")
        ui.label("Audit and validation describe the entire source dataset and are not changed by global filters.").classes("notice-text")
    with ui.element("div").classes("kpi-grid"):
        kpi("RAW ROWS", number(audit["raw_rows"]), "Original order rows before cleaning", "inventory_2")
        kpi("CLEANED ROWS", number(audit["cleaned_rows"]), "All statuses retained after verified duplicate removal", "fact_check")
        kpi("DUPLICATE COPIES", number(audit["exact_duplicates"] + audit["equivalent_duplicates"]), "Exact copies plus verified equivalent source copies", "content_copy")
        kpi("UTC TIMESTAMPS", number(audit["utc_converted"]), "Explicit UTC source timestamps converted to IST during cleaning", "schedule")
        kpi("RAW TEST ROWS", number(audit["test_rows"]), "Test rows excluded from delivered-order analysis", "science")
        kpi("MATCHED REFUNDS", number(audit["matched_refunds"]), "Refund transactions linked to original delivered orders", "currency_exchange")
    title("Cleaning decisions", "Auditable transformations; no original source rows were modified.")
    frame_table(pd.DataFrame([
        {"Check": "Exact duplicate copies removed", "Result": audit["exact_duplicates"]},
        {"Check": "Verified equivalent copies collapsed", "Result": audit["equivalent_duplicates"]},
        {"Check": "Unresolved conflicts quarantined", "Result": audit["conflicts"]},
        {"Check": "Unmatched refunds", "Result": audit["unmatched_refunds"]},
        {"Check": "Quarantined refunds", "Result": audit["quarantined_refunds"]},
        {"Check": "Unknown city values", "Result": audit["unknown_cities"]},
        {"Check": "Missing city rows", "Result": audit["missing_cities"]},
        {"Check": "Invalid normalized timestamps", "Result": audit["invalid_timestamps"]},
    ]))
    title("City normalization", "Only standardized city aggregates are available in the public dashboard.")
    title("Analytical validation", "Stored Phase 3 validation; rerun the analysis to refresh.")
    frame_table(pd.DataFrame([
        {"Check": check["name"].replace("_", " "), "Status": "PASS" if check["passed"] else "FAIL",
         "Expectation": check["expectation"]}
        for check in audit["quality_checks"]
    ]))
    ui.label(f"SQL / Pandas comparisons: {audit['comparisons_passed']}"
             f" / {audit['comparisons_total']} passed. "
             f"Raw file hashes unchanged: {'yes' if audit['raw_hashes_unchanged'] else 'NO'}.").classes("section-subtitle")


if __name__ in {"__main__", "__mp_main__"}:
    ui.run(title="Zippto Intelligence | Night Owl Analytics",
           host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", "8080")),
           reload=False, show=False, dark=True)
