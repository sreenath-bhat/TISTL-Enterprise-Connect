import re
from collections import defaultdict
from datetime import date

from fastapi import APIRouter, Depends, Query

from core import current_member, db, get_org, r2, tenant
from logic import fail

router = APIRouter(prefix="/api")
POSTED = ["posted", "partially_paid", "paid"]
GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$")
B2CL_LIMIT = 100000
STATE_CODES = {"Jammu and Kashmir": "01", "Himachal Pradesh": "02", "Punjab": "03", "Chandigarh": "04", "Uttarakhand": "05", "Haryana": "06", "Delhi": "07",
               "Rajasthan": "08", "Uttar Pradesh": "09", "Bihar": "10", "Sikkim": "11", "Arunachal Pradesh": "12", "Nagaland": "13", "Manipur": "14",
               "Mizoram": "15", "Tripura": "16", "Meghalaya": "17", "Assam": "18", "West Bengal": "19", "Jharkhand": "20", "Odisha": "21",
               "Chhattisgarh": "22", "Madhya Pradesh": "23", "Gujarat": "24", "Dadra and Nagar Haveli and Daman and Diu": "26", "Maharashtra": "27",
               "Karnataka": "29", "Goa": "30", "Lakshadweep": "31", "Kerala": "32", "Tamil Nadu": "33", "Puducherry": "34",
               "Andaman and Nicobar Islands": "35", "Telangana": "36", "Andhra Pradesh": "37", "Ladakh": "38"}


def _span(period: str):
    if not re.fullmatch(r"\d{4}-\d{2}", period or ""):
        fail(422, "Period must be YYYY-MM")
    y, m = int(period[:4]), int(period[5:])
    if not 1 <= m <= 12:
        fail(422, "Period must be YYYY-MM")
    start = date(y, m, 1)
    end = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
    return start.isoformat(), end.isoformat(), f"{m:02d}{y}"


def _dt(s: str) -> str:
    return f"{s[8:10]}-{s[5:7]}-{s[:4]}"


def _itm(lines):
    by = defaultdict(lambda: {"txval": 0.0, "iamt": 0.0, "camt": 0.0, "samt": 0.0})
    for l in lines:
        b = by[float(l.get("gst_rate") or 0)]
        b["txval"] += l.get("taxable", 0); b["iamt"] += l.get("igst", 0); b["camt"] += l.get("cgst", 0); b["samt"] += l.get("sgst", 0)
    return [{"num": i + 1, "itm_det": {"rt": rt, **{k: r2(v) for k, v in b.items()}, "csamt": 0}} for i, (rt, b) in enumerate(sorted(by.items()))]


def _tot(rows):
    out = {"txval": 0.0, "iamt": 0.0, "camt": 0.0, "samt": 0.0}
    for r in rows:
        for k in out:
            out[k] += r.get(k, 0)
    return {k: r2(v) for k, v in out.items()} | {"csamt": 0}


async def _sales(start, end):
    invs = await db.invoices.find({"tenant_id": tenant(), "status": {"$in": POSTED}, "date": {"$gte": start, "$lt": end}}, {"_id": 0}).sort("number", 1).to_list(5000)
    accts = {a["id"]: a for a in await db.accounts.find({"tenant_id": tenant(), "id": {"$in": list({i["account_id"] for i in invs} | set())}},
                                                         {"_id": 0, "id": 1, "gstin": 1, "name": 1}).to_list(5000)}
    cns = [c for c in await db.credit_notes.find({"tenant_id": tenant(), "status": "posted"}, {"_id": 0}).to_list(5000)
           if start <= (c.get("posted_at") or c["created_at"])[:10] < end]
    return invs, accts, cns


