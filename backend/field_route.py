import asyncio
import math
import re
from datetime import datetime, timedelta

import httpx
from fastapi import APIRouter, Depends, Query

from core import current_member, db, get_org, now, tenant
from logic import fail

router = APIRouter(prefix="/api")
UA = {"User-Agent": "EnterpriseConnect/1.0 (field-service route planner)"}
CITY_KMH = 22
ROAD_FACTOR = 1.35
_geo_lock = asyncio.Lock()


def _norm(addr: str) -> str:
    return re.sub(r"\s+", " ", (addr or "").strip().lower())


async def geocode(addr: str):
    key = _norm(addr)
    if not key:
        return None
    hit = await db.geocache.find_one({"key": key}, {"_id": 0})
    if hit and (hit.get("point") or hit.get("at", "") > (datetime.now().astimezone() - timedelta(days=1)).isoformat()):
        return hit.get("point")
    async with _geo_lock:
        point = None
        parts = [x.strip() for x in addr.split(",") if x.strip()]
        pin = re.search(r"\b[1-9][0-9]{5}\b", addr)
        tries = [", ".join(parts[i:]) for i in range(min(3, len(parts)))] + ([f"{pin.group(0)}, India"] if pin else [])
        for q in tries[:4]:
            try:
                async with httpx.AsyncClient(timeout=8, headers=UA) as c:
                    r = await c.get("https://nominatim.openstreetmap.org/search", params={"q": q, "format": "json", "limit": 1, "countrycodes": "in"})
                rows = r.json() if r.status_code == 200 else []
            except (httpx.HTTPError, ValueError):
                return None
            await asyncio.sleep(1.05)
            if rows:
                point = {"lat": float(rows[0]["lat"]), "lng": float(rows[0]["lon"])}
                break
        await db.geocache.update_one({"key": key}, {"$set": {"key": key, "point": point, "at": now()}}, upsert=True)
        return point


def km(a, b):
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dp, dl = p2 - p1, math.radians(b["lng"] - a["lng"])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def best_order(depot, pts):
    left, order, cur = list(range(len(pts))), [], depot
    while left:
        nxt = min(left, key=lambda i: km(cur, pts[i])) if cur else left[0]
        order.append(nxt)
        left.remove(nxt)
        cur = pts[nxt]

    def cost(o):
        seq = ([depot] if depot else []) + [pts[i] for i in o]
        return sum(km(x, y) for x, y in zip(seq, seq[1:]))

    improved = True
    while improved:
        improved = False
        for i in range(len(order) - 1):
            for j in range(i + 1, len(order)):
                cand = order[:i] + order[i:j + 1][::-1] + order[j + 1:]
                if cost(cand) < cost(order) - 0.01:
                    order, improved = cand, True
    return order


async def legs(points):
    if len(points) < 2:
        return [], [], "estimate"
    coords = ";".join(f"{p['lng']:.6f},{p['lat']:.6f}" for p in points)
    try:
        async with httpx.AsyncClient(timeout=10, headers=UA) as c:
            r = await c.get(f"https://router.project-osrm.org/route/v1/driving/{coords}", params={"overview": "full", "geometries": "geojson"})
        data = r.json()
        if data.get("code") == "Ok":
            route = data["routes"][0]
            return ([{"km": round(l["distance"] / 1000, 1), "minutes": max(1, round(l["duration"] / 60))} for l in route["legs"]],
                    [[y, x] for x, y in route["geometry"]["coordinates"]], "road")
    except (httpx.HTTPError, ValueError, KeyError, IndexError):
        pass
    out = []
    for a, b in zip(points, points[1:]):
        d = km(a, b) * ROAD_FACTOR
        out.append({"km": round(d, 1), "minutes": max(1, round(d / CITY_KMH * 60))})
    return out, [[p["lat"], p["lng"]] for p in points], "estimate"


