"""ResQSwarm emergency operations command center."""

from __future__ import annotations

import json
import os
import sqlite3
from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st
from dotenv import load_dotenv

from coordinator import ResponseCoordinator
from data.demo_data import initialize_demo_data, reset_demo_data
from database import (
    add_inventory_item,
    add_road_closure,
    add_vehicle,
    create_incident,
    create_relief_order,
    create_supplier,
    delete_inventory_item,
    delete_supplier,
    delete_vehicle,
    initialize_database,
    list_agent_executions,
    list_incidents,
    list_inventory,
    list_order_events,
    list_relief_orders,
    list_road_closures,
    list_suppliers,
    list_system_logs,
    list_vehicles,
    set_road_closure_active,
    set_vehicle_availability,
    transition_relief_order,
    update_pending_relief_order_plan,
    update_incident_analysis,
    update_inventory_quantity,
    update_supplier,
    update_vehicle,
    write_system_log,
)
from services.route_service import RouteService
from services.weather_service import WeatherService

load_dotenv()
try:
    cloud_secrets = st.secrets
except Exception:
    cloud_secrets = {}
for setting_name in ("GEMINI_API_KEY", "GEMINI_MODEL", "RESQSWARM_DB_PATH"):
    if not os.getenv(setting_name) and setting_name in cloud_secrets:
        os.environ[setting_name] = str(cloud_secrets[setting_name])

