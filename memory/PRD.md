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

## Backlog
- P1: Credit notes, e-invoice/IRN, price books, recurring invoices, bank reconciliation, email notifications (quotes/invoices/tickets)
- P1: Multi-tenant platform console (tenant onboarding, plans/seats), workflow builder
- P2: Native mobile app (Expo), customer self-service portal, HR/payroll (Release 3), AI insights
