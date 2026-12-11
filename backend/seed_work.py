from datetime import date, timedelta

from core import DEMO_TENANT, SYSTEM, db, set_tenant
from logic import insert


def d(offset: int) -> str:
    return (date.today() + timedelta(days=offset)).isoformat()


async def seed_work():
    set_tenant(DEMO_TENANT)
    if await db.cost_centres.count_documents({"tenant_id": DEMO_TENANT}):
        return
    m = SYSTEM
    for code, name in [("CC-HQ", "Head Office"), ("CC-SAL", "Sales South"), ("CC-ENG", "Engineering Delivery"), ("CC-SUP", "Customer Support")]:
        await insert("cost_centres", {"code": code, "name": name}, m)
    for code, name, city, state in [("BLR", "Bengaluru HQ", "Bengaluru", "Karnataka"), ("MUM", "Mumbai Branch", "Mumbai", "Maharashtra"), ("CHN", "Chennai Office", "Chennai", "Tamil Nadu")]:
        await insert("locations", {"code": code, "name": name, "city": city, "state": state}, m)
    for code, name in [("NOS", "Numbers"), ("HRS", "Hours"), ("KG", "Kilograms"), ("MTR", "Metres"), ("LIC", "Licences")]:
        await insert("units", {"code": code, "name": name}, m)
    for code, rate, hsn, desc in [("GST0", 0, "", "Exempt"), ("GST5", 5, "", "GST 5%"), ("GST12", 12, "", "GST 12%"), ("GST18", 18, "998314", "IT services 18%"), ("GST28", 28, "", "GST 28%")]:
        await insert("tax_codes", {"code": code, "rate": rate, "hsn_sac": hsn, "description": desc}, m)
    await insert("approval_rules", {"name": "Large POs: finance then director", "entity": "purchase_orders", "min_amount": 500000, "levels": ["finance", "admin"],
                                    "escalate_after_hours": 48}, m)
    await insert("approval_rules", {"name": "Expense claims above ₹10,000", "entity": "expense_claims", "min_amount": 10000, "levels": ["finance", "admin"],
                                    "escalate_after_hours": 24}, m)
    for title, prio, due, rec, team in [("Prepare Q3 board deck", "high", d(3), "none", "management"), ("Renew ISO 27001 surveillance audit", "medium", d(20), "none", "compliance"),
                                        ("Weekly cash-flow review", "medium", d(2), "weekly", "finance"), ("Update vendor KYC records", "low", d(-2), "none", "procurement")]:
        await insert("tasks", {"title": title, "priority": prio, "due_date": due, "recurrence": rec, "team": team,
                               "checklist": [{"text": "Collect inputs", "done": True}, {"text": "Draft", "done": False}, {"text": "Review", "done": False}]}, m)
    dept = await db.departments.find_one({"tenant_id": DEMO_TENANT, "name": "Engineering"}, {"_id": 0})
    req = await insert("job_requisitions", {"title": "Senior Full-stack Engineer", "positions": 2, "budget_ctc": 2400000, "location": "Bengaluru",
                                            "department_id": (dept or {}).get("id"), "justification": "New HMS integration programme"}, m)
    await db.job_requisitions.update_one({"id": req["id"]}, {"$set": {"status": "approved"}})
    for name, email, stage in [("Rohit Menon", "rohit.menon@example.in", "interview"), ("Sneha Kulkarni", "sneha.k@example.in", "screening"), ("Arjun Pillai", "arjun.p@example.in", "applied")]:
        c = await insert("candidates", {"name": name, "email": email, "requisition_id": req["id"], "source": "job_portal"}, m)
        await db.candidates.update_one({"id": c["id"]}, {"$set": {"status": stage}})
    emps = await db.employees.find({"tenant_id": DEMO_TENANT}, {"_id": 0}).limit(3).to_list(3)
    for i, (name, cat, cost, days) in enumerate([("Dell Latitude 5440", "laptop", 92000, 400), ("MacBook Air M3", "laptop", 124900, 120), ("Ergonomic chair", "furniture", 18500, 700)]):
        a = await insert("assets", {"name": name, "category": cat, "purchase_cost": cost, "purchase_date": d(-days), "useful_life_years": 3 if cat == "laptop" else 5,
                                    "serial_no": f"SN-DEMO-{i + 1:03d}", "warranty_until": d(365 - days), "location": "Bengaluru HQ"}, m)
        if i < len(emps) and i < 2:
            e = emps[i]
            await db.assets.update_one({"id": a["id"]}, {"$set": {"status": "allocated", "custodian_id": e["id"], "custodian_name": e["name"], "custodian_email": e["email"],
                                                                  "movements": [{"kind": "allocated", "by": "System", "custodian": e["name"], "note": "", "at": d(-days + 2)}]}})
    acc = await db.accounts.find_one({"tenant_id": DEMO_TENANT}, {"_id": 0})
    if acc:
        ct = await insert("contracts", {"title": "Annual maintenance & support", "party_type": "customer", "account_id": acc["id"], "start_date": d(-340),
                                        "end_date": d(25), "value": 1800000, "billing_frequency": "quarterly", "notice_days": 45, "auto_renew": False,
                                        "obligations": "99.5% uptime, 4-hour P1 response"}, m)
        await db.contracts.update_one({"id": ct["id"]}, {"$set": {"status": "active"}})


