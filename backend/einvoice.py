import re
from datetime import datetime

from fastapi import APIRouter, Depends

from core import audit, current_member, db, get_org, now, r2, tenant, today
from gst_returns import GSTIN_RE, STATE_CODES
from logic import fail, get_doc, save

router = APIRouter(prefix="/api")
IRN_RE = re.compile(r"^[0-9a-f]{64}$")
EWB_RE = re.compile(r"^[0-9]{12}$")
VEH_RE = re.compile(r"^[A-Z]{2}[0-9]{1,2}[A-Z]{0,3}[0-9]{4}$")
DEFAULT = {"einvoice_enabled": False, "eway_enabled": False, "eway_threshold": 50000}
BILLED = {"posted", "partially_paid", "paid"}


async def settings():
    return {**DEFAULT, **((await get_org()).get("einvoice") or {})}


def _fin(member, write=False):
    if member["role"] not in {"admin", "finance"} or "finance" not in member["plan_modules"]:
        fail(403, "Only admin and finance can manage e-invoicing")
    if write and member["read_only"]:
        fail(403, "Your subscription has expired. The workspace is read-only until the plan is renewed.")


@router.get("/einvoice/settings")
async def get_settings(member: dict = Depends(current_member)):
    return await settings()


@router.put("/einvoice/settings")
async def put_settings(body: dict, member: dict = Depends(current_member)):
    if member["role"] != "admin" or member["read_only"]:
        fail(403, "Only an admin can change e-invoicing settings")
    s = await settings()
    for k in ("einvoice_enabled", "eway_enabled"):
        if k in body:
            s[k] = bool(body[k])
    if "eway_threshold" in body:
        try:
            s["eway_threshold"] = max(0, float(body["eway_threshold"] or 0))
        except (TypeError, ValueError):
            fail(422, "Threshold must be a number")
    await db.organizations.update_one({"tenant_id": tenant()}, {"$set": {"einvoice": s}})
    await audit(member, "einvoice_settings", "organizations", tenant(), f"irn={s['einvoice_enabled']} ewb={s['eway_enabled']}")
    return s


def _pin(text):
    m = re.search(r"\b([1-9][0-9]{5})\b", text or "")
    return int(m.group(1)) if m else 0


@router.get("/invoices/{iid}/einvoice-json")
async def einvoice_json(iid: str, member: dict = Depends(current_member)):
    _fin(member)
    if not (await settings())["einvoice_enabled"]:
        fail(409, "E-invoicing is switched off in Settings")
    inv = await get_doc("invoices", iid)
    if inv["status"] not in BILLED:
        fail(409, "Post the invoice before preparing the e-invoice")
    org = await get_org()
    acct = await get_doc("accounts", inv["account_id"])
    gstin = (acct.get("gstin") or "").upper()
    if not GSTIN_RE.match(gstin):
        fail(422, "E-invoices are only for B2B invoices — the customer has no valid GSTIN")
    pos = STATE_CODES.get(inv.get("place_of_supply"), gstin[:2])
    items = []
    for n, l in enumerate(inv["lines"], 1):
        hsn = (l.get("hsn") or "").strip()
        if not hsn:
            fail(422, f"Line {n} has no HSN/SAC code")
        items.append({"SlNo": str(n), "PrdDesc": (l.get("description") or l.get("sku") or "Item")[:300], "IsServc": "Y" if hsn.startswith("99") else "N", "HsnCd": hsn,
                      "Qty": l.get("qty", 0), "Unit": "NOS" if not hsn.startswith("99") else "OTH", "UnitPrice": r2(l.get("rate", 0)), "TotAmt": r2(l.get("qty", 0) * l.get("rate", 0)),
                      "Discount": r2(l.get("qty", 0) * l.get("rate", 0) - l.get("taxable", 0)), "AssAmt": r2(l.get("taxable", 0)), "GstRt": l.get("gst_rate", 0),
                      "IgstAmt": r2(l.get("igst", 0)), "CgstAmt": r2(l.get("cgst", 0)), "SgstAmt": r2(l.get("sgst", 0)), "TotItemVal": r2(l.get("amount", 0))})
    data = {
        "Version": "1.1",
        "TranDtls": {"TaxSch": "GST", "SupTyp": "B2B", "RegRev": "N", "IgstOnIntra": "N"},
        "DocDtls": {"Typ": "INV", "No": inv["number"], "Dt": f"{inv['date'][8:10]}/{inv['date'][5:7]}/{inv['date'][:4]}"},
        "SellerDtls": {"Gstin": org.get("gstin", ""), "LglNm": org.get("legal_name") or org.get("name", ""), "Addr1": (org.get("address") or "")[:100],
                       "Loc": org.get("city", ""), "Pin": _pin(org.get("address")), "Stcd": STATE_CODES.get(org.get("state", ""), "")},
        "BuyerDtls": {"Gstin": gstin, "LglNm": acct.get("legal_name") or acct["name"], "Pos": pos, "Addr1": (acct.get("address") or acct.get("city") or "")[:100],
                      "Loc": acct.get("city", ""), "Pin": _pin(acct.get("address") or acct.get("pincode", "")), "Stcd": gstin[:2]},
        "ItemList": items,
        "ValDtls": {"AssVal": r2(inv["subtotal"]), "CgstVal": r2(inv.get("cgst", 0)), "SgstVal": r2(inv.get("sgst", 0)), "IgstVal": r2(inv.get("igst", 0)),
                    "TotInvVal": r2(inv["total"])},
    }
    warn = [w for w, bad in (("Seller PIN code missing in company address", not data["SellerDtls"]["Pin"]),
                             ("Buyer PIN code missing in customer address", not data["BuyerDtls"]["Pin"])) if bad]
    return {"json": data, "warnings": warn, "filename": f"EINV_{inv['number']}.json"}


