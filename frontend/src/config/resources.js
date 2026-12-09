const SOURCES = ["web_form", "import", "chat", "referral", "event", "manual"];
const STATES = ["Karnataka", "Maharashtra", "Tamil Nadu", "Telangana", "Delhi", "Gujarat", "Kerala", "West Bengal", "Uttar Pradesh", "Haryana"];
export const GST_RATES = [0, 5, 12, 18, 28];
export { STATES };

const ref = (key, entity, labelText, extra = {}) => ({ key, type: "ref", entity, label: labelText, ...extra });

export const DOC_ENTITIES = ["quotes", "sales_orders", "purchase_orders", "invoices", "bills"];

export const RESOURCES = {
  leads: {
    title: "Leads", module: "crm", singular: "Lead",
    columns: [{ key: "number", label: "ID", mono: true }, { key: "name" }, { key: "company" }, { key: "source", type: "label" },
      { key: "owner_name", label: "Owner" }, { key: "score", type: "num" }, { key: "duplicate_of", label: "Duplicate", type: "flag" }, { key: "status", type: "status" }],
    fields: [{ key: "name", required: true }, { key: "company" }, { key: "email", type: "email" }, { key: "phone" },
      { key: "source", type: "select", options: SOURCES, required: true }, { key: "expected_value", type: "number", label: "Expected value (₹)" },
      { key: "interest" }, { key: "city" }, { key: "consent", type: "checkbox", label: "Customer consented to be contacted" }],
    statuses: ["new", "qualified", "converted"],
    actions: [{ name: "qualify", label: "Qualify", when: (r) => r.status === "new" },
      { name: "assign", label: "Auto-assign owner", when: (r) => r.status !== "converted" },
      { name: "convert", label: "Convert to deal", primary: true, when: (r) => r.status !== "converted", conflict: true }],
  },
  accounts: {
    title: "Accounts", module: "crm", singular: "Account",
    columns: [{ key: "number", label: "ID", mono: true }, { key: "name" }, { key: "industry" }, { key: "city" }, { key: "gstin", label: "GSTIN", mono: true }, { key: "status", type: "status" }],
    fields: [{ key: "name", required: true }, { key: "industry" }, { key: "gstin", label: "GSTIN", pattern: "^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$" },
      { key: "city" }, { key: "state", type: "select", options: STATES }, ref("parent_id", "accounts", "Parent account"), { key: "website" }],
    related: [{ entity: "contacts", filter: "account_id" }, { entity: "deals", filter: "account_id" }, { entity: "invoices", filter: "account_id" }, { entity: "tickets", filter: "account_id" }],
  },
  contacts: {
    title: "Contacts", module: "crm", singular: "Contact",
    columns: [{ key: "name" }, { key: "account_name", label: "Account" }, { key: "email" }, { key: "phone" }, { key: "consent", type: "bool" }],
    fields: [{ key: "name", required: true }, ref("account_id", "accounts", "Account", { required: true }), { key: "email", type: "email" }, { key: "phone" },
      { key: "designation" }, { key: "consent", type: "checkbox", label: "Consent to marketing" }],
  },
  deals: {
    title: "Deals", module: "crm", singular: "Deal",
    columns: [{ key: "number", label: "ID", mono: true }, { key: "name" }, { key: "account_name", label: "Account" }, { key: "stage", type: "status" },
      { key: "amount", type: "inr" }, { key: "probability", type: "pct" }, { key: "close_date", type: "date" }],
    fields: [{ key: "name", required: true }, ref("account_id", "accounts", "Account", { required: true }), { key: "amount", type: "number", required: true, label: "Value (₹)" },
      { key: "stage", type: "select", options: ["qualification", "needs_analysis", "proposal", "negotiation"] }, { key: "close_date", type: "date", label: "Expected close" },
      { key: "territory", type: "select", options: ["South", "West", "North", "East"] }],
    actions: [{ name: "win", label: "Mark won", primary: true, when: (r) => !r.stage?.startsWith("closed") },
      { name: "lose", label: "Mark lost", danger: true, when: (r) => !r.stage?.startsWith("closed"), prompt: { key: "loss_reason", label: "Loss reason" } }],
    related: [{ entity: "quotes", filter: "deal_id" }, { entity: "activities", filter: "deal_id" }],
  },
  activities: {
    title: "Activities", module: "crm", singular: "Activity",
    columns: [{ key: "subject" }, { key: "type", type: "label" }, { key: "due_at", label: "Due", type: "date" }, { key: "status", type: "status" }],
    fields: [{ key: "subject", required: true }, { key: "type", type: "select", options: ["call", "meeting", "task", "email"] },
      { key: "due_at", type: "date", label: "Due date", required: true }, ref("deal_id", "deals", "Deal"), { key: "notes", type: "textarea" }],
    actions: [{ name: "complete", label: "Mark done", when: (r) => r.status !== "done" }],
  },
  quotes: {
    title: "Quotations", module: "crm", singular: "Quote", doc: true,
    columns: [{ key: "number", label: "Quote", mono: true }, { key: "revision", label: "Rev", type: "num" }, { key: "account_name", label: "Customer" },
      { key: "date", type: "date" }, { key: "subtotal", label: "Net", type: "inr" }, { key: "tax_total", label: "GST", type: "inr" }, { key: "total", type: "inr" }, { key: "status", type: "status" }],
    statuses: ["draft", "pending_approval", "approved", "rejected", "accepted"],
  },
  sales_orders: {
    title: "Sales Orders", module: "inventory", singular: "Sales order", doc: true, noCreate: true,
    columns: [{ key: "number", label: "Order", mono: true }, { key: "account_name", label: "Customer" }, { key: "quote_number", label: "Quote", mono: true },
      { key: "date", type: "date" }, { key: "total", type: "inr" }, { key: "status", type: "status" }],
    statuses: ["confirmed", "fulfilled", "invoiced", "cancelled"],
  },
  purchase_orders: {
    title: "Purchase Orders", module: "inventory", singular: "Purchase order", doc: true,
    columns: [{ key: "number", label: "PO", mono: true }, { key: "vendor_name", label: "Vendor" }, { key: "date", type: "date" }, { key: "total", type: "inr" }, { key: "status", type: "status" }],
    statuses: ["draft", "pending_approval", "approved", "partially_received", "received", "rejected"],
  },
  invoices: {
    title: "Invoices", module: "finance", singular: "Invoice", doc: true,
    columns: [{ key: "number", label: "Invoice", mono: true }, { key: "account_name", label: "Customer" }, { key: "date", type: "date" }, { key: "due_date", label: "Due", type: "date" },
      { key: "total", type: "inr" }, { key: "balance", label: "Outstanding", type: "inr" }, { key: "status", type: "status" }],
    statuses: ["draft", "posted", "partially_paid", "paid"],
  },
  bills: {
    title: "Vendor Bills", module: "finance", singular: "Bill", doc: true,
    columns: [{ key: "number", label: "Bill", mono: true }, { key: "vendor_name", label: "Vendor" }, { key: "date", type: "date" }, { key: "due_date", label: "Due", type: "date" },
      { key: "total", type: "inr" }, { key: "balance", label: "Outstanding", type: "inr" }, { key: "status", type: "status" }],
    statuses: ["draft", "posted", "partially_paid", "paid"],
  },
  payments: {
    title: "Receipts & Payments", module: "finance", singular: "Payment", noCreate: true,
    columns: [{ key: "number", label: "Ref", mono: true }, { key: "direction", type: "status" }, { key: "document_number", label: "Document", mono: true },
      { key: "party_name", label: "Party" }, { key: "date", type: "date" }, { key: "mode", type: "label" }, { key: "amount", type: "inr" }],
  },
  ledger_accounts: {
    title: "Chart of Accounts", module: "finance", singular: "Ledger account",
    columns: [{ key: "code", mono: true }, { key: "name" }, { key: "type", type: "label" }, { key: "status", type: "status" }],
    fields: [{ key: "code", required: true }, { key: "name", required: true }, { key: "type", type: "select", options: ["asset", "liability", "equity", "income", "expense"], required: true }],
  },
  journals: {
    title: "Journals", module: "finance", singular: "Journal", customCreate: "journal",
    columns: [{ key: "number", label: "JV", mono: true }, { key: "date", type: "date" }, { key: "memo" }, { key: "source", type: "label" },
      { key: "total_debit", label: "Amount", type: "inr" }, { key: "reversed_by", label: "Reversed by", mono: true }, { key: "status", type: "status" }],
    statuses: ["draft", "posted"],
    actions: [{ name: "post", label: "Post journal", primary: true, when: (r) => r.status === "draft" },
      { name: "reverse", label: "Reverse", danger: true, when: (r) => r.status === "posted" && !r.reversed_by, confirm: "Create a reversing entry dated today?" }],
  },
  items: {
    title: "Items", module: "inventory", singular: "Item",
    columns: [{ key: "sku", label: "SKU", mono: true }, { key: "name" }, { key: "hsn", label: "HSN/SAC", mono: true }, { key: "gst_rate", label: "GST", type: "pct" },
      { key: "price", type: "inr" }, { key: "cost", type: "inr" }, { key: "reorder_level", label: "Reorder at", type: "num" }],
    fields: [{ key: "sku", label: "SKU", required: true }, { key: "name", required: true }, { key: "hsn", label: "HSN / SAC" },
      { key: "gst_rate", type: "select", options: GST_RATES, label: "GST rate %", number: true }, { key: "price", type: "number", label: "Selling price (₹)" },
      { key: "cost", type: "number", label: "Unit cost (₹)" }, { key: "reorder_level", type: "number" }, { key: "unit", type: "select", options: ["nos", "box", "kg", "hours", "licence"] },
      { key: "track_stock", type: "checkbox", label: "Track stock for this item" }],
  },
  warehouses: {
    title: "Warehouses", module: "inventory", singular: "Warehouse",
    columns: [{ key: "code", mono: true }, { key: "name" }, { key: "city" }, { key: "state" }, { key: "status", type: "status" }],
    fields: [{ key: "code", required: true }, { key: "name", required: true }, { key: "city" }, { key: "state", type: "select", options: STATES }],
  },
  vendors: {
    title: "Vendors", module: "inventory", singular: "Vendor",
    columns: [{ key: "name" }, { key: "gstin", label: "GSTIN", mono: true }, { key: "state" }, { key: "email" }],
    fields: [{ key: "name", required: true }, { key: "gstin", label: "GSTIN" }, { key: "state", type: "select", options: STATES }, { key: "email", type: "email" }, { key: "phone" }],
  },
  stock_movements: {
    title: "Stock Ledger", module: "inventory", singular: "Movement", noCreate: true,
    columns: [{ key: "number", label: "ID", mono: true }, { key: "date", type: "date" }, { key: "sku", mono: true }, { key: "warehouse_name", label: "Warehouse" },
      { key: "type", type: "label" }, { key: "qty", type: "num" }, { key: "reference" }],
  },
  projects: {
    title: "Projects", module: "projects", singular: "Project",
    columns: [{ key: "number", label: "ID", mono: true }, { key: "name" }, { key: "account_name", label: "Client" }, { key: "manager_name", label: "Manager" },
      { key: "budget", type: "inr" }, { key: "end_date", label: "Due", type: "date" }, { key: "status", type: "status" }],
    fields: [{ key: "name", required: true }, ref("account_id", "accounts", "Client account"), { key: "budget", type: "number", label: "Budget (₹)" },
      { key: "rate", type: "number", label: "Default hourly rate (₹)" }, { key: "start_date", type: "date" }, { key: "end_date", type: "date" }, { key: "manager_name", label: "Manager" }],
  },
  tasks: {
    title: "Tasks", module: "projects", singular: "Task",
    columns: [{ key: "title" }, { key: "project_name", label: "Project" }, { key: "priority", type: "status" }, { key: "due_date", type: "date" }, { key: "status", type: "status" }],
    fields: [{ key: "title", required: true }, ref("project_id", "projects", "Project", { required: true }), { key: "priority", type: "select", options: ["low", "medium", "high"] },
      { key: "due_date", type: "date" }, { key: "description", type: "textarea" }],
  },
  timesheets: {
    title: "Timesheets", module: "projects", singular: "Time entry",
    columns: [{ key: "user_name", label: "Person" }, { key: "project_name", label: "Project" }, { key: "date", type: "date" }, { key: "hours", type: "num" },
      { key: "billable", type: "bool" }, { key: "overlap_flag", label: "Overlap", type: "flag" }, { key: "notes" }, { key: "status", type: "status" }],
    fields: [ref("project_id", "projects", "Project", { required: true }), { key: "date", type: "date", required: true, default: "today" }, { key: "hours", type: "number", required: true },
      { key: "rate", type: "number", label: "Rate (₹/hr)", roles: ["admin", "operations", "finance"] }, { key: "billable", type: "checkbox", label: "Billable", default: true }, { key: "notes", type: "textarea" }],
    statuses: ["draft", "submitted", "approved", "rejected", "billed"],
    actions: [{ name: "submit", label: "Submit", primary: true, when: (r) => ["draft", "rejected"].includes(r.status) },
      { name: "approve", label: "Approve", primary: true, manager: true, when: (r) => r.status === "submitted" },
      { name: "reject", label: "Reject", danger: true, manager: true, when: (r) => r.status === "submitted", prompt: { key: "reason", label: "Reason" } }],
  },
  tickets: {
    title: "Tickets", module: "support", singular: "Ticket",
    columns: [{ key: "number", label: "ID", mono: true }, { key: "subject" }, { key: "account_name", label: "Account" }, { key: "priority", type: "status" },
      { key: "sla", label: "SLA", type: "sla" }, { key: "status", type: "status" }],
    fields: [{ key: "subject", required: true }, ref("account_id", "accounts", "Account", { roles: ["admin", "support"] }),
      { key: "priority", type: "select", options: ["low", "medium", "high", "urgent"], required: true },
      { key: "category", type: "select", options: ["Hardware", "Software", "Billing", "Other"] }, { key: "channel", type: "select", options: ["email", "portal", "chat", "phone"] },
      { key: "description", type: "textarea" }],
    statuses: ["open", "pending", "resolved", "closed"],
  },
  kb_articles: {
    title: "Knowledge Base", module: "support", singular: "Article",
    columns: [{ key: "title" }, { key: "category" }, { key: "updated_at", label: "Updated", type: "date" }],
    fields: [{ key: "title", required: true }, { key: "category", type: "select", options: ["Hardware", "Software", "Billing", "Other"] }, { key: "body", type: "textarea", required: true }],
  },
};