async def seed_field_vendor():
    set_tenant(DEMO_TENANT)
    if await db.service_visits.count_documents({"tenant_id": DEMO_TENANT}):
        return
    m = SYSTEM
    acc = await db.accounts.find_one({"tenant_id": DEMO_TENANT}, {"_id": 0})
    wh = await db.warehouses.find_one({"tenant_id": DEMO_TENANT, "code": "BLR-01"}, {"_id": 0})
    techs = await db.users.find({"tenant_id": DEMO_TENANT, "role": {"$in": ["operations", "member", "support"]}, "status": {"$ne": "revoked"}}, {"_id": 0}).to_list(10)
    for i, t in enumerate(techs[:3]):
        await insert("service_visits", {"account_id": acc["id"], "technician_id": t["user_id"], "scheduled_at": f"{d(i % 2)}T{10 + i:02d}:30",
                                        "problem": ["UPS not holding charge after power cut", "Annual preventive maintenance of server rack", "Network switch port failures"][i],
                                        "equipment": ["APC Smart-UPS 3kVA", "42U server rack", "Cisco 2960 switch"][i], "site_address": "Prestige Tech Park, Outer Ring Road, Bengaluru 560103",
                                        "contact_name": "Facility desk", "contact_phone": "+91 80 4000 1234", "warehouse_id": (wh or {}).get("id"),
                                        "labour_rate": 1200, "chargeable": i != 1, "priority": ["high", "medium", "high"][i]}, m)
    v = await insert("vendors", {"name": "Sai Facility Services", "legal_name": "Sai Facility Services Pvt Ltd", "vendor_type": "services", "category": "Facility management",
                                 "contact_person": "Ravi Shankar", "email": "accounts@saifacility.example", "phone": "+91 98450 12345", "address_line1": "12, 2nd Cross, HSR Layout",
                                 "city": "Bengaluru", "state": "Karnataka", "pincode": "560102", "gstin": "29AAJCS4455K1Z3", "payment_terms_days": 30,
                                 "bank_account_name": "Sai Facility Services Pvt Ltd", "bank_account_number": "50200012345678", "bank_ifsc": "HDFC0001234", "bank_name": "HDFC Bank"}, m)
    return v


async def seed_route_demo():
    set_tenant(DEMO_TENANT)
    if await db.service_visits.find_one({"tenant_id": DEMO_TENANT, "route_demo": True}, {"_id": 1}):
        return
    tech = await db.users.find_one({"tenant_id": DEMO_TENANT, "role": "operations", "status": {"$ne": "revoked"}}, {"_id": 0})
    acc = await db.accounts.find({"tenant_id": DEMO_TENANT}, {"_id": 0}).to_list(5)
    if not tech or not acc:
        return
    sites = [("Whitefield Main Road, Whitefield, Bengaluru 560066", "11:00", "Air-conditioner not cooling in server room"),
             ("Indiranagar 100 Feet Road, Bengaluru 560038", "09:30", "Printer fleet quarterly service"),
             ("Electronic City Phase 1, Bengaluru 560100", "15:30", "CCTV DVR not recording"),
             ("Koramangala 5th Block, Bengaluru 560095", "13:00", "Wi-Fi access point replacement")]
    for i, (addr, t, prob) in enumerate(sites):
        v = await insert("service_visits", {"account_id": acc[i % len(acc)]["id"], "technician_id": tech["user_id"], "scheduled_at": f"{d(0)}T{t}", "problem": prob,
                                            "site_address": addr, "contact_name": "Site admin", "contact_phone": "+91 80 4100 00%02d" % i, "labour_rate": 1000, "chargeable": True,
                                            "priority": "medium"}, SYSTEM)
        await db.service_visits.update_one({"id": v["id"]}, {"$set": {"route_demo": True}})


async def seed_facilities():
    set_tenant(DEMO_TENANT)
    if await db.resources.count_documents({"tenant_id": DEMO_TENANT}):
        return
    m = SYSTEM
    for name, typ, cap, appr in [("Board Room — 4th floor", "room", 12, False), ("Focus Room 2", "room", 4, False), ("Hot desk D-14", "desk", 1, False),
                                 ("Innova Crysta KA01AB4521", "vehicle", 6, True), ("Projector kit", "equipment", 1, False)]:
        await insert("resources", {"name": name, "resource_type": typ, "capacity": cap, "requires_approval": appr}, m)
    eq = await insert("equipment", {"name": "DG set 125 kVA", "category": "Power", "serial_no": "KOEL-125-77812", "location_text": "Basement utility"}, m)
    await insert("equipment", {"name": "Passenger lift A", "category": "Lifts", "serial_no": "OTIS-GEN2-4411"}, m)
    await insert("maintenance_plans", {"equipment_id": eq["id"], "title": "Monthly DG set preventive maintenance", "frequency_days": 30, "next_due": d(2), "priority": "medium",
                                       "checklist": "Check coolant and oil level\nBattery voltage above 12.4 V\nRun on load for 15 minutes\nInspect exhaust and earthing"}, m)
    await insert("vehicles", {"registration_no": "KA01AB4521", "vehicle_type": "car", "make_model": "Toyota Innova Crysta", "fuel_type": "diesel", "seating": 7,
                              "odometer_km": 48210, "insurance_until": d(12), "puc_until": d(90), "fitness_until": d(400)}, m)
    await insert("vehicles", {"registration_no": "KA51MN7788", "vehicle_type": "van", "make_model": "Maruti Eeco Cargo", "fuel_type": "cng", "seating": 2,
                              "odometer_km": 23050, "insurance_until": d(200), "puc_until": d(45)}, m)