st.set_page_config(page_title="ResQSwarm | Emergency Operations", page_icon="RS", layout="wide")
px.defaults.template = "plotly_white"
px.defaults.color_discrete_sequence = ["#C64046", "#224F3D", "#D28A32", "#356C87", "#7C8B83", "#73566D"]
st.markdown(
    """
    <style>
            :root {
                --rs-navy:#172B3A; --rs-navy-deep:#10212D; --rs-red:#C64046; --rs-red-dark:#A93138;
                --rs-coral:#E36B56; --rs-ink:#1C2C36; --rs-muted:#53636D; --rs-line:#D5DEE4;
                --rs-paper:#F1F4F6; --rs-white:#FFFFFF; --rs-green:#23694B; --rs-amber:#A96819;
            }
            html, body, [data-testid="stAppViewContainer"] { font-family:"Segoe UI", "Aptos", sans-serif; letter-spacing:0; }
            .stApp, [data-testid="stAppViewContainer"] { background:var(--rs-paper); color:var(--rs-ink); }
            [data-testid="stHeader"] { background:rgba(241,244,246,.96); }
            [data-testid="stMainBlockContainer"] { padding-top:1.6rem; padding-bottom:3rem; max-width:1680px; }
            [data-testid="stSidebar"], [data-testid="stSidebar"] > div:first-child { background:var(--rs-navy); border-right:1px solid #263E4D; }
            [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
            [data-testid="stSidebar"] [data-testid="stCaptionContainer"],
            [data-testid="stSidebar"] h1, [data-testid="stSidebar"] h2,
            [data-testid="stSidebar"] h3, [data-testid="stSidebar"] label { color:#F4F7F9 !important; }
            [data-testid="stSidebar"] h1 { font-size:1.35rem; }
            [data-testid="stSidebar"] [data-testid="stRadio"] label {
                display:flex; align-items:center; min-height:2.55rem; margin:.16rem 0; padding:.45rem .7rem;
                border-left:3px solid transparent; border-radius:0 6px 6px 0; color:#F4F7F9 !important;
                transition:background-color .15s ease, border-color .15s ease;
            }
            [data-testid="stSidebar"] [data-testid="stRadio"] label:hover { background:#243E4E; }
            [data-testid="stSidebar"] [data-testid="stRadio"] label:has(input[type="radio"]:checked) {
                background:var(--rs-red-dark); border-left-color:#FF8D79; color:#FFFFFF !important; font-weight:700;
            }
            [data-testid="stMetric"] {
                min-height:6.25rem; background:var(--rs-white); border:1px solid var(--rs-line);
                border-radius:7px; padding:1rem 1.1rem; box-shadow:0 2px 8px rgba(23,43,58,.055);
            }
            [data-testid="stMetricLabel"] { color:var(--rs-muted) !important; font-weight:600; }
            [data-testid="stMetricValue"] { color:var(--rs-navy) !important; font-weight:750; }
            h1,h2,h3 { color:var(--rs-navy); letter-spacing:0; }
            h1 { font-size:1.72rem; line-height:1.25; }
            h2 { font-size:1.28rem; }
            h3 { font-size:1.04rem; }
            [data-testid="stMarkdownContainer"] h2, [data-testid="stMarkdownContainer"] h3 { margin-top:1.35rem; margin-bottom:.55rem; }
            [data-testid="stCaptionContainer"] { color:var(--rs-muted) !important; }
            .rs-kicker { color:var(--rs-red); text-transform:uppercase; font-size:.72rem; font-weight:750; letter-spacing:.08em; margin-bottom:-.55rem; }
            .rs-muted { color:var(--rs-muted); }
            [data-testid="stWidgetLabel"] p, [data-testid="stWidgetLabel"] label { color:var(--rs-ink) !important; font-weight:600; }
            [data-testid="stTextInput"] input, [data-testid="stNumberInput"] input,
            [data-testid="stTextArea"] textarea, [data-testid="stSelectbox"] [data-baseweb="select"] > div,
            [data-testid="stMultiSelect"] [data-baseweb="select"] > div {
                background:var(--rs-white) !important; color:var(--rs-ink) !important;
                border-color:#AAB8C1 !important; border-radius:5px !important;
            }
            [data-testid="stTextInput"] input::placeholder, [data-testid="stTextArea"] textarea::placeholder { color:#687983 !important; opacity:1; }
            [data-testid="stTextInput"] input:focus, [data-testid="stNumberInput"] input:focus,
            [data-testid="stTextArea"] textarea:focus { border-color:var(--rs-navy) !important; box-shadow:0 0 0 2px rgba(34,79,61,.16) !important; }
            .stButton > button, [data-testid="stFormSubmitButton"] button {
                min-height:2.55rem; border-radius:5px; font-weight:650; transition:background-color .15s ease, border-color .15s ease, color .15s ease;
            }
            .stButton > button[kind="primary"], [data-testid="stFormSubmitButton"] button[kind="primary"] {
                background:var(--rs-navy) !important; border-color:var(--rs-navy) !important; color:#FFFFFF !important;
            }
            .stButton > button[kind="primary"]:hover, [data-testid="stFormSubmitButton"] button[kind="primary"]:hover {
                background:#244558 !important; border-color:#244558 !important; color:#FFFFFF !important;
            }
            .st-key-submit_emergency_report button[kind="primary"],
            .st-key-run_emergency_response button[kind="primary"],
            [class*="st-key-transition_action_"] button[kind="primary"] {
                background:var(--rs-red) !important; border-color:var(--rs-red) !important; color:#FFFFFF !important;
            }
            .st-key-submit_emergency_report button[kind="primary"]:hover,
            .st-key-run_emergency_response button[kind="primary"]:hover,
            [class*="st-key-transition_action_"] button[kind="primary"]:hover {
                background:var(--rs-red-dark) !important; border-color:var(--rs-red-dark) !important;
            }
            .stButton > button[kind="secondary"], [data-testid="stFormSubmitButton"] button[kind="secondary"] {
                background:#FFFFFF !important; border:1px solid #98AAB5 !important; color:var(--rs-navy) !important;
            }
            .stButton > button:disabled, [data-testid="stFormSubmitButton"] button:disabled {
                background:#E2E7EA !important; border-color:#CBD4DA !important; color:#677680 !important; opacity:1 !important;
            }
            [data-testid="stSidebar"] .stButton > button[kind="secondary"] {
                background:#F5F7F8 !important; color:var(--rs-navy) !important; border-color:#D7E0E5 !important;
            }
            [data-testid="stDataFrame"], [data-testid="stTable"] { background:#FFFFFF; border:1px solid var(--rs-line); border-radius:6px; }
            [data-testid="stDataEditor"] { background:#FFFFFF; border:1px solid var(--rs-line); border-radius:6px; overflow:hidden; }
            [data-testid="stForm"] {
                background:#FFFFFF; border:1px solid var(--rs-line); border-radius:7px;
                padding:1.05rem 1.15rem; box-shadow:0 2px 8px rgba(23,43,58,.035);
            }
            [data-testid="stExpander"] details {
                background:#FFFFFF; border:1px solid var(--rs-line); border-radius:6px;
            }
            [data-testid="stExpander"] summary { color:var(--rs-navy); font-weight:650; }
            [data-testid="stPlotlyChart"] { background:#FFFFFF; border:1px solid var(--rs-line); border-radius:6px; padding:.35rem; }
            [data-testid="stAlert"] { border-radius:6px; }
            [data-testid="stTabs"] button[aria-selected="true"] { color:var(--rs-red) !important; border-bottom-color:var(--rs-red) !important; }
            @media(max-width:900px) {
                [data-testid="stMainBlockContainer"] { padding:1.1rem 1rem 2rem; }
                [data-testid="stMetric"] { min-height:5.5rem; padding:.8rem; }
                [data-testid="stMetricValue"] { font-size:1.32rem; }
            }
            @media(max-width:600px) {
                [data-testid="stMainBlockContainer"] { padding:.85rem .65rem 1.5rem; }
                h1 { font-size:1.45rem; }
                [data-testid="stMetric"] { min-height:4.7rem; padding:.65rem; }
                [data-testid="stMetricLabel"] { font-size:.75rem; }
                [data-testid="stMetricValue"] { font-size:1.12rem; }
                [data-testid="stForm"] { padding:.75rem; }
                .stButton > button, [data-testid="stFormSubmitButton"] button { width:100%; }
            }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource
def get_runtime(database_path: str) -> tuple[Any, ResponseCoordinator, RouteService, WeatherService]:
    database = initialize_database(database_path)
    return database, ResponseCoordinator(database), RouteService(timeout_seconds=5), WeatherService(timeout_seconds=5)


connection, coordinator, route_service, weather_service = get_runtime(os.getenv("RESQSWARM_DB_PATH", "resqswarm.db"))
PAGES = (
    "Overview",
    "Emergency Reports",
    "AI Agent Monitor",
    "Supplier Management",
    "Vehicle Fleet",
    "Route Intelligence",
    "Relief Delivery Management",
    "System Logs",
)
PAGE_ICONS = {
    "Overview": "dashboard",
    "Emergency Reports": "campaign",
    "AI Agent Monitor": "smart_toy",
    "Supplier Management": "inventory_2",
    "Vehicle Fleet": "local_shipping",
    "Route Intelligence": "route",
    "Relief Delivery Management": "fact_check",
    "System Logs": "receipt_long",
}


def _empty(message: str) -> None:
    st.info(message)


def _status(status: str, message: str) -> None:
    if status in {"completed", "available", "approved", "delivered"}:
        st.success(message)
    elif status in {"partial", "pending", "unknown", "reserved_pending_approval"}:
        st.warning(message)
    elif status in {"failed", "blocked", "unavailable", "error"}:
        st.error(message)
    else:
        st.info(message)


def _json(value: Any) -> None:
    st.json(value, expanded=False)


def _render_overview() -> None:
    st.markdown('<p class="rs-kicker">Situation overview</p>', unsafe_allow_html=True)
    st.title("Emergency Operations Overview")
    st.caption("Database-backed incident, supplier, fleet, stock, priority, and order status.")
    if st.button("Refresh Dashboard", icon=":material/refresh:"):
        st.rerun()

    incidents = list_incidents(connection)
    suppliers = list_suppliers(connection)
    inventory = list_inventory(connection)
    vehicles = list_vehicles(connection)
    orders = list_relief_orders(connection)
    counts = {state: sum(order["status"] == state for order in orders) for state in ("pending", "approved", "dispatched", "delivered")}
    critical_incidents = sum(
        incident["priority"].casefold() == "critical" or incident["severity"].casefold() == "critical"
        for incident in incidents
    )
    metrics = [
        (":material/emergency_home: Total incidents", len(incidents)),
        (":material/priority_high: Critical incidents", critical_incidents),
        (":material/groups: Affected population", sum(incident["affected_population"] for incident in incidents)),
        (":material/store: Available suppliers", sum(supplier["available_stock"] > 0 for supplier in suppliers)),
        (":material/local_shipping: Available vehicles", sum(vehicle["available"] and not vehicle["current_assignment"] for vehicle in vehicles)),
        (":material/inventory_2: Total inventory quantity", sum(item["quantity"] for item in inventory)),
        (":material/pending_actions: Pending orders", counts["pending"]),
        (":material/verified: Approved orders", counts["approved"]),
        (":material/delivery_truck_bolt: Dispatched orders", counts["dispatched"]),
        (":material/task_alt: Delivered orders", counts["delivered"]),
    ]
    for row_start in (0, 5):
        columns = st.columns(5)
        for column, (label, value) in zip(columns, metrics[row_start:row_start + 5]):
            column.metric(label, value)
    st.caption("Total inventory quantity sums reported counts across units; compare item rows and units in the stock chart.")

    chart_left, chart_middle, chart_right = st.columns([1.1, 1, 1])
    with chart_left:
        st.subheader("Incident distribution")
        if incidents:
            frame = pd.DataFrame(incidents).groupby("disaster_type", as_index=False).size().rename(columns={"size": "Incidents"})
            chart = px.pie(frame, names="disaster_type", values="Incidents", hole=.58, color_discrete_sequence=["#214f3b", "#d7654e", "#d59b45", "#5c8c9a", "#8d9c78"])
            chart.update_layout(margin=dict(l=4, r=4, t=4, b=4), height=275, legend_title=None)
            st.plotly_chart(chart, width="stretch")
        else:
            _empty("No incidents recorded yet.")
    with chart_middle:
        st.subheader("Relief order status")
        if orders:
            status_frame = pd.DataFrame({"Status": list(counts), "Orders": list(counts.values())})
            chart = px.bar(status_frame, x="Status", y="Orders", color="Status", color_discrete_map={"pending": "#d59b45", "approved": "#5c8c9a", "dispatched": "#d7654e", "delivered": "#357a57"})
            chart.update_layout(showlegend=False, margin=dict(l=4, r=4, t=4, b=4), height=275)
            st.plotly_chart(chart, width="stretch")
        else:
            _empty("No relief orders yet. Order-status counts are all zero.")
    with chart_right:
        st.subheader("Emergency priority")
        if incidents:
            frame = pd.DataFrame(incidents).groupby("priority", as_index=False).size().rename(columns={"size": "Incidents"})
            chart = px.bar(frame, x="priority", y="Incidents", color="priority", color_discrete_map={"critical": "#bd4037", "high": "#d7654e", "standard": "#d59b45", "low": "#357a57", "unknown": "#87928c"})
            chart.update_layout(showlegend=False, margin=dict(l=4, r=4, t=4, b=4), height=275, xaxis_title=None)
            st.plotly_chart(chart, width="stretch")
        else:
            _empty("Priority distribution appears after reports are assessed.")

    stock_col, fleet_col = st.columns(2)
    with stock_col:
        st.subheader("Available inventory by item")
        if inventory:
            frame = pd.DataFrame(inventory).groupby(["item", "unit"], as_index=False)["available_quantity"].sum().sort_values("available_quantity")
            chart = px.bar(frame, x="available_quantity", y="item", color="unit", orientation="h", color_discrete_sequence=["#214f3b", "#5c8c9a", "#d59b45", "#d7654e"])
            chart.update_layout(margin=dict(l=4, r=4, t=4, b=4), height=300, xaxis_title="Available quantity", yaxis_title=None, legend_title="Unit")
            st.plotly_chart(chart, width="stretch")
        else:
            _empty("No inventory lines registered.")
    with fleet_col:
        st.subheader("Vehicle availability")
        if vehicles:
            frame = pd.DataFrame([
                {"State": "Available" if vehicle["available"] and not vehicle["current_assignment"] else "Assigned" if vehicle["current_assignment"] else "Unavailable", "Vehicle": vehicle["vehicle_id"]}
                for vehicle in vehicles
            ]).groupby("State", as_index=False).size().rename(columns={"size": "Vehicles"})
            chart = px.bar(frame, x="State", y="Vehicles", color="State", color_discrete_map={"Available": "#357a57", "Assigned": "#d59b45", "Unavailable": "#87928c"})
            chart.update_layout(showlegend=False, margin=dict(l=4, r=4, t=4, b=4), height=300)
            st.plotly_chart(chart, width="stretch")
        else:
            _empty("No fleet records registered.")

    st.subheader("Recent emergency reports")
    if incidents:
        columns = ["incident_code", "disaster_type", "location", "severity", "priority", "affected_population", "created_at", "is_demo"]
        st.dataframe(pd.DataFrame(incidents)[columns].head(12), width="stretch", hide_index=True)
    else:
        _empty("Reports will appear here after they are submitted.")


def _incident_report(incident: dict[str, Any]) -> dict[str, Any]:
    return {
        "incident_id": incident["incident_code"],
        "disaster_type": incident["disaster_type"],
        "location": incident["location"],
        "affected_population_count": incident["affected_population"],
        "report_text": incident["report_text"],
        "verified_impacts": incident["verified_impacts"],
        "requested_supplies": incident["requested_supplies"],
        "weather_observations": incident["weather_observations"],
        "road_blockages": incident["road_blockages"],
    }


def _render_reports() -> None:
    st.markdown('<p class="rs-kicker">Incident intake and response</p>', unsafe_allow_html=True)
    st.title("Emergency Reports")
    reports_tab, workflow_tab = st.tabs(["New report", "Run coordinator"])
    with reports_tab:
        options = ["Flood", "Wildfire", "Earthquake", "Severe storm", "Landslide", "Other"]
        locations = sorted({item["location"] for item in list_inventory(connection) if item["location"]} | {item["location"] for item in list_vehicles(connection)} | {item["location"] for item in list_incidents(connection)})
        with st.form("incident_submission", clear_on_submit=False):
            top = st.columns([1, 1.3, .7])
            disaster_type = top[0].selectbox("Disaster type", options)
            if locations:
                location_option = top[1].selectbox("Known location or manual entry", ["Enter manually", *locations])
                location = top[1].text_input("Incident location", placeholder="Town, district, coordinates") if location_option == "Enter manually" else location_option
            else:
                location = top[1].text_input("Incident location", placeholder="Town, district, coordinates")
            population = top[2].number_input("Affected population", min_value=0, step=1)
            description = st.text_area("Emergency description", height=90, placeholder="Describe the reported event and needs.")
            impacts_text = st.text_area("Verified impacts", height=70, placeholder="One verified impact per line; leave unknowns blank.")
            requested = st.data_editor(
                pd.DataFrame([{"item": "", "quantity": 0.0, "unit": ""}]),
                num_rows="dynamic", width="stretch", hide_index=True, key="incident_supply_editor",
                column_config={
                    "item": st.column_config.TextColumn("Required supply", help="Add or remove rows with the table controls."),
                    "quantity": st.column_config.NumberColumn("Quantity", min_value=0.0, step=1.0),
                    "unit": st.column_config.TextColumn("Unit"),
                },
            )
            route_seed = st.session_state.get("route_draft", [])
            route_rows = st.data_editor(
                pd.DataFrame(route_seed, columns=["origin", "destination", "distance_km", "travel_time_minutes", "road_condition", "road_verification_status", "source"]) if route_seed else pd.DataFrame(columns=["origin", "destination", "distance_km", "travel_time_minutes", "road_condition", "road_verification_status", "source"]),
                num_rows="dynamic", width="stretch", hide_index=True, key="incident_route_editor",
                column_config={
                    "road_condition": st.column_config.SelectboxColumn("Road condition", options=["open", "passable", "closed", "blocked", "unknown"]),
                    "road_verification_status": st.column_config.SelectboxColumn("Verification", options=["operator_verified", "unverified"]),
                },
            )
            weights = st.data_editor(
                pd.DataFrame(columns=["item", "unit", "weight_per_unit_kg"]),
                num_rows="dynamic", width="stretch", hide_index=True, key="incident_weight_editor",
                column_config={"weight_per_unit_kg": st.column_config.NumberColumn("Weight per unit (kg)", min_value=0.0)},
            )
            blockages_text = st.text_area("Known road blockages", height=60, placeholder="Describe known closures; one per line.")
            weather_draft = st.session_state.get("weather_draft")
            if weather_draft:
                st.info(f"Open-Meteo observations attached from {weather_draft.get('source')} at {weather_draft.get('observed_at')}.")
            weather_observation = st.text_area("Weather observations", height=65, placeholder="Optional operator observations; not a forecast.")
            submitted = st.form_submit_button("Submit emergency report", type="primary", width="stretch", key="submit_emergency_report")
        if submitted:
            if not location.strip() or not description.strip():
                st.error("Location and emergency description are required.")
            else:
                supply_list = []
                invalid_supply = False
                for row in requested.to_dict("records"):
                    item, unit, quantity = row.get("item"), row.get("unit"), row.get("quantity")
                    if not item and not unit and (pd.isna(quantity) or quantity == 0):
                        continue
                    if not isinstance(item, str) or not item.strip() or not isinstance(unit, str) or not unit.strip() or pd.isna(quantity) or quantity <= 0:
                        invalid_supply = True
                        break
                    supply_list.append({"item": item.strip(), "quantity": float(quantity), "unit": unit.strip()})
                if invalid_supply or not supply_list:
                    st.error("Add at least one valid supply item with a positive quantity and unit.")
                else:
                    routes = []
                    for row in route_rows.to_dict("records"):
                        if not isinstance(row.get("origin"), str) or not row["origin"].strip() or not isinstance(row.get("destination"), str) or not row["destination"].strip():
                            continue
                        verified = row.get("road_verification_status") == "operator_verified"
                        routes.append({
                            **row,
                            "origin": row["origin"].strip(),
                            "destination": row["destination"].strip(),
                            "road_condition": row.get("road_condition") if verified else "unknown",
                            "road_verification_status": "operator_verified" if verified else "unverified",
                        })
                    weight_map = {}
                    for row in weights.to_dict("records"):
                        if isinstance(row.get("item"), str) and row["item"].strip() and isinstance(row.get("unit"), str) and row["unit"].strip() and pd.notna(row.get("weight_per_unit_kg")):
                            weight_map[f"{row['item'].strip()}|{row['unit'].strip()}"] = float(row["weight_per_unit_kg"])
                    weather = (
                        {"status": "operator_reported", "conditions": weather_observation.strip(), "source": "Operator report"}
                        if weather_observation.strip()
                        else weather_draft
                        if weather_draft
                        else {"status": "unknown", "conditions": None, "source": None}
                    )
                    details = {
                        "verified_impacts": [line.strip() for line in impacts_text.splitlines() if line.strip()],
                        "requested_supplies": supply_list,
                        "route_information": routes,
                        "weight_information": weight_map,
                        "road_blockages": [line.strip() for line in blockages_text.splitlines() if line.strip()],
                        "weather_observations": weather,
                    }
                    try:
                        incident = create_incident(connection, disaster_type, location.strip(), int(population), description.strip(), details)
                        st.session_state["selected_incident_code"] = incident["incident_code"]
                        st.session_state["selected_incident_routes"] = routes
                        st.session_state["selected_incident_weights"] = weight_map
                        st.success(f"Report saved as {incident['incident_code']}. Run it from the coordinator tab when ready.")
                    except (sqlite3.Error, ValueError) as exc:
                        write_system_log(connection, "error", "report_form", str(exc))
                        st.error("Incident report could not be saved. Check the fields and try again.")
    with workflow_tab:
        incidents = list_incidents(connection)
        if not incidents:
            _empty("Submit an emergency report before running the coordinator.")
        else:
            labels = {f"{item['incident_code']} · {item['disaster_type']} · {item['location']}": item for item in incidents}
            default_label = next((label for label, item in labels.items() if item["incident_code"] == st.session_state.get("selected_incident_code")), next(iter(labels)))
            selected_label = st.selectbox("Incident to coordinate", list(labels), index=list(labels).index(default_label))
            selected_incident = labels[selected_label]
            st.write(f"**Population:** {selected_incident['affected_population']:,}  ·  **Report:** {selected_incident['report_text']}")
            if selected_incident["is_demo"]:
                st.warning("This incident is simulated demo data.")
            if st.button("Run Emergency Response", type="primary", icon=":material/play_arrow:", key="run_emergency_response"):
                report = _incident_report(selected_incident)
                routes = selected_incident["route_information"]
                if selected_incident["incident_code"] == st.session_state.get("selected_incident_code"):
                    routes = st.session_state.get("selected_incident_routes", routes)
                weight_map = selected_incident["weight_information"]
                context = {
                    "destination": selected_incident["location"],
                    "routes": routes,
                    "weight_per_unit_kg": weight_map,
                    "known_road_closures": [
                        *list_road_closures(connection, active_only=True),
                        *[
                            {"origin": None, "destination": selected_incident["location"], "details": detail, "source": "Incident report"}
                            for detail in selected_incident["road_blockages"]
                        ],
                    ],
                    "weather_information": selected_incident["weather_observations"],
                }
                progress_area = st.container()
                progress_statuses = {}

                def report_agent_status(event: dict[str, Any]) -> None:
                    agent_name = event["agent"]
                    label = agent_name.replace("_", " ").title()
                    state = event["status"]
                    if state == "waiting":
                        with progress_area:
                            progress_statuses[agent_name] = st.status(f"{label} · Waiting", state="running", expanded=False)
                    elif state == "running":
                        status_container = progress_statuses.get(agent_name)
                        if status_container is None:
                            with progress_area:
                                status_container = st.status(f"{label} · Running", state="running", expanded=True)
                            progress_statuses[agent_name] = status_container
                        else:
                            status_container.update(label=f"{label} · Running", state="running", expanded=True)
                        with status_container:
                            st.markdown("**Input received**")
                            st.json(event.get("input", {}), expanded=False)
                    else:
                        status_container = progress_statuses.get(agent_name)
                        final_state = "error" if state == "failed" else "complete"
                        if status_container is None:
                            with progress_area:
                                status_container = st.status(f"{label} · {state.title()}", state=final_state, expanded=False)
                            progress_statuses[agent_name] = status_container
                        else:
                            status_container.update(label=f"{label} · {state.title()}", state=final_state, expanded=False)
                        with status_container:
                            st.caption(f"Execution time: {event.get('duration_ms', 0):.1f} ms")
                            st.markdown("**Input received**")
                            st.json(event.get("input", {}), expanded=False)
                            st.markdown("**Output generated**")
                            st.json(event.get("output", {}), expanded=False)
                try:
                    result = coordinator.coordinate_response(
                        report, context, execution_callback=report_agent_status
                    )
                    update_incident_analysis(connection, selected_incident["id"], result["emergency_details"]["analysis"])
                    st.session_state["last_response"] = result
                    st.session_state["last_response_run_id"] = result.get("run_id")
                    if result.get("plan_feasible"):
                        result["order_status"]["status"] = "pending"
                        result["order_status"]["human_approval_status"] = "pending"
                        order_id = create_relief_order(connection, selected_incident["id"], result)
                        result["relief_order_id"] = order_id
                        update_pending_relief_order_plan(connection, order_id, result)
                        st.success(f"Feasible plan saved as relief order RO-{order_id:05d}; it is pending human approval.")
                    else:
                        st.warning("No fully feasible relief order was created. Review shortages, routes, vehicle capacity, and agent results below.")
                    st.json(result, expanded=True)
                except Exception as exc:
                    write_system_log(connection, "error", "coordinator_ui", str(exc), selected_incident["incident_code"])
                    st.error(f"Coordinator run failed: {exc}")


def _render_agent_monitor() -> None:
    st.markdown('<p class="rs-kicker">Execution history</p>', unsafe_allow_html=True)
    st.title("AI Agent Monitor")
    run_ids = list(dict.fromkeys(row["run_id"] for row in list_agent_executions(connection)))
    current_run = st.session_state.get("last_response_run_id")
    if current_run in run_ids:
        run_ids.remove(current_run)
        run_ids.insert(0, current_run)
    if not run_ids:
        _empty("No recorded executions yet. Run an emergency through the coordinator to populate this monitor.")
        return
    selected_run = st.selectbox("Execution run", run_ids)
    executions = list_agent_executions(connection, selected_run)
    for record in executions:
        with st.expander(f"{record['sequence']}. {record['agent'].replace('_', ' ').title()} · {record['status'].title()} · {record['duration_ms']:.1f} ms", expanded=True):
            st.caption(f"Started {record['started_at']} · Completed {record['completed_at']}")
            if record["error_message"]:
                st.error(record["error_message"])
            input_column, output_column = st.columns(2)
            with input_column:
                st.markdown("**Input received**")
                _json(record["input"])
            with output_column:
                st.markdown("**Output generated**")
                _json(record["output"])
    st.caption("Statuses and timings are read from persisted coordinator execution records.")


def _render_suppliers() -> None:
    st.markdown('<p class="rs-kicker">Partner network</p>', unsafe_allow_html=True)
    st.title("Supplier Management")
    supplier_tab, inventory_tab = st.tabs(["Suppliers", "Inventory"])
    suppliers = list_suppliers(connection)
    with supplier_tab:
        if suppliers:
            st.dataframe(pd.DataFrame(suppliers), width="stretch", hide_index=True)
            lookup = {f"{item['name']} · {item['location']} · #{item['id']}": item for item in suppliers}
            selected = st.selectbox("Supplier to edit or delete", list(lookup))
            supplier = lookup[selected]
            with st.form("update_supplier"):
                columns = st.columns(2)
                name = columns[0].text_input("Supplier name", value=supplier["name"])
                location = columns[1].text_input("Supplier location", value=supplier["location"])
                columns = st.columns(2)
                contact = columns[0].text_input("Contact person", value=supplier["contact_name"])
                email = columns[1].text_input("Email", value=supplier["email"])
                columns = st.columns(2)
                phone = columns[0].text_input("Phone", value=supplier["phone"])
                notes = columns[1].text_input("Notes", value=supplier["notes"])
                save_supplier = st.form_submit_button("Save supplier details")
            if save_supplier:
                try:
                    update_supplier(connection, supplier["id"], name, location, contact, email, phone, notes)
                    st.success("Supplier details updated.")
                    st.rerun()
                except (sqlite3.Error, ValueError) as exc:
                    st.error(str(exc))
            if st.button("Delete selected supplier", key="delete_supplier"):
                try:
                    delete_supplier(connection, supplier["id"])
                    st.success("Supplier deleted.")
                    st.rerun()
                except (sqlite3.Error, ValueError) as exc:
                    st.error(str(exc))
        else:
            _empty("No suppliers registered. Add suppliers or initialize demo data.")
        with st.form("new_supplier", clear_on_submit=True):
            st.subheader("Register supplier")
            cols = st.columns(2)
            new_name = cols[0].text_input("New supplier name")
            new_location = cols[1].text_input("Supplier location")
            cols = st.columns(2)
            new_contact = cols[0].text_input("Contact name")
            new_email = cols[1].text_input("Contact email")
            cols = st.columns(2)
            new_phone = cols[0].text_input("Contact phone")
            new_notes = cols[1].text_input("Notes")
            create_button = st.form_submit_button("Register supplier")
        if create_button:
            if not new_name.strip() or not new_location.strip():
                st.error("Supplier name and location are required.")
            else:
                try:
                    create_supplier(connection, new_name, new_location, new_contact, new_email, new_phone, new_notes)
                    st.success("Supplier registered.")
                    st.rerun()
                except sqlite3.IntegrityError:
                    st.error("A supplier with that name and location already exists.")

    with inventory_tab:
        inventory = list_inventory(connection)
        if inventory:
            st.dataframe(pd.DataFrame(inventory), width="stretch", hide_index=True)
            choices = {f"#{item['id']} · {item['supplier']} · {item['item']} ({item['unit']})": item for item in inventory}
            selected_item = st.selectbox("Inventory row", list(choices))
            selected = choices[selected_item]
            st.caption(f"On hand {selected['quantity']:,.2f} · Reserved {selected['allocated_quantity']:,.2f} · Available {selected['available_quantity']:,.2f}")
            with st.form("update_inventory"):
                quantity = st.number_input("New on-hand quantity", min_value=float(selected["allocated_quantity"]), value=float(selected["quantity"]), step=1.0)
                update_button = st.form_submit_button("Update quantity")
            if update_button:
                try:
                    update_inventory_quantity(connection, selected["id"], float(quantity))
                    st.success("Inventory updated.")
                    st.rerun()
                except (sqlite3.Error, ValueError) as exc:
                    st.error(str(exc))
            if st.button("Delete selected inventory row", key="delete_inventory"):
                try:
                    delete_inventory_item(connection, selected["id"])
                    st.success("Inventory row deleted.")
                    st.rerun()
                except (sqlite3.Error, ValueError) as exc:
                    st.error(str(exc))
        else:
            _empty("No stock records available.")
        suppliers = list_suppliers(connection)
        if suppliers:
            with st.form("new_inventory", clear_on_submit=True):
                st.subheader("Add stock")
                supplier_labels = {f"{supplier['name']} · {supplier['location']}": supplier for supplier in suppliers}
                supplier_choice = st.selectbox("Supplier", list(supplier_labels))
                fields = st.columns(3)
                item_name = fields[0].text_input("Item")
                item_quantity = fields[1].number_input("Quantity", min_value=0.0, step=1.0)
                item_unit = fields[2].text_input("Unit")
                stock_location = st.text_input("Stock location", value=supplier_labels[supplier_choice]["location"])
                add_stock = st.form_submit_button("Add inventory")
            if add_stock:
                if not item_name.strip() or not item_unit.strip() or item_quantity <= 0:
                    st.error("Item, positive quantity, and unit are required.")
                else:
                    supplier = supplier_labels[supplier_choice]
                    add_inventory_item(connection, supplier["name"], item_name, float(item_quantity), item_unit, stock_location, supplier_id=supplier["id"])
                    st.success("Inventory added.")
                    st.rerun()
        else:
            st.info("Register a supplier before adding stock.")


def _render_fleet() -> None:
    st.markdown('<p class="rs-kicker">Transport readiness</p>', unsafe_allow_html=True)
    st.title("Vehicle Fleet")
    vehicles = list_vehicles(connection)
    available_count = sum(vehicle["available"] and not vehicle["current_assignment"] for vehicle in vehicles)
    assigned_count = sum(bool(vehicle["current_assignment"]) for vehicle in vehicles)
    utilization = round((assigned_count / len(vehicles)) * 100, 1) if vehicles else 0
    metrics = st.columns(4)
    metrics[0].metric("Registered vehicles", len(vehicles))
    metrics[1].metric("Available", available_count)
    metrics[2].metric("Assigned or reserved", assigned_count)
    metrics[3].metric("Fleet utilization", f"{utilization}%")
    if vehicles:
        frame = pd.DataFrame([
            {"Vehicle": vehicle["vehicle_id"], "Type": vehicle["vehicle_type"], "Capacity (kg)": vehicle["capacity_kg"], "Location": vehicle["location"], "Availability": "Available" if vehicle["available"] and not vehicle["current_assignment"] else "Assigned" if vehicle["current_assignment"] else "Unavailable", "Current assignment": vehicle["current_assignment"] or "—", "Demo": vehicle["is_demo"]}
            for vehicle in vehicles
        ])
        st.dataframe(frame, width="stretch", hide_index=True)
        lookup = {vehicle["vehicle_id"]: vehicle for vehicle in vehicles}
        selected_id = st.selectbox("Vehicle to update", list(lookup))
        vehicle = lookup[selected_id]
        if vehicle["current_assignment"]:
            st.warning(f"Reserved for {vehicle['current_assignment']}; assignment cannot be changed until delivered.")
        with st.form("update_vehicle"):
            cols = st.columns(3)
            vehicle_type = cols[0].text_input("Vehicle type", value=vehicle["vehicle_type"])
            capacity = cols[1].number_input("Capacity (kg)", min_value=0.0, value=float(vehicle["capacity_kg"]), step=100.0)
            location = cols[2].text_input("Current location", value=vehicle["location"])
            available = st.toggle("Available for planning", value=vehicle["available"], disabled=bool(vehicle["current_assignment"]))
            save_vehicle = st.form_submit_button("Save vehicle")
        if save_vehicle:
            try:
                update_vehicle(connection, selected_id, vehicle_type, float(capacity), location)
                if not vehicle["current_assignment"]:
                    set_vehicle_availability(connection, selected_id, available)
                st.success("Vehicle details saved.")
                st.rerun()
            except (sqlite3.Error, ValueError) as exc:
                st.error(str(exc))
        if st.button("Delete selected vehicle", key="delete_vehicle"):
            try:
                delete_vehicle(connection, selected_id)
                st.success("Vehicle deleted.")
                st.rerun()
            except (sqlite3.Error, ValueError) as exc:
                st.error(str(exc))
    else:
        _empty("No vehicles registered. Add fleet records or initialize demo data.")
    with st.form("new_vehicle", clear_on_submit=True):
        st.subheader("Register vehicle")
        cols = st.columns(4)
        new_id = cols[0].text_input("Vehicle ID")
        new_type = cols[1].text_input("Vehicle type")
        new_capacity = cols[2].number_input("Capacity (kg)", min_value=0.0, step=100.0)
        new_location = cols[3].text_input("Current location")
        add_vehicle_button = st.form_submit_button("Register vehicle")
    if add_vehicle_button:
        if not new_id.strip() or not new_type.strip() or not new_location.strip() or new_capacity <= 0:
            st.error("Vehicle ID, type, location, and positive capacity are required.")
        else:
            try:
                add_vehicle(connection, new_id.strip(), new_type.strip(), float(new_capacity), new_location.strip())
                st.success("Vehicle registered.")
                st.rerun()
            except sqlite3.IntegrityError:
                st.error("That vehicle ID is already registered.")


def _render_routes() -> None:
    st.markdown('<p class="rs-kicker">External route and weather data</p>', unsafe_allow_html=True)
    st.title("Route Intelligence")
    st.caption("OSM/OSRM distances and travel times are estimates. Road closures and safety remain unverified unless independently confirmed.")
    route_tab, weather_tab, closures_tab = st.tabs(["Route alternatives", "Weather observations", "Road closures"])
    with route_tab:
        with st.form("route_lookup"):
            cols = st.columns(2)
            origin = cols[0].text_input("Origin")
            destination = cols[1].text_input("Destination")
            find_route = st.form_submit_button("Find route alternatives", type="primary")
        if find_route:
            if not origin.strip() or not destination.strip():
                st.error("Enter both origin and destination.")
            else:
                with st.spinner("Querying OSM and OSRM; public service response may take a few seconds..."):
                    route_result = route_service.get_route(origin.strip(), destination.strip())
                st.session_state["route_lookup_result"] = route_result
        route_result = st.session_state.get("route_lookup_result")
        if route_result:
            if route_result.get("status") == "available":
                st.warning(route_result.get("warning", "Road condition is not verified."))
                route_frame = pd.DataFrame(route_result["routes"])
                st.dataframe(route_frame.drop(columns=["geometry"], errors="ignore"), width="stretch", hide_index=True)
                if len(route_frame):
                    selected_index = st.selectbox("Route alternative", range(len(route_frame)), format_func=lambda index: f"Option {index + 1}: {route_frame.iloc[index]['distance_km']} km / {route_frame.iloc[index]['travel_time_minutes']} min")
                    selected_route = route_frame.iloc[selected_index].to_dict()
                    verified_open = st.checkbox("I have independently confirmed this route is open and passable.")
                    if st.button("Use route in emergency report"):
                        selected_route["road_condition"] = "open" if verified_open else "unknown"
                        selected_route["road_verification_status"] = "operator_verified" if verified_open else "unverified"
                        selected_route["source"] = "Operator verification + OSRM estimate" if verified_open else "OSRM estimate; road not verified"
                        st.session_state["route_draft"] = [{key: selected_route.get(key) for key in ("origin", "destination", "distance_km", "travel_time_minutes", "road_condition", "road_verification_status", "source")}]
                        st.success("Route copied to Emergency Reports. It is not marked open unless you confirmed it.")
            else:
                _status("unavailable", f"Routing unavailable: {route_result.get('error', {}).get('message', 'No route data returned.')}")
        known_points = sorted({row["location"] for row in list_inventory(connection) if row["location"]} | {row["location"] for row in list_incidents(connection)} | {row["location"] for row in list_vehicles(connection)})
        if known_points:
            st.subheader("Registered operational locations")
            if st.button("Geocode registered locations for map"):
                points = []
                for place in known_points[:12]:
                    result = route_service.geocode(place)
                    if result.get("status") == "available":
                        points.append({"location": place, "lat": result["latitude"], "lon": result["longitude"]})
                st.session_state["location_map_points"] = points
            points = st.session_state.get("location_map_points", [])
            if points:
                st.map(pd.DataFrame(points), latitude="lat", longitude="lon", size=30)
                st.dataframe(pd.DataFrame(points), width="stretch", hide_index=True)
            else:
                st.caption("Map positions are fetched on demand; no coordinates have been resolved yet.")
    with weather_tab:
        with st.form("weather_lookup"):
            place = st.text_input("Location for current weather")
            check_weather = st.form_submit_button("Fetch Open-Meteo observations")
        if check_weather:
            if not place.strip():
                st.error("Enter a location.")
            else:
                with st.spinner("Resolving location and querying Open-Meteo..."):
                    coordinates = route_service.geocode(place.strip())
                    if coordinates.get("status") == "available":
                        observation = weather_service.get_current_conditions(coordinates["latitude"], coordinates["longitude"])
                    else:
                        observation = {"status": "unknown", "conditions": None, "source": None, "error": coordinates.get("error")}
                st.session_state["weather_lookup_result"] = observation
                st.session_state["weather_lookup_location"] = place.strip()
        observation = st.session_state.get("weather_lookup_result")
        if observation:
            if observation.get("status") == "available":
                st.success(f"Current observations from {observation['source']} for {st.session_state.get('weather_lookup_location')}.")
                st.json(observation, expanded=True)
                if st.button("Attach observations to next report"):
                    st.session_state["weather_draft"] = observation
                    st.success("Weather observations are ready to attach to an emergency report.")
            else:
                st.warning(f"Weather is unknown: {observation.get('error', {}).get('message', 'Service unavailable.')}")
                st.json(observation, expanded=False)
        st.caption("Weather data is observational and does not establish road safety.")
    with closures_tab:
        with st.form("road_closure_form", clear_on_submit=True):
            cols = st.columns(2)
            closure_origin = cols[0].text_input("Closure origin")
            closure_destination = cols[1].text_input("Closure destination")
            closure_details = st.text_input("Closure details")
            closure_source = st.text_input("Report source")
            add_closure = st.form_submit_button("Record road closure")
        if add_closure:
            if not all(value.strip() for value in (closure_origin, closure_destination, closure_details, closure_source)):
                st.error("All closure fields are required.")
            else:
                add_road_closure(connection, closure_origin, closure_destination, closure_details, closure_source)
                st.success("Road closure recorded and will block matching route plans.")
                st.rerun()
        closures = list_road_closures(connection)
        if closures:
            st.dataframe(pd.DataFrame(closures), width="stretch", hide_index=True)
            active = [closure for closure in closures if closure["active"]]
            if active:
                lookup = {f"{row['origin']} → {row['destination']} · #{row['id']}": row for row in active}
                label = st.selectbox("Clear a closure", list(lookup))
                if st.button("Mark selected closure inactive"):
                    set_road_closure_active(connection, lookup[label]["id"], False)
                    st.success("Closure marked inactive; source history retained.")
                    st.rerun()
        else:
            _empty("No known road closures recorded.")


def _render_deliveries() -> None:
    st.markdown('<p class="rs-kicker">Approval, dispatch, delivery</p>', unsafe_allow_html=True)
    st.title("Relief Delivery Management")
    orders = list_relief_orders(connection)
    states = ("pending", "approved", "dispatched", "delivered")
    columns = st.columns(4)
    for column, state in zip(columns, states):
        column.metric(state.title(), sum(order["status"] == state for order in orders))
    if not orders:
        _empty("No relief orders yet. Orders are created only after a fully feasible coordinator plan.")
        return
    table = pd.DataFrame([{"Order": f"RO-{order['id']:05d}", "Incident": order["incident_code"], "Status": order["status"].title(), "Created": order["created_at"], "Updated": order["updated_at"], "Demo": order["is_demo"]} for order in orders])
    st.dataframe(table, width="stretch", hide_index=True)
    lookup = {f"RO-{order['id']:05d} · {order['incident_code']} · {order['status'].title()}": order for order in orders}
    label = st.selectbox("Open relief order", list(lookup))
    order = lookup[label]
    plan_column, action_column = st.columns([1.4, 1])
    with plan_column:
        st.subheader("Plan and assignments")
        _json(order["plan"])
        supply = order["plan"].get("supply_allocation", {})
        st.markdown("**Suppliers and allocated quantities**")
        if supply.get("allocations"):
            st.dataframe(pd.DataFrame(supply["allocations"]), width="stretch", hide_index=True)
        st.markdown("**Vehicles and routes**")
        deliveries = (order["plan"].get("logistics_plan") or {}).get("deliveries", [])
        if deliveries:
            st.dataframe(pd.DataFrame([{ "vehicle": row.get("vehicle", {}).get("vehicle_id"), "origin": row.get("origin"), "destination": row.get("destination"), "item": row.get("item"), "quantity": row.get("quantity"), "route": row.get("route") } for row in deliveries]), width="stretch", hide_index=True)
    with action_column:
        st.subheader("Operator state transition")
        next_status = {"pending": "approved", "approved": "dispatched", "dispatched": "delivered"}.get(order["status"])
        if next_status is None:
            st.success("Delivery recorded as complete by an operator.")
        else:
            st.warning(f"Current state: {order['status'].title()} · Next state: {next_status.title()}")
            with st.form(f"transition_{order['id']}"):
                operator = st.text_input("Operator name", key=f"operator_{order['id']}")
                note = st.text_area("Confirmation / approval note", key=f"note_{order['id']}", height=80)
                confirm = st.checkbox(f"I confirm this order is actually {next_status}.", key=f"confirm_{order['id']}")
                submit = st.form_submit_button(
                    f"Record {next_status.title()}",
                    type="primary",
                    key=f"transition_action_{order['id']}",
                )
            if submit:
                if not operator.strip() or not confirm:
                    st.error("An operator name and explicit confirmation are required.")
                else:
                    try:
                        transition_relief_order(connection, order["id"], next_status, operator, note.strip() or None)
                        st.success(f"Order status recorded as {next_status}.")
                        st.rerun()
                    except (sqlite3.Error, ValueError) as exc:
                        write_system_log(connection, "error", "relief_delivery", str(exc), order["incident_code"])
                        st.error(f"Transition rejected: {exc}")
        st.subheader("Audit trail")
        events = list_order_events(connection, order["id"])
        if events:
            st.dataframe(pd.DataFrame(events), width="stretch", hide_index=True)
        else:
            _empty("No status events recorded.")


def _render_system_logs() -> None:
    st.markdown('<p class="rs-kicker">Operational audit</p>', unsafe_allow_html=True)
    st.title("System Logs")
    execution_tab, application_tab = st.tabs(["Agent executions", "Application events"])
    with execution_tab:
        executions = list_agent_executions(connection, limit=500)
        if executions:
            st.dataframe(pd.DataFrame([{ "Run": row["run_id"], "Incident": row["incident_code"], "Sequence": row["sequence"], "Agent": row["agent"], "Status": row["status"], "Duration ms": row["duration_ms"], "Error": row["error_message"], "Started": row["started_at"] } for row in executions]), width="stretch", hide_index=True)
            run_id = st.selectbox("Inspect run input/output", list(dict.fromkeys(row["run_id"] for row in executions)))
            for execution in list_agent_executions(connection, run_id):
                with st.expander(f"{execution['sequence']}. {execution['agent']} · {execution['status']}"):
                    columns = st.columns(2)
                    columns[0].json(execution["input"])
                    columns[1].json(execution["output"])
        else:
            _empty("No agent executions have been recorded.")
    with application_tab:
        logs = list_system_logs(connection)
        if logs:
            st.dataframe(pd.DataFrame(logs), width="stretch", hide_index=True)
        else:
            _empty("No application errors or events have been recorded.")


def _sidebar() -> str:
    with st.sidebar:
        st.markdown('<p class="rs-kicker">ResQSwarm</p>', unsafe_allow_html=True)
        st.title("Command Center")
        st.caption("Emergency response coordination")
        page = st.radio(
            "Navigation",
            PAGES,
            format_func=lambda label: f":material/{PAGE_ICONS[label]}: {label}",
            label_visibility="collapsed",
        )
        st.divider()
        if st.button("Initialize Demo Data", icon=":material/database_upload:", width="stretch", help="Adds clearly marked demo records once."):
            try:
                inserted = initialize_demo_data(connection)
                st.success("Demo records initialized." if inserted else "Demo data was already initialized.")
                st.rerun()
            except sqlite3.Error as exc:
                st.error(f"Demo initialization failed: {exc}")
        reset_generation = st.session_state.get("demo_reset_generation", 0)
        reset_confirmation_key = f"confirm_demo_reset_{reset_generation}"
        confirm_reset = st.checkbox("Confirm demo-data reset", key=reset_confirmation_key)
        if st.button("Reset Demo Data", icon=":material/delete_sweep:", width="stretch", disabled=not confirm_reset):
            try:
                reset_demo_data(connection)
                st.session_state["demo_reset_generation"] = reset_generation + 1
                st.success("Demo-only records removed.")
                st.rerun()
            except (sqlite3.Error, ValueError) as exc:
                st.error(f"Demo reset failed: {exc}")
        st.divider()
        st.caption("Gemini: configured" if os.getenv("GEMINI_API_KEY") else "Gemini: API key missing")
        st.caption("Weather / routes: Open-Meteo + OSM/OSRM on demand")
        st.caption("Simulated rows are labeled Demo")
    return page


def main() -> None:
    page = _sidebar()
    renderers = {
        "Overview": _render_overview,
        "Emergency Reports": _render_reports,
        "AI Agent Monitor": _render_agent_monitor,
        "Supplier Management": _render_suppliers,
        "Vehicle Fleet": _render_fleet,
        "Route Intelligence": _render_routes,
        "Relief Delivery Management": _render_deliveries,
        "System Logs": _render_system_logs,
    }
    try:
        renderers[page]()
    except (sqlite3.Error, ValueError, KeyError) as exc:
        write_system_log(connection, "error", page, str(exc))
        st.error(f"This section could not be loaded: {exc}")


if __name__ == "__main__":
    main()