async def _point(v):
    if v.get("site_lat") not in (None, "") and v.get("site_lng") not in (None, ""):
        return {"lat": float(v["site_lat"]), "lng": float(v["site_lng"])}
    return await geocode(v.get("site_address") or "")


@router.get("/field/day-route")
async def day_route(date: str = Query(...), technician_id: str = "", order: str = "scheduled", onsite: int = 60, start: str = "09:00",
                    member: dict = Depends(current_member)):
    if "support" not in member["plan_modules"]:
        fail(403, "Field service is not part of your subscription plan")
    dispatcher = member["role"] in {"admin", "support", "operations"}
    tech = technician_id or member["user_id"]
    if tech != member["user_id"] and not dispatcher:
        fail(403, "You can only see your own route")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) or not re.fullmatch(r"\d{2}:\d{2}", start):
        fail(422, "Use date YYYY-MM-DD and start HH:MM")
    onsite = max(10, min(int(onsite), 480))
    visits = await db.service_visits.find({"tenant_id": tenant(), "technician_id": tech, "scheduled_at": {"$regex": f"^{date}"},
                                           "status": {"$in": ["scheduled", "in_progress", "completed", "invoiced"]}}, {"_id": 0}).sort("scheduled_at", 1).to_list(40)
    org = await get_org()
    depot = await geocode(org.get("address") or "") if org.get("address") else None
    placed, unplaced = [], []
    for v in visits:
        p = await _point(v)
        (placed if p else unplaced).append((v, p))
    pts = [p for _, p in placed]
    idx = best_order(depot, pts) if order == "best" else list(range(len(pts)))
    seq = [placed[i] for i in idx]
    path = ([depot] if depot else []) + [p for _, p in seq]
    leg_list, line, source = await legs(path)
    if not depot:
        leg_list = [None] + leg_list
    clock = datetime.fromisoformat(f"{date}T{start}")
    stops = []
    for n, ((v, p), lg) in enumerate(zip(seq, leg_list or [None] * len(seq))):
        clock += timedelta(minutes=lg["minutes"] if lg else 0)
        sched = datetime.fromisoformat(v["scheduled_at"][:16]) if len(v["scheduled_at"]) >= 16 else None
        arrive = clock
        if sched and arrive < sched and order != "best":
            clock = arrive = sched
        stops.append({"seq": n + 1, "id": v["id"], "number": v["number"], "account_name": v.get("account_name", ""), "site_address": v.get("site_address", ""),
                      "problem": v.get("problem", ""), "status": v["status"], "scheduled_at": v["scheduled_at"], "lat": p["lat"], "lng": p["lng"],
                      "leg_km": lg["km"] if lg else 0, "leg_minutes": lg["minutes"] if lg else 0, "eta": arrive.strftime("%H:%M"),
                      "late_minutes": max(0, round((arrive - sched).total_seconds() / 60)) if sched else 0})
        clock = max(clock, arrive) + timedelta(minutes=onsite)
    techs = []
    if dispatcher:
        ids = await db.service_visits.distinct("technician_id", {"tenant_id": tenant(), "scheduled_at": {"$regex": f"^{date}"}})
        techs = [{"user_id": u["user_id"], "name": u.get("name") or u.get("email")} for u in
                 await db.users.find({"tenant_id": tenant(), "user_id": {"$in": ids}}, {"_id": 0, "user_id": 1, "name": 1, "email": 1}).to_list(200)]
    return {"date": date, "technician_id": tech, "technicians": techs, "depot": depot, "depot_label": org.get("address", ""), "stops": stops,
            "unplaced": [{"id": v["id"], "number": v["number"], "site_address": v.get("site_address", "")} for v, _ in unplaced],
            "line": line, "source": source, "total_km": round(sum(l["km"] for l in leg_list if l), 1),
            "drive_minutes": sum(l["minutes"] for l in leg_list if l), "finish": clock.strftime("%H:%M") if stops else None, "onsite_minutes": onsite}
