import secrets
import sys

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.shared import Pt, RGBColor

A, B = "8c5ecf1 (checkpoints dc908ac, bc0e48d)", "b25d951 + final Release B commit after it"
ROWS = [
    # (id, requirement, status, commit, UI path, API / action, tests & evidence, limitations)
    ("REC-01", "Visitor self-registration: kiosk, QR poster, host invite link", "Done", A, "/reception/kiosk · /visit/<site> · /visit/invite/<token>",
     "POST /api/public/reception/{site}/register · send_invite action", "it16: policy none→approved, all/walk_ins→pending; invite single-use (404 on reuse); old poster token 404 after rotate", "Host search shows names + department to anyone holding the poster link"),
    ("REC-02", "Selfie capture, preview, retake; camera-failure path", "Done", A, "Registration camera step (selfie-*)", "POST /photo/{reg} · /photo/{reg}/skip",
     "Retake soft-deletes old file; GIF/>5 MB → 422; skip needs reason; photo locked after check-in (409); UI tested with file fallback", "Camera needs HTTPS or kiosk camera permission"),
    ("REC-03", "Host approval per site policy; pre-registered skip", "Done", A, "Reception settings (rs-*)", "verify blocked 409 while pending_approval",
     "Policy none/walk_ins auto-approve staff pre-registrations; 'all' keeps pending (it17)", "—"),
    ("REC-04", "Reception verification & check-in", "Done", A, "/app/reception lanes + verify form", "verify_checkin",
     "Photo match or visual ID + reason required (422); 2 simultaneous check-ins → [200, 409]; no gaps in VP numbers", "No facial recognition (needs separate approval)"),
    ("REC-05", "Printable photo pass with QR (badge CR80 / thermal / A4)", "Done", A, "/print/visitor-pass/<id>", "POST /api/reception/visitors/{id}/print · GET /pass",
     "Pass carries no ID number/phone/address; IST times correct in UTC browser (it17)", "Print quality depends on printer driver"),
    ("REC-06", "Audited reprints", "Done", A, "pass-reprint-reason, pass-print-log", "print (reprint needs reason)",
     "Reprint without reason 422; print_log keeps who/when/why/template; no lost entries under parallel reprints", "—"),
    ("REC-07", "Expiry, overstay and checkout", "Done", A, "/verify/visit/<qr>", "GET /api/public/visitor-pass/{qr} · check_out · daily cron",
     "QR invalid after checkout; overdue → expired (overstayed); checkout still allowed", "Expiry sweep runs with the daily job"),
    ("REC-08", "Kiosk clears on completion / idle timeout", "Done", A, "/reception/kiosk", "kiosk_timeout_seconds 30–600", "UI: 'Next visitor' and idle timeout reset the form (it16)", "—"),
    ("REC-09", "Restricted photo access; 90-day retention", "Done", A, "reception-photo", "GET /api/reception/visitors/{id}/photo · daily purge",
     "Host + admin/operations 200, others 403/404, each view audited; purge marks file deleted and clears photo", "—"),
    ("REC-10", "Visitor arrival alert to host (email + in-app)", "Done", B, "Header bell (alert-bell) · My inbox", "GET /api/alerts · POST /api/alerts/{id}/read",
     "Release B tests: alert created with pass number; other users get 404 on it; inbox clears on read; host_alert_email recorded (it18 UI pass)", "Email delivery subject to provider rate limit (429 seen in tests)"),
    ("INT-01", "Task dependency loops & calendar-month recurrence", "Done", A, "Tasks", "tasks create/update · complete",
     "A→B→A and 3-task loops 422; Jan 31→Feb 28→Mar 31; exactly one next occurrence under concurrency", "—"),
    ("INT-02", "Overnight attendance & missed check-outs", "Done", A, "My HR clock in/out", "/api/hr/attendance/in|out",
     "Overnight closes yesterday's shift; >16 h or 2–7 days old → exception; re-check-in allowed after exception; dashboard excludes exceptions", "No roster/shift planning yet"),
    ("INT-03", "Payroll posting failure safety", "Done", A, "Payroll", "finalize", "Closed period → stays submitted, no final payslips, no journal; concurrent approve → one success", "Money still uses binary floats rounded to 2 dp"),
    ("INT-04", "Nobody approves their own request (incl. admin)", "Done", A, "Approval inbox", "/api/approvals decide", "Own request 403 and can_decide false for admin", "—"),
    ("INT-05", "Goods receipt accepted/rejected quantities & matching", "Done", A, "PO → Goods receipt dialog, receipts section", "receive · bill · 3-way match",
     "Invalid line → whole receipt 422 with no stock; parallel receipts never double stock; bills/match on accepted qty", "No quarantine store or vendor return document yet"),
    ("HR-01", "Employee exit with coordinated clearance", "Done", B, "People & HR → Employee Exits (exit-clearance)", "employee_exits: approve/reject/withdraw/clear",
     "Owner-only clearing (wrong role 403); assets item blocked until asset returned (409 lists asset); ID card revoked, access revoked; parallel approve → [200, 409]", "Reasons visible to finance/operations (needed for clearance)"),
    ("HR-02", "Full & final settlement: prepare → approve → pay", "Done", B, "Exit → F&F panel", "prepare_settlement · approve_settlement · pay_settlement",
     "Salary pro-rata, EL encashment, gratuity ≥5 yrs, notice recovery verified; 3 different people enforced; 2 journals; employee → exited; excluded from later payroll", "Tax on F&F and statutory forms need specialist validation"),
    ("PAY-01", "Payroll prepare → approve → release by three people", "Done", B, "Payroll run actions", "submit · send_back · finalize · release",
     "HR can't approve, approver can't release (403); release needs bank reference; parallel release → [200, 409]; payslips paid; payment journal 2200→1010", "No bank file export; reference entered manually"),
    ("PRJ-01", "Scope changes with cost/schedule impact and history", "Done", B, "Project → Scope changes panel", "project_changes: submit/approve/reject",
     "Raiser can't decide (403); reject needs reason; resubmission keeps decision history; parallel approve applies budget once; change log before/after", "No resource-capacity view"),
    ("PRJ-02", "Customer milestone acceptance before invoicing", "Done", B, "Milestone → Ask customer to accept; /accept/milestone/<token>", "request_acceptance · record_acceptance · public accept",
     "Invoice blocked until accepted (409); reject → rework; link single-use; offline acceptance recorded with signer + method", "Customer link has no expiry date (single use only)"),
    ("SUP-01", "Business-hours SLA calendar", "Done", B, "Service Desk → Support calendar", "GET/PUT /api/support/settings",
     "Weekend/holiday math unit-tested (Sat 17:00 + 2 h → Tue 11:00 with Mon holiday); admin-only edits, validation 422s", "One calendar per company (not per queue)"),
    ("SUP-02", "SLA pause while waiting on customer; auto-resume on reply", "Done", B, "Ticket → Waiting on customer / Resume SLA", "pause · resume · reply",
     "Remaining business time preserved exactly; paused tickets never escalate", "—"),
    ("SUP-03", "Reopen policy, reopen window, breach alert to supervisor", "Done", B, "Ticket → Reopen (reason) / Close", "reopen · close · /api/cron/sla-escalation",
     "Resume vs restart policy verified; reopen after window → 409; breach alerts the configured supervisor", "—"),
]
LATER = ["Workflow engine: published versions, simulation, parallel/quorum approvals (not chosen for Release B)",
         "Multi-entity masters, effective-dated taxes and unit conversion",
         "Reporting reconciliation, scheduled secure reports, large async exports",
         "Integration registry, sync cursors, retry/dead-letter, webhook replay",
         "Departmental modules: risk/audit, IT change/access, learning, workforce deployment, marketing, strategy reviews",
         "Shared: decimal money, strict per-entity schemas, mandatory version tokens, load/accessibility/recovery measurements, business-owner UAT"]