async def build_gstr1(period: str):
    start, end, fp = _span(period)
    org = await get_org()
    home = STATE_CODES.get(org.get("state", "Karnataka"), "29")
    invs, accts, cns = await _sales(start, end)
    b2b, b2cl, b2cs, hsn, warnings = defaultdict(list), defaultdict(list), defaultdict(lambda: defaultdict(float)), {}, []
    for inv in invs:
        gstin = (accts.get(inv["account_id"], {}).get("gstin") or "").strip().upper()
        pos = STATE_CODES.get(inv.get("place_of_supply"), home)
        if gstin and not GSTIN_RE.match(gstin):
            warnings.append(f"{inv['number']}: customer GSTIN {gstin} looks invalid — reported as B2C")
            gstin = ""
        entry = {"inum": inv["number"], "idt": _dt(inv["date"]), "val": r2(inv["total"]), "pos": pos, "rchrg": "N", "itms": _itm(inv["lines"])}
        if gstin:
            b2b[gstin].append({**entry, "inv_typ": "R"})
        elif inv.get("supply_type") == "inter" and inv["total"] > B2CL_LIMIT:
            b2cl[pos].append(entry)
        else:
            for l in inv["lines"]:
                k = b2cs[("INTER" if inv.get("supply_type") == "inter" else "INTRA", pos, float(l.get("gst_rate") or 0))]
                k["txval"] += l.get("taxable", 0); k["iamt"] += l.get("igst", 0); k["camt"] += l.get("cgst", 0); k["samt"] += l.get("sgst", 0)
        for l in inv["lines"]:
            code = (l.get("hsn") or "").strip()
            if not code:
                warnings.append(f"{inv['number']}: line '{l.get('description') or l.get('sku') or ''}' has no HSN/SAC code")
                code = "NA"
            h = hsn.setdefault((code, float(l.get("gst_rate") or 0)), {"qty": 0.0, "val": 0.0, "txval": 0.0, "iamt": 0.0, "camt": 0.0, "samt": 0.0, "desc": l.get("description", "")[:30]})
            h["qty"] += l.get("qty", 0); h["val"] += l.get("amount", 0); h["txval"] += l.get("taxable", 0)
            h["iamt"] += l.get("igst", 0); h["camt"] += l.get("cgst", 0); h["samt"] += l.get("sgst", 0)
    cdnr, cdn_unreg = defaultdict(list), []
    inv_by_id = {i["id"]: i for i in await db.invoices.find({"tenant_id": tenant(), "id": {"$in": [c["invoice_id"] for c in cns]}}, {"_id": 0, "id": 1, "supply_type": 1,
                                                                                                                                       "place_of_supply": 1, "account_id": 1}).to_list(5000)}
    for c in cns:
        inv = inv_by_id.get(c["invoice_id"], {})
        inter = inv.get("supply_type") == "inter"
        tax = c.get("tax_amount", 0)
        det = {"rt": c.get("gst_rate", 0), "txval": r2(c["taxable_amount"]), "iamt": r2(tax) if inter else 0, "camt": 0 if inter else r2(tax / 2),
               "samt": 0 if inter else r2(tax - r2(tax / 2)), "csamt": 0}
        acct = (await db.accounts.find_one({"tenant_id": tenant(), "id": c.get("account_id")}, {"_id": 0, "gstin": 1})) or {}
        note = {"ntty": "C", "nt_num": c["number"], "nt_dt": _dt((c.get("posted_at") or c["created_at"])[:10]), "val": r2(c["total"]),
                "pos": STATE_CODES.get(inv.get("place_of_supply"), home), "rchrg": "N", "inv_typ": "R", "itms": [{"num": 1, "itm_det": det}]}
        if GSTIN_RE.match((acct.get("gstin") or "").upper()):
            cdnr[acct["gstin"].upper()].append(note)
        else:
            cdn_unreg.append({**note, "typ": "B2CS"})
    nums = [i["number"] for i in invs]
    data = {
        "gstin": org.get("gstin", ""), "fp": fp,
        "b2b": [{"ctin": k, "inv": v} for k, v in sorted(b2b.items())],
        "b2cl": [{"pos": k, "inv": v} for k, v in sorted(b2cl.items())],
        "b2cs": [{"sply_ty": k[0], "pos": k[1], "typ": "OE", "rt": k[2], **{x: r2(y) for x, y in v.items()}, "csamt": 0} for k, v in sorted(b2cs.items())],
        "cdnr": [{"ctin": k, "nt": v} for k, v in sorted(cdnr.items())],
        "cdnur": cdn_unreg,
        "hsn": {"data": [{"num": i + 1, "hsn_sc": k[0], "desc": v.pop("desc"), "uqc": "NOS", "rt": k[1], **{x: r2(y) for x, y in v.items()}, "csamt": 0}
                         for i, (k, v) in enumerate(sorted(hsn.items()))]},
        "doc_issue": {"doc_det": [{"doc_num": 1, "docs": [{"num": 1, "from": nums[0], "to": nums[-1], "totnum": len(nums), "cancel": 0, "net_issue": len(nums)}]}] if nums else []},
    }
    sections = {
        "b2b": {"label": "4A · B2B invoices (registered customers)", "count": sum(len(v) for v in b2b.values()), **_tot(d["itm_det"] for v in b2b.values() for e in v for d in e["itms"])},
        "b2cl": {"label": "5 · B2C large (inter-state above ₹1 lakh)", "count": sum(len(v) for v in b2cl.values()), **_tot(d["itm_det"] for v in b2cl.values() for e in v for d in e["itms"])},
        "b2cs": {"label": "7 · B2C small (others)", "count": len(data["b2cs"]), **_tot(data["b2cs"])},
        "cdnr": {"label": "9B · Credit notes (registered)", "count": sum(len(v) for v in cdnr.values()), **_tot(n["itms"][0]["itm_det"] for v in cdnr.values() for n in v)},
        "cdnur": {"label": "9B · Credit notes (unregistered)", "count": len(cdn_unreg), **_tot(n["itms"][0]["itm_det"] for n in cdn_unreg)},
        "hsn": {"label": "12 · HSN/SAC summary", "count": len(data["hsn"]["data"]), **_tot(data["hsn"]["data"])},
    }
    return {"form": "gstr1", "period": period, "gstin": org.get("gstin", ""), "invoices": len(invs), "sections": sections, "warnings": sorted(set(warnings)), "json": data}


