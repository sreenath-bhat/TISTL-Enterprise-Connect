# Enterprise Connect — PRD (living)

## Original problem
"Based on the attached BRD and PRD, build an application called 'Enterprise Connect'. This application can also be built as mobile application"
(TISTL Unified Enterprise Business Management Platform BRD v2 + PRD/Engineering spec — Zoho One-like, India-first GST/INR.)

## User choices
- Scope: Release 1 + Release 2 (admin/RBAC, CRM, finance & GST, inventory, projects & timesheets, service desk, approvals, reports)
- Responsive web app first (mobile-friendly; native app later)
- Email + password login via Emergent-managed Clerk; ADMIN_EMAIL=sreenath.bhat@tistl.in
- Demo Indian company seed data (Tricube InnoSoft Technologies LLP, Karnataka)

## Architecture
- Backend FastAPI: core.py (db, roles, current_member), logic.py (ENTITIES registry, GST calc, business ACTIONS, journals), reports.py (29 reports + dashboard), seed.py, server.py (generic /api/v1/{entity} CRUD+actions, approvals, users, org, search, stock)
- Roles: admin, finance, sales, operations, support, member (module access map in core.MODULE_ACCESS; own-record scope for member timesheets/tickets)
- Frontend React: config/resources.js drives generic list/detail; custom pages: Dashboard, DealsBoard, DocEditor/DocView (quotes, SO, PO, invoices, bills w/ CGST/SGST/IGST), ProjectDetail (task board), TicketDetail, Approvals, Reports, Users, Settings, Stock, JournalForm
- Single tenant ("tistl-demo") with tenant_id on all docs

## Implemented (Dec 2026)
- Leads (dedupe flag, round-robin, qualify, convert w/ duplicate-account confirm), accounts, contacts, deals pipeline board (win → project, lose w/ reason), activities
- Quotes w/ discount approval (>10%), revise, accept → SO; SO fulfil (stock check), cancel, invoice; invoices post → journal; receipts w/ idempotency; vendor bills; PO approval (>₹1L), partial GRN, multiple bills
- Double-entry journals (balanced check, period lock, reversal), chart of accounts
- Stock ledger, multi-warehouse, adjustments, reorder alerts
- Projects, tasks kanban, timesheets submit/approve/reject, bill approved time
- Tickets with SLA, internal notes, CSAT, KB
- Approval inbox, audit history, 29 reports w/ CSV/PDF, global search, admin users/roles & org settings
- Tested: iteration 1 & 2 (37 backend tests pass; UI flows pass)