@router.put("/invoices/{iid}/einvoice")
async def set_irn(iid: str, body: dict, member: dict = Depends(current_member)):
    _fin(member, True)
    if not (await settings())["einvoice_enabled"]:
        fail(409, "E-invoicing is switched off in Settings")
    inv = await get_doc("invoices", iid)
    if inv["status"] not in BILLED:
        fail(409, "Only posted invoices can carry an IRN")
    if inv.get("irn") and not inv.get("irn_cancelled"):
        fail(409, "This invoice already has an IRN; cancel it first")
    irn = (body.get("irn") or "").strip().lower()
    ack = re.sub(r"\s", "", str(body.get("ack_no") or ""))
    ack_dt = (body.get("ack_date") or "").strip()
    if not IRN_RE.match(irn):
        fail(422, "IRN must be the 64-character code from the IRP")
    if not re.fullmatch(r"[0-9]{12,20}", ack):
        fail(422, "Acknowledgement number must be 12-20 digits")
    try:
        datetime.fromisoformat(ack_dt)
    except ValueError:
        fail(422, "Acknowledgement date is required (YYYY-MM-DD)")
    if await db.invoices.find_one({"tenant_id": tenant(), "irn": irn, "id": {"$ne": iid}}, {"_id": 1}):
        fail(409, "This IRN is already recorded on another invoice")
    qr = (body.get("signed_qr") or "").strip()[:4000]
    return await save("invoices", inv, member, "irn", {"irn": irn, "irn_ack_no": ack, "irn_ack_date": ack_dt, "irn_signed_qr": qr, "irn_cancelled": False,
                                                        "irn_recorded_at": now(), "irn_recorded_by": member.get("name", "")})


@router.post("/invoices/{iid}/einvoice/cancel")
async def cancel_irn(iid: str, body: dict, member: dict = Depends(current_member)):
    _fin(member, True)
    inv = await get_doc("invoices", iid)
    if not inv.get("irn") or inv.get("irn_cancelled"):
        fail(409, "No active IRN on this invoice")
    if not (body.get("reason") or "").strip():
        fail(422, "Reason is required")
    return await save("invoices", inv, member, "irn_cancel", {"irn_cancelled": True, "irn_cancel_reason": body["reason"].strip(), "irn_cancelled_at": now()})


@router.put("/invoices/{iid}/eway")
async def set_eway(iid: str, body: dict, member: dict = Depends(current_member)):
    _fin(member, True)
    if not (await settings())["eway_enabled"]:
        fail(409, "E-way bills are switched off in Settings")
    inv = await get_doc("invoices", iid)
    if inv["status"] not in BILLED:
        fail(409, "Only posted invoices can carry an e-way bill")
    no = re.sub(r"\s", "", str(body.get("ewb_no") or ""))
    veh = re.sub(r"[\s-]", "", str(body.get("vehicle_no") or "")).upper()
    if not EWB_RE.match(no):
        fail(422, "E-way bill number must be 12 digits")
    if veh and not VEH_RE.match(veh):
        fail(422, "Vehicle number looks invalid (e.g. KA01AB1234)")
    valid = (body.get("valid_until") or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", valid) or valid < inv["date"]:
        fail(422, "Valid-until date is required and must be on or after the invoice date")
    if await db.invoices.find_one({"tenant_id": tenant(), "ewb_no": no, "id": {"$ne": iid}}, {"_id": 1}):
        fail(409, "This e-way bill number is already recorded on another invoice")
    dist = int(body.get("distance_km") or 0)
    return await save("invoices", inv, member, "eway", {"ewb_no": no, "ewb_date": body.get("ewb_date") or today(), "ewb_valid_until": valid, "ewb_vehicle_no": veh,
                                                         "ewb_transporter": (body.get("transporter") or "").strip()[:100], "ewb_distance_km": max(0, dist)})
