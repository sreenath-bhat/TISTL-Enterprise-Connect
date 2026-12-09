from datetime import date, timedelta

from core import DEMO_TENANT, SYSTEM, db, new_id, now, set_tenant
from logic import ACTIONS, insert

PLANS = [("Basic", "CRM and GST invoicing for small teams", 1499, 14990, 5, ["crm", "finance"]),
         ("Advanced", "Adds inventory, projects and service desk", 3999, 39990, 25, ["crm", "finance", "inventory", "projects", "support"]),
         ("Premium", "Every module including HR & payroll", 7999, 79990, 100, ["crm", "finance", "inventory", "projects", "support", "hr"])]

EMPLOYEES = [("Sreenath Bhat", "sreenath.bhat@tistl.in", "Management", "Managing Director", None, 4800000),
             ("Admin Tester", "ec.admin+clerk_test@example.com", "Management", "Head of Operations", 0, 3000000),
             ("Hr Tester", "ec.hr+clerk_test@example.com", "Human Resources", "HR Manager", 1, 1800000),
             ("Sales Tester", "ec.sales+clerk_test@example.com", "Sales", "Sales Manager", 1, 2200000),
             ("Finance Tester", "ec.finance+clerk_test@example.com", "Finance", "Senior Accountant", 1, 1100000),
             ("Member Tester", "ec.member+clerk_test@example.com", "Engineering", "Software Engineer", 1, 900000),
             ("Ananya Rao", "ananya.rao@tistl.example", "Engineering", "Integration Consultant", 1, 1440000),
             ("Ravi Kumar", "ravi.kumar@tistl.example", "Support", "Support Executive", 1, 216000)]

POLICIES = [("Leave policy", "policy", "Casual leave 12 days, sick leave 12 days and earned leave 18 days per calendar year. Leave without pay is deducted from salary."),
            ("Code of conduct", "policy", "Act with integrity, protect customer data, and report conflicts of interest to HR."),
            ("Prevention of sexual harassment (POSH)", "policy", "Internal Committee: HR Manager (presiding), two senior employees and one external member. Complaints can be raised within 3 months."),
            ("New joiner onboarding", "training", "Day 1: IT setup and policies. Week 1: product walkthrough. Month 1: shadow a delivery project."),
            ("Expense approval workflow", "workflow", "Employee submits → Reporting manager approves → Finance verifies GST invoice → Payment in next cycle.")]


def d(n):
    return (date.today() - timedelta(days=n)).isoformat()


async def seed_platform():
    if not await db.plans.count_documents({}):
        for name, desc, pm, py, users, mods in PLANS:
            await db.plans.insert_one({"id": new_id(), "name": name, "description": desc, "price_monthly": pm, "price_yearly": py,
                                       "max_users": users, "modules": mods, "active": True, "created_at": now()})
    org = await db.organizations.find_one({"tenant_id": DEMO_TENANT}, {"_id": 0})
    if org and not org.get("subscription"):
        p = await db.plans.find_one({"name": "Premium"}, {"_id": 0})
        start = f"{date.today().year if date.today().month >= 4 else date.today().year - 1}-04-01"
        from platform_api import expiry_for
        sub = {"plan_id": p["id"], "plan_name": "Premium", "cycle": "yearly", "start_date": start, "expiry_date": expiry_for(start, "yearly"),
               "price": p["price_yearly"], "max_users": p["max_users"], "modules": p["modules"]}
        await db.organizations.update_one({"tenant_id": DEMO_TENANT}, {"$set": {"subscription": sub, "plan": "Premium", "seat_limit": p["max_users"]}})
    await db.users.update_many({"tenant_id": {"$exists": False}}, {"$set": {"tenant_id": DEMO_TENANT}})
    set_tenant(DEMO_TENANT)
    if await db.departments.count_documents({"tenant_id": DEMO_TENANT}):
        return
    await seed_hr()


async def seed_hr():
    m = SYSTEM
    depts = {n: await insert("departments", {"name": n}, m) for n in ["Management", "Human Resources", "Sales", "Finance", "Engineering", "Support"]}
    emps = []
    for i, (name, email, dept, title, mgr, ctc) in enumerate(EMPLOYEES):
        e = await insert("employees", {"name": name, "email": email, "department_id": depts[dept]["id"], "designation": title,
                                       "manager_id": emps[mgr]["id"] if mgr is not None else None, "ctc_annual": ctc,
                                       "date_of_joining": d(900 - i * 90), "pan": f"ABCPK{1234 + i}L", "uan": f"1001{567890 + i}",
                                       "bank_account": f"HDFC ****{4321 + i}", "phone": f"+91 98450 1{i:04d}", "employment_type": "full_time",
                                       "nominees": [{"name": "Spouse", "relation": "spouse", "share_pct": 100}], "family": []}, m)
        emps.append(e)
    await db.departments.update_one({"id": depts["Human Resources"]["id"]}, {"$set": {"head_id": emps[2]["id"], "head_name": emps[2]["name"]}})
    await db.departments.update_one({"id": depts["Engineering"]["id"]}, {"$set": {"head_id": emps[1]["id"], "head_name": emps[1]["name"]}})
    lv = await insert("leave_requests", {"employee_id": emps[6]["id"], "leave_type": "SL", "from_date": d(20), "to_date": d(19), "reason": "Fever"}, m)
    await ACTIONS[("leave_requests", "approve")](await db.leave_requests.find_one({"id": lv["id"]}, {"_id": 0}), {}, m)
    await insert("leave_requests", {"employee_id": emps[5]["id"], "leave_type": "CL", "from_date": d(-6), "to_date": d(-7), "reason": "Family function"}, m)
    for back in range(1, 4):
        for e in emps[1:8]:
            await insert("attendance", {"employee_id": e["id"], "date": d(back), "check_in": "09:3%d" % back, "check_out": "18:1%d" % back, "hours": 8.6, "mode": "office"}, m)
    await insert("appraisals", {"employee_id": emps[5]["id"], "cycle": "FY 2026-27 H1", "goals": "Ship HMS integration; reduce bug backlog by 30%"}, m)
    for title, cat, body in POLICIES:
        await insert("hr_documents", {"title": title, "category": cat, "body": body}, m)
    last = date.today().replace(day=1) - timedelta(days=1)
    run = await insert("payroll_runs", {"month": last.strftime("%Y-%m")}, m)
    await ACTIONS[("payroll_runs", "finalize")](await db.payroll_runs.find_one({"id": run["id"]}, {"_id": 0}), {}, m)