## Iteration 2 (Dec 2026) — user requests
- User asked why the PRD/BRD's Angular + Node.js + React Native stack wasn't used (it was missed by the agent); user chose to keep the current React + FastAPI build (Emergent-deployable) and add features
- Yellow (#FACC15) primary on dark navy theme (CSS --primary, buttons, nav, Clerk sign-in)
- Multi-tenancy: tenant contextvar per request; Super admin (SUPER_ADMIN_EMAIL) console /app/platform — plans (Basic/Advanced/Premium, monthly+yearly price, max users, modules), onboard business with admin email (invite), renew/change plan (expiry = start + 1 month/year − 1 day), suspend/activate
- Subscription enforcement: module entitlements (403 + nav hidden), seat limit on invites/acceptance/restore, expired → read-only + banner
- Tenant admin invites users by email + role (Users page, seat usage)
- Release 3 HR & payroll: departments, employees (nominees, family), leave (CL/SL/EL/LWP balances, manager/HR approval), attendance check-in/out, appraisals (self → manager, rating), employee documents & policy/training/workflow docs with Emergent object storage, org chart, payroll runs (PF/ESI/PT/TDS new regime) with payslips + salary journal, HR reports R-060..R-065, My HR self-service
- Tested: iteration 5 (99/99 backend tests incl. tenancy/HR; UI flows pass)

## Backlog
- P1: Credit notes, e-invoice/IRN, price books, recurring invoices, bank reconciliation, email notifications (quotes/invoices/tickets)
- P1: Workflow builder, payment collection for subscriptions, invite emails
- P2: Super admin 'act as tenant' support view
- P2: Native mobile app (Expo), customer self-service portal, Form 16 / PF ECR exports, AI insights

## 2026-12-09 — PayU + iteration 6 fixes
- PayU Hosted Checkout (billing.py): request hash fixed to 17 fields; failed callback verification no longer changes order status; callback redirects success only when apply_payment returns paid.
- Reminders: IST-based day count matching banner; only marked sent when an email actually goes out (failed sends retried next run).
- Form 16: standard deduction = min(gross, 75000); plural fix; TAN hint only for HR/admin. Payroll export buttons grouped.
- PENDING: PAYU_KEY / PAYU_SALT not yet provided — real PayU checkout untested until added.

## 2026-12-09 (later) — PayU keys + iteration 7
- PAYU_KEY/PAYU_SALT saved (shared across preview & live; user's keys are LIVE). Live keys accepted by secure.payu.in (checkout page opened → hash correct). Hash formula also verified on test.payu.in with PayU's public demo merchant.
- Preview PAYU_PAYMENT_URL = test.payu.in → real checkout in preview fails until a matching PayU test key + Salt v1 pair is saved in the test slot. User chose to skip sandbox checkout testing.
- Iteration 7: 141/141 pass. Follow-ups done: reminder & banner use the same IST calendar-day count (7 days = "7 days"); Form 16 partial-year note; PayU callback reverse hash supports additional_charges.
- Test notes: managed email returns 429 when suites run repeatedly (environmental); test_iteration7_reminders_unit.py passes standalone but clashes with event loop in a combined run.
- Demo org subscription reset to Premium yearly until 2027-12-08.

## 2026-12-10 — Assessment Phase 1 + top Phase 3 modules, branding, company SSO
- Backup before changes: /app/backups/enterprise-connect-20261210-1403.tgz (code) + db-*.archive (mongodump).
- New docs stored in /root/ecdocs (PRD, BRD, ERP assessment xlsx → assess.txt).
- Workspace (always-on module "work"): My inbox (/api/inbox), universal tasks (assignee, subtasks, dependencies, recurrence, checklist, comments, overdue escalation), document library (versions, approve/publish, published version stays visible during revision, read-&-acknowledge), configurable multi-level approval rules + delegations + escalation, master data (cost centres, locations, units, tax codes; duplicate checks).
- Phase 3: recruitment (requisitions → approval, candidates, interviews, offer, hire → employee + onboarding tasks), travel & expenses (claims/advances, policy limits, receipts, approval, settle → journal with advance offset, no self-settle), assets (tagging, allocation, maintenance, depreciation, disposal journal), contracts (approval, activate, renew, terminate, renewal tasks/expiry via cron).
- Daily cron .emergent/crons.yml "daily-ops" → /api/cron/daily-ops.
- Branding: per-company hex primary + sidebar colours (CSS vars, auto contrast text), logo upload shown right of app name (h-8 w-8) only when uploaded; public logo endpoint /api/public/logo/{file_id}.
- SSO: login page "Sign in with company SSO" (discover by email domain). Google Workspace live via managed Clerk Google + JIT provisioning by domain. Microsoft/Okta config stored but NOT live (status setup_pending; needs own IdP integration). Public domains blocked; tenant admins may only claim own email domain.
- Tests: iteration_8 & 9 (≈99% backend). Backend pytest uses xdist → occasional cross-test flakiness (billing unit, search dashboard pass alone).
- Backlog: Phase 2 (3-way match, bank reconciliation, credit notes, project billing, SLA escalation), G12 integrations mgmt, remaining Phase 3 modules (compliance calendar, field service, facilities, etc.), shadcn date picker, Stripe (skipped by user).

## 2026-12-10 (later) — Phase 2 lifecycles, digest, receipt scanning, Microsoft/Okta OIDC
- lifecycle.py: 3-way match on bill post (qty vs received-unbilled, rate tolerance org.match_tolerance_pct=2%), finance override (action post_override + reason); credit notes (CN, GST at invoice rate, cap, approval > ₹50k or rule, journal, invoice balance/credited/refund_due); bank reconciliation (/app/finance/bank: CSV import w/ dedupe, auto-match ±5 days, manual match, book charges/interest); project milestones (invoice → draft INV) + /api/projects/{id}/financials (ProjectMoney panel); SLA escalation cron (*/15) levels 1/2 + priority bump.
- digest.py: weekday 08:00 IST inbox digest (overdue + approvals), per-user opt-out (Inbox toggle, PUT /api/me/digest), idempotent per day.
- Receipt scanning: POST /api/expenses/scan (Claude claude-sonnet-5-5 via Emergent key) → draft claim, duplicate-receipt 409, review hint on claim page.
- sso_oidc.py: Microsoft Entra / Okta OIDC (PKCE, state TTL, JWKS verify iss/aud/nonce, single-tenant Microsoft issuer required, tid check, sso_subject binding), Clerk sign-in token → /sso-ticket. Client secret stored per tenant, never returned.
- Tests: iteration_10 + fixes; iteration10 suites pass (run with -n 0).
- Backlog: remaining Phase 3 modules (compliance calendar, field service, facilities…), G12 integration management, SAML, shadcn date picker, Stripe (skipped).

## 2026-12-10 (late) — Compliance calendar, statement rules, duplicate-claim check, SAML
- compliance.py: Indian statutory calendar (GSTR-1/3B, TDS deposit, PF ECR, ESI, 24Q/26Q, Form 16, GSTR-9), estimates from payroll & GST ledger, unique index, owner tasks + email 7 days before (daily-ops cron), overdue marking, mark filed w/ ARN; admin can switch obligations off. Page /app/compliance.
- Statement rules (bank_rules): contains text + direction → ledger account; applied after payment matching on import/auto-match; locked-period lines skipped; on/off toggle; manual "Book to account" and "Make rule" on bank rec.
- Duplicate-claim check: amount ±2%, date ±3d, merchant similarity/GSTIN; same receipt image blocked (sha256) before AI; flagged claims need explanation to submit; approver sees it.
- SAML 2.0 (ADFS etc.): sso_saml.py (SP metadata, AuthnRequest redirect, signed-assertion verification via signxml, audience/issuer/time/InResponseTo/replay checks; encrypted assertions unsupported). Shared finish_login with OIDC.
- Tests: iteration_11 + fixes (iteration11 suites pass with -n 0). Note: daily-ops cron tests create real compliance tasks in demo.

## 2026-12-10 (night) — GST drafts, compliance owners, rule suggestions, field service, ID cards, vendor onboarding
- GST return drafts: gst_returns.py `/api/compliance/gst-returns/{gstr1|gstr3b}?period=YYYY-MM` (admin/finance). GSTR-1 (B2B/B2CL/B2CS/CDNR/CDNUR/HSN/doc_issue) + GSTR-3B (3.1, ITC only for vendors with valid GSTIN, set-off, cash payable) with GSTN offline-tool JSON. UI /app/compliance/gst; links from compliance calendar items.
- Compliance owners: org.compliance_owners {code:user_id}; PUT /api/compliance/owners (full map or {code,user_id}); open tasks realigned to owner on every save. NOTE get_org() is request-cached — pass fresh data explicitly.
- Rule suggestions: lifecycle.desc_key (alpha words ≥3, noise removed, first 2); after 3 manual bookings same key/account/direction → /api/bank/rule-suggestions; dismiss stores org.bank_rule_dismissed; UI panel on BankRec.
- Field service (support module): service_visits entity, actions start/complete(signature, parts deduct stock, photos, rating)/cancel/invoice; /api/field/my-visits; mobile UI /app/field + visit detail with SignaturePad.
- ID cards: idcards.py; auto-issued on employee insert; design page /app/hr/id-card-design (front/back artwork, orientation, colours, fields, validity); print page /print/id-card/:id (CR80); public QR verify /verify/id/:token (no photo exposed); photo via PUT /api/hr/employees/{id}/photo.
- Vendor onboarding: vendor_onboarding.py; vendors start "onboarding", GSTIN/PAN/IFSC/PIN validation, vendor_documents entity, checklist, submit→finance approval→active; POs/bills blocked for non-active vendors; bank-detail change on active vendor → re-approval.
- Tests: tests/test_iteration12_features.py (21) + regression 89 pass; report /app/test_reports/iteration_12.json (frontend flows pass; minor UI issues fixed after).
- Known: in-process unit test files conflict on event loop when run together (pass individually).

## Backlog (next)
- E-invoice IRN / e-way bill; vendor portal self-onboarding link; technician route map; ID card wallet pass; GST portal direct filing (API).

## 2026-12-11 — Day map, vendor self-onboarding, phone ID card, e-invoice/e-way, facilities & logistics modules
- Technician day map: field_route.py `/api/field/day-route` (Nominatim geocode w/ cache incl. 1-day miss TTL, OSRM public routing, straight-line fallback); default order = booked times, option shortest drive; UI /app/field/map (react-leaflet 5, leaflet 1.9.4).
- Vendor self-onboarding: vendor_portal.py — hashed tokens in vendor_links (14 days), email via managed email and/or copy link (reuse active token, confirm before replacing), public GET/PUT/upload/submit; UI /vendor-onboarding/:token.
- Phone ID card: idcards wallet_enabled setting, `/api/hr/my-id-card`; /my-card route OUTSIDE ClerkAuthProvider (works offline from localStorage + service worker public/card-sw.js, manifest public/card-manifest.json).
- E-invoice: einvoice.py — org.einvoice {einvoice_enabled, eway_enabled, eway_threshold}; JSON (INV-01 v1.1) download, record IRN/ack/signed QR, cancel IRN, e-way bill; IRN+QR printed on invoice. No live IRP/GSP connection (by user choice).
- New plan module `facilities` (admin/operations) added to Premium plan + demo tenant: visitors (host approval, pass code, gate desk /app/gate, window enforcement), material gate passes (returns), equipment, maintenance plans (daily cron makes preventive WOs), work orders (spares, inspection with safety gate, downtime), resources & bookings (30-min slot unique index prevents double booking; DuplicateKeyError -> 409), vehicles & trips (document expiry blocks trips, renewal tasks).
- Logistics: logistics.py shipments (partial ship, dispatch moves stock, delivery failed/redispatch/return, SO fulfilled when fully shipped; legacy fulfil blocked once shipments exist).
- Tests: tests/test_iteration13_features.py (22) + regression 144 pass; report iteration_13.json; fixes applied after report (offline card, link reuse, 422s, IST dates, version-guarded SO updates).
- Not built yet (conditional PRD modules): manufacturing/BOM, quality inspections, commerce/storefront, cafeteria, lot/serial traceability, live IRP/GSP API.

## 2026-12-11 (pm) — Invoice print upgrades, list sort/filter, menu title case
- Invoices/SOs: customer PO no./date, Ship To with "Same as Bill To" checkbox (manual entry when unticked), copied SO->invoice; place of supply auto-follows customer state.
- Invoice print: TAX INVOICE title, logo, legal name, bill-to address/GSTIN, ship-to, amount in words (Indian), bank details, terms, "For <company>" + authorised signatory (+ optional signature image). Org settings (Settings > Invoice print & bank details) with 5 toggles invoice_show_logo/ship_to/discount/bank/signatory (default on).
- Lists: clickable column sort; filter bar (select fields + date range); backend f_<field> exact filters (numeric cast, booleans), sensitive fields blocked (BLOCKED_FILTER), date_from/date_to/date_field.
- Sidebar labels title-cased (titleCase in AppShell).
- Tests: tests/test_iteration14_invoice_print_filters.py (45 pass); reports iteration_14/15.json.

## Release A — Reception flow + integrity fixes (11 Dec 2026)
Source: Flow Coverage Assessment (snapshot 629537c). Manufacturing and MyCafe are excluded.
- Reception (backend/reception.py; frontend pages/reception/*, components/reception/SelfieCamera.jsx):
  - Self-registration by kiosk (/reception/kiosk), QR poster (/visit/<site_token>) and host invite link (/visit/invite/<token>, one use).
  - Selfie preview and retake, file upload fallback, skip with a reason.
  - Site policy for host approval: none / walk_ins / all. Default: none, and staff pre-registrations skip host approval.
  - Receptionist verifies (photo match or visual ID check; ID last 4 digits stored, never printed) and checks the visitor in, issuing VP-YYMMDD-#### and a QR.
  - CR80 badge, thermal and A4 passes. Reprints need a reason and go into the print log.
  - QR check at /verify/visit/<token>; expiry and checkout; overstay detection.
  - The kiosk clears itself when finished or after the idle timeout.
  - Visitor photos can be viewed only by the host and admin/operations; every view is audited. Photos are deleted after the retention period (default 90 days) by the daily job.
- Integrity fixes:
  - Task dependency loops are rejected.
  - Monthly recurrence uses calendar months with an anchor day, and creates exactly one next task.
  - Overnight shifts are recorded; missed check-outs become exceptions, and a new check-in is allowed after an exception.
  - Payroll is finalized only if its journal posts.
  - Nobody, including admins, can approve their own request.
  - Goods receipts record accepted and rejected quantities. Receipts are all-or-nothing and safe when two people receive at once; stock moves only after the order is saved. Bills and matching use the accepted quantity.
- Tests: tests/test_iteration16_reception_integrity.py (51 passed twice), testing reports iteration_16 and iteration_17, and a full regression (247 passed).
- Limitations:
  - No facial recognition (needs separate approval).
  - The camera needs HTTPS or the kiosk browser's camera permission.
  - Invite emails depend on Emergent email sending limits.
- Next (Release B): remaining module gaps from the assessment (excluding manufacturing/MyCafe), each needing the same evidence.

## Release B — Exit/F&F, payroll 3-step, project changes & acceptance, support SLA, arrival alerts (11 Dec 2026)
- backend/release_b.py: alerts (/api/alerts), visitor_arrived (email + in-app alert on check-in), employee_exits (clearance items with owner roles, F&F prepare→approve→pay, 3 distinct people), payroll submit/send_back/release (approve = finalize by finance, not the preparer), project_changes (submit/approve/reject, budget/end-date change log), milestone request/record acceptance + public /api/public/milestone-acceptance/{token}, support settings (/api/support/settings: business-hours calendar, holidays, reopen window/policy, breach supervisor), ticket pause/resume/resolve/reopen/close; SLA cron skips paused tickets and alerts the supervisor.
- Tickets: status is no longer patchable directly (actions only). Projects: customer_acceptance_required flag; invoices need acceptance when set.
- Frontend: AlertBell, ExitPanel, MilestoneAccept (/accept/milestone/:token), SupportSettings (/app/support/settings), TicketDetail pause/resume/reopen/close, ProjectDetail scope-change panel, ActionBar showResult dialog.
- Fixed: emailer._wrap call (host emails were failing silently).
- Tests: tests/test_release_b.py (10 passed), regression 223 passed, testing report iteration_18 (all UI flows pass; 6 minor issues fixed).
- Evidence report: scripts/evidence_report.py → frontend/public/reports/EC-Evidence-00573710f44b.docx
- Next: workflow engine versions/simulation/quorum, multi-entity masters, reporting reconciliation, integration operations, departmental modules.