const LEAVE_TYPES = ["CL", "SL", "EL", "LWP"];
Object.assign(RESOURCES, {
  departments: {
    title: "Departments", module: "hr", singular: "Department",
    columns: [{ key: "name" }, { key: "head_name", label: "Head" }, { key: "status", type: "status" }],
    fields: [{ key: "name", required: true }, ref("head_id", "employees", "Department head")],
  },
  employees: {
    title: "Employees", module: "hr", singular: "Employee",
    columns: [{ key: "number", label: "Code", mono: true }, { key: "name" }, { key: "designation" }, { key: "department_name", label: "Department" },
      { key: "manager_name", label: "Reports to" }, { key: "rating", type: "num" }, { key: "status", type: "status" }],
    fields: [{ key: "name", required: true }, { key: "email", type: "email", required: true }, ref("department_id", "departments", "Department"),
      { key: "designation" }, ref("manager_id", "employees", "Reporting manager"), { key: "date_of_joining", type: "date" },
      { key: "employment_type", type: "select", options: ["full_time", "contract", "intern"] }, { key: "ctc_annual", type: "number", label: "Annual CTC (₹)" },
      { key: "pan", label: "PAN" }, { key: "uan", label: "UAN (PF)" }, { key: "bank_account", label: "Bank account" }, { key: "phone" }, { key: "address", type: "textarea" }],
    related: [{ entity: "employee_documents", filter: "employee_id" }, { entity: "leave_requests", filter: "employee_id" }, { entity: "appraisals", filter: "employee_id" }, { entity: "payslips", filter: "employee_id" }],
  },
  leave_requests: {
    title: "Leave Requests", module: "hr", singular: "Leave request",
    columns: [{ key: "number", label: "ID", mono: true }, { key: "employee_name", label: "Employee" }, { key: "leave_type", label: "Type" },
      { key: "from_date", label: "From", type: "date" }, { key: "to_date", label: "To", type: "date" }, { key: "days", type: "num" }, { key: "status", type: "status" }],
    fields: [ref("employee_id", "employees", "Employee", { roles: ["admin", "hr"] }), { key: "leave_type", type: "select", options: LEAVE_TYPES, required: true, label: "Leave type (CL casual · SL sick · EL earned · LWP unpaid)" },
      { key: "from_date", type: "date", required: true }, { key: "to_date", type: "date", required: true }, { key: "reason", type: "textarea" }],
    statuses: ["pending", "approved", "rejected", "cancelled"],
    actions: [{ name: "approve", label: "Approve", primary: true, when: (r) => r.status === "pending", approver: true },
      { name: "reject", label: "Reject", danger: true, when: (r) => r.status === "pending", approver: true, prompt: { key: "reason", label: "Reason" } },
      { name: "cancel", label: "Cancel request", when: (r) => r.status === "pending", self: true, confirm: "Cancel this leave request?" }],
  },
  attendance: {
    title: "Attendance", module: "hr", singular: "Attendance",
    columns: [{ key: "employee_name", label: "Employee" }, { key: "date", type: "date" }, { key: "check_in", label: "In" }, { key: "check_out", label: "Out" },
      { key: "hours", type: "num" }, { key: "status", type: "status" }],
    fields: [ref("employee_id", "employees", "Employee", { required: true }), { key: "date", type: "date", required: true, default: "today" },
      { key: "check_in", type: "time" }, { key: "check_out", type: "time" }, { key: "hours", type: "number" }, { key: "mode", type: "select", options: ["office", "wfh", "field"] }],
    statuses: ["present", "half_day", "absent"],
  },
  appraisals: {
    title: "Appraisals", module: "hr", singular: "Appraisal",
    columns: [{ key: "number", label: "ID", mono: true }, { key: "employee_name", label: "Employee" }, { key: "cycle" }, { key: "self_rating", label: "Self", type: "num" },
      { key: "manager_rating", label: "Manager", type: "num" }, { key: "status", type: "status" }],
    fields: [ref("employee_id", "employees", "Employee", { roles: ["admin", "hr"] }), { key: "cycle", required: true, label: "Cycle (e.g. FY 2026-27 H1)" }, { key: "goals", type: "textarea" }],
    statuses: ["self_review", "manager_review", "completed"],
    actions: [{ name: "self_submit", label: "Submit self appraisal", primary: true, self: true, when: (r) => r.status === "self_review",
      fields: [{ key: "self_rating", type: "select", options: [1, 2, 3, 4, 5], number: true, required: true, label: "Self rating (1-5)" }, { key: "achievements", type: "textarea" }, { key: "self_comments", type: "textarea", label: "Comments" }] },
      { name: "manager_submit", label: "Manager review", primary: true, approver: true, when: (r) => r.status === "manager_review",
        fields: [{ key: "manager_rating", type: "select", options: [1, 2, 3, 4, 5], number: true, required: true, label: "Manager rating (1-5)" }, { key: "manager_comments", type: "textarea", label: "Comments" }] }],
  },
  employee_documents: {
    title: "Employee Documents", module: "hr", singular: "Document", upload: true,
    columns: [{ key: "employee_name", label: "Employee" }, { key: "doc_type", label: "Type", type: "label" }, { key: "title" }, { key: "filename", label: "File" }, { key: "created_at", label: "Uploaded", type: "date" }],
    fields: [ref("employee_id", "employees", "Employee", { roles: ["admin", "hr"] }), { key: "doc_type", type: "select", required: true, label: "Document type",
      options: ["resume", "educational_certificate", "experience_letter", "relieving_letter", "id_proof", "address_proof", "offer_letter", "other"] }, { key: "title" }],
  },
  hr_documents: {
    title: "Policies & Training", module: "hr", singular: "Policy document", upload: true, optionalFile: true,
    columns: [{ key: "title" }, { key: "category", type: "label" }, { key: "filename", label: "File" }, { key: "updated_at", label: "Updated", type: "date" }],
    fields: [{ key: "title", required: true }, { key: "category", type: "select", required: true, options: ["policy", "training", "workflow", "org_chart", "handbook", "other"] }, { key: "body", type: "textarea", label: "Summary / content" }],
    statuses: [],
  },
  payroll_runs: {
    title: "Payroll", module: "hr", singular: "Payroll run",
    columns: [{ key: "number", label: "Run", mono: true }, { key: "month" }, { key: "employees", type: "num" }, { key: "gross", type: "inr" }, { key: "deductions", type: "inr" }, { key: "net", type: "inr" }, { key: "status", type: "status" }],
    fields: [{ key: "month", type: "month", required: true, label: "Payroll month" }],
    actions: [{ name: "finalize", label: "Finalise & post to ledger", primary: true, when: (r) => r.status === "draft", confirm: "Finalising locks payslips and posts the salary journal." }],
  },
  payslips: {
    title: "Payslips", module: "hr", singular: "Payslip", noCreate: true,
    columns: [{ key: "month" }, { key: "employee_name", label: "Employee" }, { key: "gross", type: "inr" }, { key: "total_deductions", label: "Deductions", type: "inr" }, { key: "net_pay", label: "Net pay", type: "inr" }, { key: "status", type: "status" }],
  },
});

export const NAV = [
  { group: "CRM & Sales", module: "crm", items: ["leads", "deals", "accounts", "contacts", "quotes", "activities"] },
  { group: "Finance & GST", module: "finance", items: ["invoices", "bills", "payments", "journals", "ledger_accounts"] },
  { group: "Inventory", module: "inventory", items: ["stock", "items", "warehouses", "purchase_orders", "sales_orders", "vendors", "stock_movements"] },
  { group: "Projects", module: "projects", items: ["projects", "tasks", "timesheets"] },
  { group: "Service Desk", module: "support", items: ["tickets", "kb_articles"] },
  { group: "People & HR", module: "hr", items: ["my_hr", "employees", "departments", "leave_requests", "attendance", "appraisals", "employee_documents", "payroll_runs", "payslips", "form16", "hr_documents", "org_chart"] },
];
