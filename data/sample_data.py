"""Clearly labeled sample records used only by the explicit demo-data action."""

DEMO_SUPPLIERS = [
    {
        "name": "Northbank Relief Depot",
        "location": "Northbank",
        "contact_name": "Demo Contact A",
        "email": "demo-northbank@example.invalid",
        "phone": "000-000-0101",
        "notes": "Simulated demo supplier; not a real contact.",
    },
    {
        "name": "East District Warehouse",
        "location": "East District",
        "contact_name": "Demo Contact B",
        "email": "demo-east@example.invalid",
        "phone": "000-000-0102",
        "notes": "Simulated demo supplier; not a real contact.",
    },
]

DEMO_INVENTORY = [
    {"supplier": "Northbank Relief Depot", "item": "Drinking water", "quantity": 420, "unit": "cases", "location": "Northbank"},
    {"supplier": "Northbank Relief Depot", "item": "Blankets", "quantity": 180, "unit": "units", "location": "Northbank"},
    {"supplier": "Northbank Relief Depot", "item": "Hygiene kits", "quantity": 95, "unit": "kits", "location": "Northbank"},
    {"supplier": "East District Warehouse", "item": "Drinking water", "quantity": 260, "unit": "cases", "location": "East District"},
    {"supplier": "East District Warehouse", "item": "First-aid kits", "quantity": 70, "unit": "kits", "location": "East District"},
]

DEMO_VEHICLES = [
    {"vehicle_id": "DEMO-TRUCK-01", "vehicle_type": "Box truck", "capacity_kg": 3200, "location": "Northbank"},
    {"vehicle_id": "DEMO-VAN-02", "vehicle_type": "Cargo van", "capacity_kg": 900, "location": "East District"},
    {"vehicle_id": "DEMO-TRUCK-03", "vehicle_type": "Flatbed truck", "capacity_kg": 4800, "location": "Northbank"},
]

DEMO_INCIDENTS = [
    {
        "disaster_type": "Flood",
        "location": "Riverside Ward",
        "affected_population": 640,
        "report_text": "SIMULATED DEMO: River flooding has affected low-lying homes; evacuation and clean water are requested.",
        "details": {
            "severity": "high",
            "priority": "critical",
            "verified_impacts": ["SIMULATED: 140 homes reported inundated"],
            "requested_supplies": [{"item": "Drinking water", "quantity": 120, "unit": "cases"}],
            "route_information": [],
            "weather_observations": {"status": "unknown", "conditions": None},
        },
    },
    {
        "disaster_type": "Severe storm",
        "location": "East District",
        "affected_population": 85,
        "report_text": "SIMULATED DEMO: Wind damage reported; shelter materials and first aid requested.",
        "details": {
            "severity": "moderate",
            "priority": "high",
            "verified_impacts": ["SIMULATED: several temporary shelters damaged"],
            "requested_supplies": [{"item": "First-aid kits", "quantity": 25, "unit": "kits"}],
            "route_information": [],
            "weather_observations": {"status": "unknown", "conditions": None},
        },
    },
]

DEMO_ROAD_CLOSURES = [
    {
        "origin": "Northbank",
        "destination": "Riverside Ward",
        "details": "SIMULATED DEMO closure: low bridge reported submerged.",
        "source": "Demo-only operations note",
    }
]
