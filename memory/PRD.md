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