def _setoff(out: dict, itc: dict):
    out, itc = {k: out[k] for k in ("iamt", "camt", "samt")}, {k: itc[k] for k in ("iamt", "camt", "samt")}
    order = {"iamt": ["iamt", "camt", "samt"], "camt": ["camt", "iamt"], "samt": ["samt", "iamt"]}
    for credit in ("iamt", "camt", "samt"):
        for head in order[credit]:
            use = min(itc[credit], out[head])
            itc[credit] -= use
            out[head] -= use
    return {k: r2(v) for k, v in out.items()}, {k: r2(v) for k, v in itc.items()}


async def build_gstr3b(period: str):
    start, end, fp = _span(period)
    org = await get_org()
    home = STATE_CODES.get(org.get("state", "Karnataka"), "29")
    invs, accts, cns = await _sales(start, end)
    taxable, nil, inter_unreg = [], 0.0, defaultdict(lambda: {"txval": 0.0, "iamt": 0.0})
    for inv in invs:
        for l in inv["lines"]:
            if float(l.get("gst_rate") or 0) == 0:
                nil += l.get("taxable", 0)
            else:
                taxable.append({"txval": l["taxable"], "iamt": l.get("igst", 0), "camt": l.get("cgst", 0), "samt": l.get("sgst", 0)})
        if inv.get("supply_type") == "inter" and not (accts.get(inv["account_id"], {}).get("gstin")):
            p = inter_unreg[STATE_CODES.get(inv.get("place_of_supply"), home)]
            p["txval"] += inv["subtotal"]; p["iamt"] += inv.get("igst", 0)
    for c in cns:
        inv = await db.invoices.find_one({"tenant_id": tenant(), "id": c["invoice_id"]}, {"_id": 0, "supply_type": 1}) or {}
        tax = c.get("tax_amount", 0)
        inter = inv.get("supply_type") == "inter"
        taxable.append({"txval": -c["taxable_amount"], "iamt": -tax if inter else 0, "camt": 0 if inter else -r2(tax / 2), "samt": 0 if inter else -(tax - r2(tax / 2))})
    osup = _tot(taxable)
    bills = await db.bills.find({"tenant_id": tenant(), "status": {"$in": POSTED}, "date": {"$gte": start, "$lt": end}}, {"_id": 0}).to_list(5000)
    vend = {v["id"]: v for v in await db.vendors.find({"tenant_id": tenant(), "id": {"$in": [b["vendor_id"] for b in bills]}}, {"_id": 0, "id": 1, "gstin": 1}).to_list(5000)}
    elig, inelig, warnings = [], [], []
    for b in bills:
        row = {"iamt": b.get("igst", 0), "camt": b.get("cgst", 0), "samt": b.get("sgst", 0)}
        if GSTIN_RE.match((vend.get(b["vendor_id"], {}).get("gstin") or "").upper()):
            elig.append(row)
        elif b.get("tax_total"):
            inelig.append(row)
            warnings.append(f"{b['number']}: vendor has no valid GSTIN — GST ₹{b['tax_total']:,.2f} not claimed as input credit")
    itc = _tot(elig)
    payable, carry = _setoff(osup, itc)
    zero = {"txval": 0, "iamt": 0, "camt": 0, "samt": 0, "csamt": 0}
    data = {
        "gstin": org.get("gstin", ""), "ret_period": fp,
        "sup_details": {"osup_det": osup, "osup_zero": zero, "osup_nil_exmp": {**zero, "txval": r2(nil)}, "isup_rev": zero, "osup_nongst": {**zero}},
        "inter_sup": {"unreg_details": [{"pos": k, "txval": r2(v["txval"]), "iamt": r2(v["iamt"])} for k, v in sorted(inter_unreg.items())], "comp_details": [], "uin_details": []},
        "itc_elg": {"itc_avl": [{"ty": t, **(itc if t == "OTH" else zero)} for t in ("IMPG", "IMPS", "ISRC", "ISD", "OTH")],
                    "itc_rev": [{"ty": "RUL", **zero}, {"ty": "OTH", **zero}], "itc_net": itc, "itc_inelg": [{"ty": "RUL", **zero}, {"ty": "OTH", **_tot(inelig)}]},
    }
    return {"form": "gstr3b", "period": period, "gstin": org.get("gstin", ""), "invoices": len(invs), "bills": len(bills), "credit_notes": len(cns),
            "outward": osup, "nil_rated": r2(nil), "itc": itc, "itc_ineligible": _tot(inelig), "cash_payable": payable,
            "cash_total": r2(sum(payable.values())), "itc_carry_forward": carry, "warnings": warnings, "json": data}


@router.get("/compliance/gst-returns/{form}")
async def gst_return(form: str, period: str = Query(...), member: dict = Depends(current_member)):
    if member["role"] not in {"admin", "finance"} or "finance" not in member["plan_modules"]:
        fail(403, "Only admin and finance can prepare GST returns")
    if form not in {"gstr1", "gstr3b"}:
        fail(404, "Unknown return")
    return await (build_gstr1 if form == "gstr1" else build_gstr3b)(period)