def main(out):
    doc = Document()
    sec = doc.sections[0]
    sec.orientation, sec.page_width, sec.page_height = WD_ORIENT.LANDSCAPE, sec.page_height, sec.page_width
    for s in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(sec, s, Pt(28))
    doc.styles["Normal"].font.name, doc.styles["Normal"].font.size = "Calibri", Pt(8)
    doc.add_heading("Enterprise Connect — Requirement Evidence Report (Releases A & B)", 1)
    doc.add_paragraph("Date: 11 December 2026 · Baseline assessed: 629537c · Manufacturing and MyCafe excluded by instruction. "
                      "Evidence: backend tests tests/test_iteration16_reception_integrity.py (51 passed twice) and tests/test_release_b.py (10 passed); "
                      "full regression 223 passed (2 extra failures were email provider rate limits, not app defects); independent testing-agent reports iterations 16, 17 and 18 (UI, all flows passing after fixes).")
    t = doc.add_table(rows=1, cols=8)
    t.style = "Light Grid Accent 1"
    for c, h in zip(t.rows[0].cells, ("ID", "Requirement", "Status", "Commit", "UI path", "API / action", "Tests & evidence (permissions, failures, concurrency)", "Remaining limits")):
        c.text = h
        c.paragraphs[0].runs[0].bold = True
    for r in ROWS:
        cells = t.add_row().cells
        for c, v in zip(cells, r):
            c.text = v
        cells[2].paragraphs[0].runs[0].font.color.rgb = RGBColor(0x05, 0x96, 0x69)
    doc.add_heading("Defects found by independent testing and fixed before sign-off", 2)
    for x in ("Refused goods receipt still moved stock for earlier lines → validation now runs before any stock movement; stock moves only after the order is saved",
              "Host department blank on pass/host search → employee lookup fixed", "Pass times shown in the browser's time zone → always IST",
              "Duplicate toasts on public/kiosk pages", "Re-check-in blocked after an attendance exception", "Support calendar edits discarded on save",
              "Customer acceptance link not shown when not emailed → copyable link dialog", "Invoice/release buttons shown to users who would be refused",
              "Host registration emails failing silently (email template call) → fixed"):
        doc.add_paragraph(x, style="List Bullet")
    doc.add_heading("Still open (later releases)", 2)
    for x in LATER:
        doc.add_paragraph(x, style="List Bullet")
    doc.save(out)


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else f"/app/frontend/public/reports/EC-Evidence-{secrets.token_hex(6)}.docx"
    main(out)
    print(out)
