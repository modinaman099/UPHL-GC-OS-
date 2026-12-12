# COMPLETE SOFTWARE FEATURE INVENTORY

**Software:** Interior Fit-out Firm Management System  
**Stack:** Django 5.2, PostgreSQL, MinIO (S3-compatible), Bootstrap 5, HTMX  
**Generated:** 2026-11-12

---

## TABLE OF CONTENTS

1. [System Overview](#1-system-overview)
2. [User Roles and Access Control](#2-user-roles-and-access-control)
3. [Authentication and Security](#3-authentication-and-security)
4. [Core Module](#4-core-module)
5. [Tenders Module](#5-tenders-module)
6. [Planning Module (Design)](#6-planning-module-design)
7. [Procurement Module](#7-procurement-module)
8. [Finance Module](#8-finance-module)
9. [Execution Module](#9-execution-module)
10. [Closeout Module](#10-closeout-module)
11. [Snags Module](#11-snags-module)
12. [Work Requests Module](#12-work-requests-module)
13. [Files Module](#13-files-module)
14. [Reports Module](#14-reports-module)
15. [Settings and Configuration](#15-settings-and-configuration)
16. [Automatic Handoff Engine](#16-automatic-handoff-engine)
17. [Background Jobs](#17-background-jobs)
18. [Feature Status Summary](#18-feature-status-summary)
19. [Known Limitations](#19-known-limitations)

---

## 1. SYSTEM OVERVIEW

### What the System Does
A complete web application that runs an interior fit-out firm from finding a tender to client care after handoff. It covers:
- Tender discovery and filing
- Design and material planning
- Procurement and BOQ management
- Vendor management and payments
- Site execution and progress tracking
- Handoff and client care
- File management with versioning
- Reporting and data export

### Technical Foundation
| Component | Implementation |
|-----------|---------------|
| Backend | Django 5.2.19, Python 3.13 |
| Database | PostgreSQL |
| File Storage | MinIO (S3-compatible) |
| Frontend | Bootstrap 5.3.3, HTMX 2.0.4 |
| Fonts/Icons | Google Fonts (Inter), Bootstrap Icons |
| File Uploader | Uppy (resumable uploads) |
| Preview Generation | LibreOffice, LibreDWG |

### First-Run Setup
- **Status:** Fully implemented
- When no users exist, visiting `/` redirects to `/setup/`
- Admin enters: firm name, their full name, username, and password
- Creates the first admin user and firm record
- `/setup/` is inaccessible after first user is created

---

## 2. USER ROLES AND ACCESS CONTROL

### Defined Roles (11 total)
| Role | Label | Phases |
|------|-------|--------|
| `admin` | Admin | All phases |
| `bid_scout` | Bid scout | Phases 1, 2 |
| `bid_officer` | Bid officer | Phases 2, 5 |
| `project_manager` | Project manager | Phases 2 to 8 |
| `architect` | Architect | Phase 3 |
| `interior_designer` | Interior designer | Phase 3 |
| `material_estimation` | Material estimation manager | Phase 3 |
| `procurement` | Procurement manager | Phases 4, 6 |
| `execution` | Execution manager | Phase 7 |
| `closeout` | Closeout and client care manager | Phase 8 |
| `finance` | Financial manager | Phases 4, 6, 8 |

### Project Phases (8 total)
1. Tender discovery
2. Tender analysis and review
3. Design and planning
4. Pricing and BOQ
5. Tender filing
6. Procurement and payments
7. Execution
8. Handoff and client care

### Position System
**Status:** Fully implemented

Each position has:
- **Name** (unique)
- **Description**
- **Role** (which dashboard it opens to)
- **Scope**: All projects / Assigned projects only / Own work only
- **Permissions**: View/Create/Edit/Approve ticks across 12 areas
- **Is Active** flag
- **Is System** flag (for Admin position - cannot be changed)

### Permission Areas (12)
1. Tenders
2. Document vault
3. Drawings
4. Material list
5. Vendors and quotes
6. BOQ
7. Bills, orders and payments
8. Execution and handoff
9. Snags
10. Requests
11. Files
12. Reports

### Permission Actions (4 per area)
- View
- Create
- Edit
- Approve

### Two-Layer Access Control
**Status:** Fully implemented

1. **PermissionMiddleware**: Checks position ticks for every URL (URL→permission mapping in `core/access.py`)
2. **Workflow rules**: View-specific checks (e.g., only the project's PM can approve its BOQ)

### Seeded Positions (11)
Pre-created positions with appropriate permissions for each role:
1. Admin - Full access, all permissions
2. Bid scouts - Tender finding
3. Bid officer - Tender review and filing
4. Project manager - Project oversight
5. Architect - Architectural drawings
6. Interior designer - Interior drawings
7. Material estimation manager - Material lists
8. Procurement manager - Purchasing
9. Execution manager - Site work
10. Closeout and client care manager - Handoff
11. Financial manager - Bills and payments

---

## 3. AUTHENTICATION AND SECURITY

### Login System
**Status:** Fully implemented

- Standard Django authentication
- Username/password login
- Session-based authentication
- Login page at `/accounts/login/`
- Logout via POST to `/accounts/logout/`

### Password Management
**Status:** Fully implemented

- Admin types passwords when creating/resetting logins
- Minimum 6 characters, no complexity requirements
- Passwords visible while typing (TextInput widget)
- Users can change own password at `/accounts/password/`
- No temporary passwords
- No forced password change
- No two-step login/2FA
- No idle sign-out

### Login Control
**Status:** Fully implemented

- Logins can be disabled (never deleted - preserves history)
- Disabled login loses access immediately on next request
- "Last admin" protection - cannot disable the only admin
- Login events recorded: login, logout, failed attempts

### Provider Logins (External Companies)
**Status:** Fully implemented

- Separate login type for external service providers
- Fenced to `/provider/` pages only via `ProviderFenceMiddleware`
- Can only see their own work requests

---

## 4. CORE MODULE

### 4.1 Dashboard
**URL:** `/`  
**Status:** Fully implemented

**Features:**
- Personalized greeting (Good morning/afternoon/evening)
- Role-based sections showing relevant projects
- KPI cards showing:
  - Admin: Active projects, pending approvals, people count, files this week, unread alerts
  - Others: My projects, unread alerts, my team count, my uploads
- Phase distribution bar chart
- Recent files panel
- Per-role project cards with phase badges

### 4.2 Projects
**List URL:** `/projects/`  
**Detail URL:** `/projects/<id>/`  
**Status:** Fully implemented

**List Page Features:**
- Filter by status (Active/On hold/Closed/Lost)
- Filter by current phase
- Search by name, code, or client name
- Phase badges for each project
- "+ New project" button (admin only)

**Project Creation (Admin):**
- Project name
- Client name, GSTIN, PAN, contact
- Site address and state
- Description
- Start phase selection
- Automatic project code generation (P-YEAR-NNN)

**Project Detail Page Tabs:**
- **Overview**: Project info, current phases, description
- **Team**: Active and past assignments with role labels
- **Files**: Project files with versions
- **Activity**: Activity log for this project

**Project Detail Features:**
- Edit project (name, client info, address, etc.)
- Set phase status (Not started/Active/Done/Skipped)
- Assign team members with roles
- End assignments (remove from team)
- Navigation tabs to other modules (Design, Materials, Pricing, Orders, Bills, Execution, Handoff, Snags, Files, Tasks)

### 4.3 Employees
**URL:** `/employees/`  
**Status:** Fully implemented

**Admin View (All Employees):**
- Search by name, phone, email, designation, username
- Filter by position
- Filter by project assignment
- Filter by status:
  - Active
  - Inactive (left the firm)
  - Has a login
  - Login disabled
  - No login yet
  - On-site staff

**Manager View:**
- Shows only their own team members

**Employee Record Fields:**
- Name
- Phone
- Email
- Designation
- Team (role assignment)
- On-site flag (on-site managers/workers never get logins)
- Notes
- Active status
- Positions (admin only)

**Employee Actions:**
- Add new employee
- Edit employee
- Request login (for managers)
- Create login directly (admin only)
- Enable/disable login (admin only)

### 4.4 Login Requests
**URL:** `/login-requests/`  
**Status:** Fully implemented

**Features:**
- Managers can request logins for their team members
- Admin sees pending requests
- Admin can approve (set username, password, positions) or reject (with reason)
- History of decided requests

### 4.5 User Management (Logins)
**List URL:** `/users/`  
**Detail URL:** `/users/<id>/`  
**Status:** Fully implemented

**List Features:**
- Search by username or name
- Shows all users with login capability

**Create User (Admin):**
- First name, last name
- Username
- Email, phone
- Password (admin types it)
- Positions

**User Detail Page:**
- Personal info
- Positions held
- **Work Tab**: Pending/Done/All tasks and snags with dates
- **Assignments**: Project assignments history
- **Requests**: Work requests made
- **Files**: Files uploaded
- **Logins**: Login history (timestamps, IP addresses)
- **Activity**: Activity log entries

**User Actions:**
- Edit user info and positions
- Enable/disable login
- Reset password (admin types new one)

### 4.6 Positions and Access
**URL:** `/positions/`  
**Status:** Fully implemented

**List View:**
- All positions with name, role, scope, permission count
- Active/inactive status
- System position indicator (Admin)

**Create/Edit Position:**
- Name
- Description
- Dashboard (role)
- Scope (All/Assigned/Own)
- Permission checkboxes (12 areas × 4 actions)

**Position Actions:**
- Create new position
- Edit position
- Activate/deactivate position
- Cannot deactivate if people still hold it
- Cannot modify the system Admin position

### 4.7 Access Log
**URL:** `/access-log/`  
**Status:** Fully implemented

- Records all access-related changes:
  - Position changes
  - Login created/disabled/enabled
  - Password resets
- Category: "access" in ActivityLog
- Filterable by date

### 4.8 Activity Log
**URL:** `/activity/`  
**Status:** Fully implemented

- All user actions in the system
- Filter by project
- Filter by actor (user)
- Filter by date range
- Paginated (100 per page)
- Shows: timestamp, actor, action, target, changes

### 4.9 Notifications (Alerts)
**URL:** `/notifications/`  
**Status:** Fully implemented

- Dashboard-only notifications (no email/WhatsApp)
- Unread count badge in sidebar
- Mark all as read button
- Click to navigate to related item
- Stored per user

### 4.10 Search (Admin)
**URL:** `/search/`  
**Status:** Fully implemented

- Global search across:
  - Projects (name, code, client)
  - Users (username, name)
  - Employees (name, phone, designation)
- Keyboard shortcut: Cmd+K / Ctrl+K

### 4.11 Approvals
**URL:** `/approvals/`  
**Status:** Fully implemented

- Central list of items waiting for approval
- Sources: BOQs, tenders, handoff reports, login requests
- Sorted by submission date
- Links directly to approval action

### 4.12 Firm Settings
**URL:** `/settings/firm/`  
**Status:** Fully implemented

- Firm name
- Legal name
- GSTIN (validated with checksum)
- PAN (validated)
- State
- Address
- Phone
- Email

### 4.13 Admin Area Tabs (Overview)
**URL:** `/overview/`  
**Status:** Fully implemented

- Admin-only view
- KPI cards: Overdue tasks, Flagged issues, Pending approvals, Open snags
- Summary of all 12 areas with counts by state
- Lists of overdue and waiting items

### 4.14 Individual Area Views
**URL:** `/areas/<slug>/`  
**Status:** Fully implemented

**12 Areas:**
1. tender-finding
2. tender-review
3. tender-filing
4. architect
5. interior-design
6. material-estimation
7. procurement
8. finance
9. execution
10. closeout
11. snags
12. request-work

**Each Area Shows:**
- Rows from relevant records (read-only)
- State filters: In progress, Waiting for approval, Overdue, Done
- Date filters
- Project filter
- People assigned to this area with task counts

---

## 5. TENDERS MODULE

### 5.1 Tender List
**URL:** `/tenders/`  
**Status:** Fully implemented

**Features:**
- List of all tenders
- Status badges
- Closing date/time
- Estimated value
- Organisation name
- Created by

### 5.2 Tender Form (Create/Edit)
**URL:** `/tenders/new/` and `/tenders/<id>/edit/`  
**Status:** Fully implemented

**Fields:**
- Title
- Organisation
- Reference number
- State/region (dropdown of Indian states with GST codes)
- Location
- Estimated value
- Scope of work
- Tender fee
- EMD (Earnest Money Deposit)
- Security deposit
- Closing date and time (datetime picker)
- Project duration
- Eligibility requirements
- Official tender link (URL)
- Why it suits the firm
- Custom fields (admin-configured)

### 5.3 Tender Detail
**URL:** `/tenders/<id>/`  
**Status:** Fully implemented

**Sections:**
- Tender information
- Analysis notes (bid officer's review)
- Filing checklist
- Files attached

**Actions by Status:**
| Status | Available Actions |
|--------|-------------------|
| Found | Send for review, Edit |
| In Review | Approve (creates project), Reject, Edit analysis |
| Approved | File tender |
| Filing | Update checklist, Submit |
| Submitted | Record outcome (Won/Lost) |
| Won | Upload LOA, view linked project |
| Lost/Rejected | View only |

### 5.4 Tender Workflow
**Status:** Fully implemented

1. **Found**: Bid scout enters tender details
2. **Send for Review**: Moves to "In Review" status
3. **In Review**: Bid officer reviews and approves/rejects
4. **Approved**: Creates a project automatically
5. **Filing**: Complete checklist and submit
6. **Submitted**: Wait for result
7. **Won**: Upload LOA (Letter of Award)
8. **Lost**: Record reason

### 5.5 Filing Checklist
**Status:** Fully implemented

- Generated from checklist templates
- Each item can be:
  - Linked to a vault document
  - Ticked with date/time and user
  - Marked as required or optional
- Required items block submission until complete

### 5.6 Document Vault
**List URL:** `/tenders/vault/`  
**Detail URL:** `/tenders/vault/<id>/`  
**Status:** Fully implemented

**Purpose:** Store firm-wide documents used across tenders (certificates, financials, registrations)

**Features:**
- Title, category, year
- Expiry date with warning states (expired/soon)
- Tags for searching
- Notes
- File attachments
- Admin + bid officer access only

**Document Fields:**
- Title
- Category (e.g., Financials, Registration, Experience)
- Year (e.g., 2024 or 2024-25)
- Expiry date
- Tags (comma-separated search keywords)
- Notes

---

## 6. PLANNING MODULE (DESIGN)

### 6.1 Design Page
**URL:** `/projects/<id>/design/`  
**Status:** Fully implemented

**Features:**
- Split view: Architectural drawings / Interior design drawings
- Add drawing button for each type
- Issue all drawings button
- "Copy from tender" option if tender has drawings

### 6.2 Drawing Management
**Create:** `/projects/<id>/drawings/new/<kind>/`  
**Detail:** `/drawings/<id>/`  
**Edit:** `/drawings/<id>/edit/`  
**Status:** Fully implemented

**Drawing Fields:**
- Kind (Architectural / Interior design)
- Title
- Drawing number
- Status (Draft / Issued)
- Notes
- Files attached

**Drawing Actions:**
- Create new drawing
- Edit drawing details
- Issue drawing (sets issued_at timestamp)
- Attach/view files

### 6.3 Material List (List of Quantity)
**URL:** `/projects/<id>/materials/`  
**Status:** Fully implemented

**Features:**
- List of all material items for the project
- Grouped by category
- Status: Draft / Submitted to procurement
- Submit button (sends to procurement)
- Reopen button (PM/admin can send back)

### 6.4 Material Items
**Create:** `/projects/<id>/materials/new/`  
**Edit:** `/materials/<id>/edit/`  
**Status:** Fully implemented

**Item Fields:**
- Item code
- Category (e.g., Flooring, Electrical, Furniture)
- Description
- Specification (size, material, finish, model)
- Brand
- Unit (nos, sq ft, rft, sheet, kg, etc.)
- Quantity
- Kind (Standard: fixed brand/model, Variable: depends on size/material/quality)
- Work phase (A, B, C...)
- HSN/SAC code
- Notes
- Custom fields (admin-configured)

### 6.5 Material Import (Excel)
**Template:** `/projects/<id>/materials/template.xlsx`  
**Import:** `/projects/<id>/materials/import/`  
**Status:** Fully implemented

- Download Excel template
- Upload filled template
- Bulk create material items

### 6.6 Mark Item Kind
**URL:** `/materials/<id>/kind/`  
**Status:** Fully implemented

- Change item between Standard and Variable

---

## 7. PROCUREMENT MODULE

### 7.1 Vendor List
**URL:** `/vendors/`  
**Status:** Fully implemented

**Features:**
- List all vendors
- Status indicator (New/Active/Past/Blocked)
- Vendor type
- What they supply
- Contact info

### 7.2 Vendor Management
**Create:** `/vendors/new/`  
**Detail:** `/vendors/<id>/`  
**Edit:** `/vendors/<id>/edit/`  
**Status:** Fully implemented

**Vendor Fields:**
- Name
- Vendor type (Manufacturer/Dealer/Contractor/Service provider/Online seller)
- What they supply
- Contact person, phone, email
- Address, city, state
- GSTIN (validated)
- PAN (validated)
- Status (New/Active/Past vendor/Do not use)
- Found on date
- Found for (which item)
- Found by (user)
- Why they suit
- Notes
- Custom fields

**Vendor Detail Shows:**
- Basic info
- Purchase orders
- Bills
- Quotes given

### 7.3 Pricing Page
**URL:** `/projects/<id>/pricing/`  
**Status:** Fully implemented

**Features:**
- List of material items to price
- Add quotes for each item
- Compare quotes side-by-side
- Select quote for BOQ
- Past prices from other projects
- Filter by category
- Search items

### 7.4 Item Detail (Quotes)
**URL:** `/items/<id>/`  
**Status:** Fully implemented

**Features:**
- Item details
- All quotes for this item
- Landed cost comparison
- Past price matches (fuzzy matching on description)
- Add quote form

**Quote Fields:**
- Source (Online price/Past order/Vendor quotation/Web lookup)
- Vendor or seller name
- Unit price
- Price includes GST checkbox
- GST rate
- Delivery included checkbox
- Delivery charge
- Lead time (days)
- Quoted on date
- Source link (URL)
- Approximate match flag
- Notes

**Quote Calculations:**
- Unit price ex-GST (computed)
- Landed total (unit × quantity + GST + delivery)

### 7.5 Quote Selection
**URL:** `/quotes/<id>/select/`  
**Status:** Fully implemented

- Select a quote for the BOQ
- Only one quote selected per item (enforced by constraint)

### 7.6 BOQ (Bill of Quantities)
**Build:** `/projects/<id>/boq/build/`  
**Detail:** `/boq/<id>/`  
**Export:** `/boq/<id>/export.xlsx`  
**Status:** Fully implemented

**BOQ Generation:**
- Auto-generated from selected quotes
- Revision numbering (rev 1, 2, 3...)
- Markup percentage
- Notes

**BOQ Detail Shows:**
- All lines with: description, unit, quantity, rate, GST, HSN, vendor
- Totals: subtotal, GST, grand total
- Unpriced items count

**BOQ Workflow:**
| Status | Actions |
|--------|---------|
| Draft | Submit for approval |
| Pending Approval | PM approves or rejects |
| Approved | Create purchase orders |
| Rejected | Edit and resubmit |
| Superseded | View only (replaced by newer revision) |

**BOQ Approval:**
- Project manager or admin can approve
- Cannot approve your own submission
- Approval/rejection with comment
- Rejection sends it back to draft

**Excel Export:**
- Complete BOQ with all lines
- Indian number formatting (₹ lakh/crore)

### 7.7 Purchase Orders
**List:** `/projects/<id>/orders/`  
**Create:** `/projects/<id>/orders/new/`  
**Detail:** `/orders/<id>/`  
**Status:** Fully implemented

**Order Creation:**
- Select vendor
- Order date
- Expected delivery date
- Lines pre-filled from approved BOQ
- Notes

**PO Fields:**
- Auto-generated number (PO-YEAR-NNNN)
- Vendor
- Project
- Order date
- Expected date
- Status
- Lines (description, unit, quantity, rate, GST, HSN)

**PO Statuses:**
- Draft
- Sent to vendor
- Confirmed by vendor
- Partly delivered
- Delivered
- Cancelled

**PO Actions:**
- Change status
- View lines
- Link to vendor bills
- View related receipts

### 7.8 Material Requests
**Create:** `/projects/<id>/material-requests/new/`  
**Detail:** `/material-requests/<id>/`  
**Status:** Fully implemented

**Purpose:** Request broken, extra, or repair materials

**Fields:**
- Material item (optional link)
- Description of what's needed
- Quantity and unit
- Reason (Broken/damaged, More needed, For repair after handoff)
- Needed by date
- Notes

**Statuses:**
- Raised
- Accepted
- Ordered
- Delivered
- Closed
- Rejected

**Actions:**
- Procurement responds with notes
- Link to purchase order
- Update status

---

## 8. FINANCE MODULE

### 8.1 Bills Page
**URL:** `/projects/<id>/bills/`  
**Status:** Fully implemented

**Shows:**
- Vendor bills for this project
- Client payments due
- Delivery schedule items

### 8.2 Vendor Bills
**Create:** `/projects/<id>/bills/new/`  
**Detail:** `/bills/<id>/`  
**Edit:** `/bills/<id>/edit/`  
**Status:** Fully implemented

**Bill Fields:**
- Vendor
- Purchase order (optional link)
- Bill number
- Bill date
- Due date
- Place of supply (state - determines CGST+SGST vs IGST)
- Notes

**Bill Lines:**
- Description
- HSN/SAC
- Quantity, unit
- Rate (excl. GST)
- GST rate (0%, 0.25%, 3%, 5%, 12%, 18%, 28%)
- Tax split (Auto/Intra-state/Inter-state)
- Computed: taxable, CGST, SGST, IGST

**Bill Statuses:**
- Received
- Verified
- Payment requested
- Partly paid
- Paid
- Disputed

**Bill Actions:**
| Action | Who | Effect |
|--------|-----|--------|
| Verify | Procurement | Moves to verified |
| Request payment | Procurement | Moves to payment requested |
| Record payment | Finance | Adds payment record |

### 8.3 Bill Payments
**URL:** `/bills/<id>/pay/`  
**Status:** Fully implemented

**Payment Fields:**
- Paid on date
- Amount
- Mode (NEFT/RTGS/IMPS/UPI/Cheque/Cash/Other)
- Reference (UTR/cheque number)
- Notes
- Proof file attachment

**Features:**
- Multiple payments allowed per bill
- Auto-updates bill status (part paid/paid)
- Tracks balance remaining

### 8.4 Client Payments
**Create:** `/projects/<id>/client-payments/new/`  
**Edit:** `/client-payments/<id>/`  
**Status:** Fully implemented

**Fields:**
- Description (milestone/invoice)
- Invoice number
- Amount due (incl. GST)
- Due date
- Received amount
- Received on date
- Mode
- Reference
- Notes

**Statuses (auto-computed):**
- Pending (nothing received)
- Partly (some received)
- Received (full amount)

### 8.5 Transactions Ledger
**URL:** `/ledger/`  
**Status:** Fully implemented

- All payments to vendors
- Filterable by vendor, project, date range
- Shows: date, vendor, bill, amount, mode, balance

---

## 9. EXECUTION MODULE

### 9.1 Execution Page
**URL:** `/projects/<id>/execution/`  
**Status:** Fully implemented

**Shows:**
- Work phases (A, B, C...)
- Delivery schedule
- Material receipts
- Site updates

### 9.2 Work Phases
**Create:** `/projects/<id>/work-phases/new/`  
**Edit:** `/work-phases/<id>/`  
**Status:** Fully implemented

**Phase Fields:**
- Letter (A, B, C...)
- Name
- Planned start/end dates
- Actual start/end dates
- Status (Planned/In progress/Done)
- Progress percentage
- Weekly target notes
- Notes

**Features:**
- Apply from template (bulk create phases)
- Late indicator when past planned end

### 9.3 Work Phase Templates
**Status:** Fully implemented (Settings)

- Name
- Phases list (one per line: Name | weeks)
- Active flag

### 9.4 Delivery Schedule
**Create:** `/projects/<id>/schedule/new/`  
**Edit:** `/projects/<id>/schedule/<id>/`  
**Status:** Fully implemented

**Fields:**
- Work phase
- Material item (optional)
- PO line (optional)
- Description
- Quantity, unit
- Due date
- Custom/fabrication flag
- Notes

**Shows:**
- Received quantity (from receipts)
- Due/overdue indicator

### 9.5 Material Receipts
**Create:** `/projects/<id>/receipts/new/`  
**Detail:** `/receipts/<id>/`  
**Status:** Fully implemented

**Fields:**
- Scheduled delivery (optional link)
- PO line (optional link)
- Description
- Quantity received
- Received on date
- Condition (Good/Some damaged/Short supply)
- Reported by (on-site manager - employee without login)
- Notes
- Confirmed flag (proof attached)
- Proof photos

### 9.6 Site Updates
**Create:** `/projects/<id>/updates/new/`  
**Detail:** `/updates/<id>/`  
**Status:** Fully implemented

**Update Types:**
- Daily site photos
- Weekly progress video
- Progress note
- Problem on site

**Fields:**
- Kind
- Work phase
- Reported by (on-site manager)
- Notes
- Submitted flag
- Files attached

### 9.7 My Tasks
**URL:** `/tasks/`  
**Status:** Fully implemented

**Features:**
- List of tasks assigned to current user
- Status filters
- Due date indicators
- Overdue highlighting
- Given tasks (tasks you assigned to others)
- Open task count in sidebar

### 9.8 Task Detail
**URL:** `/tasks/<id>/`  
**Status:** Fully implemented

**Task Types:**
- Generic (mark done manually)
- Site photos (done by photo update)
- Progress video (done by video update)
- Proof of delivery (per due delivery)
- Client payment confirmation
- Verify handoff report
- Care review

**Task Fields:**
- Title
- Description
- Assignee
- Role
- Due at
- Status (Open/Done/Cancelled)
- Done at
- Note
- Flagged as issue
- Link to work location
- Handoff key (for automatic tasks)
- Assigned by (for manual tasks)

**Task Actions:**
- Mark done (if not a handoff task)
- Cancel (assigner/admin only)
- Open the work (link to where work is done)

### 9.9 Project Tasks
**URL:** `/projects/<id>/tasks/`  
**Status:** Fully implemented

- All tasks for a project
- "+ Assign task" button (PM/admin only)

### 9.10 Task Assignment
**URL:** `/projects/<id>/tasks/new/`  
**Status:** Fully implemented

- Assignee (from project team)
- Title
- Description
- Due date/time
- Files attached later

**Who Can Assign:**
- Admin (any project)
- Project manager (their own projects)

### 9.11 Issues (Flagged Tasks)
**URL:** `/issues/`  
**Status:** Fully implemented

- List of overdue tasks flagged to admin
- Shows: task, project, assignee, hours late

---

## 10. CLOSEOUT MODULE

### 10.1 Handoff Page
**URL:** `/projects/<id>/handoff/`  
**Status:** Fully implemented

**Shows:**
- Handoff report status
- Report data when generated
- Care items (post-handoff)

### 10.2 Handoff Report
**Generate:** `/projects/<id>/handoff/start/`  
**Actions:** `/projects/<id>/handoff/action/`  
**Status:** Fully implemented

**Report Contents (auto-generated):**
- Project details
- Team assignments with dates
- Purchases by vendor
- Vendors found for this project
- Work phases with progress
- Deliveries received
- Files attached
- Snags resolved

**Report Workflow:**
| Status | Who Acts | Actions |
|--------|----------|---------|
| Draft | Execution manager | Add notes, Submit |
| Submitted | Client care (Closeout) | Verify or Return |
| Verified | Project manager | Approve |
| Approved | - | Final, download PDF |

**Exports:**
- PDF (`/projects/<id>/handoff/print/`)
- Excel (`/projects/<id>/handoff/report.xlsx`)

### 10.3 Care Items
**Create:** `/projects/<id>/care/new/`  
**Edit:** `/care/<id>/`  
**Status:** Fully implemented

**Purpose:** Track post-handoff items

**Care Types:**
- Warranty issue
- Maintenance
- Payment catch-up
- Change request

**Fields:**
- Kind
- Title
- Description
- Reported on date
- Due date
- Status (Open/In progress/Resolved/Closed)
- Resolution notes
- Resolved on date

### 10.4 Project Close
**URL:** `/projects/<id>/close/`  
**Status:** Fully implemented

- Mark project as closed
- Requires approved handoff report

### 10.5 Maintenance Page
**URL:** `/projects/<id>/maintenance/`  
**Status:** Fully implemented

- Set maintenance end date
- Mark client paid in full
- View care items

---

## 11. SNAGS MODULE

### 11.1 Project Snags
**URL:** `/projects/<id>/snags/`  
**Status:** Fully implemented

- List of snags for project
- Create new snag
- Filter by status

### 11.2 My Snags
**URL:** `/snags/`  
**Status:** Fully implemented

- Snags assigned to current user
- Filter by status
- Overdue highlighting

### 11.3 Snag Management
**Create:** `/projects/<id>/snags/new/`  
**Detail:** `/snags/<id>/`  
**Update:** `/snags/<id>/update/`  
**Status:** Fully implemented

**Snag Fields:**
- Title
- Description
- Priority (Low/Medium/High/Critical)
- Due date
- Raised by
- Assigned to (must be on project team)

**Snag Statuses:**
- Raised
- Acknowledged
- In progress
- Fixed (to verify)
- Verified
- Closed

**Snag Events:**
- Status changes with timestamp
- Comments added
- Actor recorded

**Who Can Raise:**
- Admin (any project)
- PM (their projects)

**Who Can Be Assigned:**
- Only project team members

---

## 12. WORK REQUESTS MODULE

### 12.1 Request List
**URL:** `/requests/`  
**Status:** Fully implemented

- All work requests user can see
- Filter by status

### 12.2 New Request
**URL:** `/requests/new/`  
**Status:** Fully implemented

**Fields:**
- Project (optional - empty for tender stage)
- Phase
- Service (from configured services)
- Provider (auto or selected)
- Title (what is needed)
- Details
- Deadline
- Files attached

### 12.3 Request Detail
**URL:** `/requests/<id>/`  
**Status:** Fully implemented

- Full request info
- Event history
- Update status
- Add comments

### 12.4 Request Statuses
- Sent
- Accepted
- In progress
- Delivered
- Change requested
- Closed

### 12.5 Project Requests
**URL:** `/projects/<id>/requests/`  
**Status:** Fully implemented

- All requests for a project

### 12.6 Provider Portal
**Home:** `/provider/`  
**Request:** `/provider/requests/<id>/`  
**Status:** Fully implemented

- Separate view for external providers
- See only their requests
- Update status, add comments
- Fenced access (cannot see other pages)

### 12.7 Provider Logins
**URL:** `/settings/provider-logins/`  
**Status:** Fully implemented

- Manage logins for external providers
- Link user to provider company

---

## 13. FILES MODULE

### 13.1 File Attachment
**Status:** Fully implemented

Files attach to records throughout the system:
- Tenders
- Vault documents
- Drawings
- BOQs
- Purchase orders
- Bills (payment proof)
- Material receipts
- Site updates
- Snags
- Work requests
- Tasks

### 13.2 File Types Supported
| Type | Extensions | Preview |
|------|-----------|---------|
| Image | jpg, jpeg, png, gif, webp, bmp, svg | Original |
| Video | mp4, mov, m4v, webm | Original |
| PDF | pdf | Original |
| Spreadsheet | xlsx, xlsm, csv | Converted |
| Document | doc, docx, odt, rtf, ppt, pptx, odp, xls, ods | Converted |
| CAD | dxf, dwg | Converted |
| CorelDRAW | cdr, cdt, cmx | None (download only) |
| Other | * | None (download only) |

### 13.3 Upload System
**Status:** Fully implemented

- Resumable uploads via Uppy
- Maximum file size: 2 GB
- Direct upload to MinIO (S3)
- Presigned URLs (15-minute validity)
- Multi-file upload support

**Upload Endpoints:**
- `/files/upload/start/` - Initialize upload
- `/files/upload/sign/` - Get signed URL
- `/files/upload/parts/` - Handle multipart
- `/files/upload/complete/` - Finalize
- `/files/upload/abort/` - Cancel
- `/files/upload/resolve/` - Conflict resolution

### 13.4 File Versioning
**Status:** Fully implemented

- Every upload creates a new version
- Versions never overwrite
- Version history preserved
- Access version detail, download any version

### 13.5 File Detail Page
**URL:** `/files/<id>/`  
**Status:** Fully implemented

- File name
- Version history
- Preview (where available)
- Download links
- Remove file option

### 13.6 Preview Generation
**Status:** Fully implemented

- Background worker processes previews
- Converts documents via LibreOffice
- Converts CAD via LibreDWG
- Preview states: Original, Pending, Ready, Failed, None

### 13.7 File Access Control
**Status:** Fully implemented

- Files inherit permissions from parent record
- Registry maps record types to access rules
- Vault files: admin + bid officer only

---

## 14. REPORTS MODULE

### 14.1 Reports Index
**URL:** `/reports/`  
**Status:** Fully implemented

List of 9 available reports

### 14.2 Report View
**URL:** `/reports/<slug>/`  
**Status:** Fully implemented

**Common Features:**
- Project filter
- Date range filter
- Table display
- Summary statistics
- Excel export

### 14.3 Available Reports

**1. Projects by Phase and Status** (`projects`)
- Columns: Code, Project, Client, Status, Current phase(s), Created
- Summary: By phase, By status

**2. Tender Pipeline** (`tenders`)
- Columns: Tender, Organisation, State, Est. value, Closes, Status, Project
- Summary: Pipeline counts by stage

**3. Overdue Tasks and Issue Flags** (`overdue`)
- Columns: Project, Task, Person, Role, Was due, Flagged, Hours late
- Summary: Total overdue, Flagged as issues

**4. Open and Overdue Snags** (`snags`)
- Columns: Project, Snag, Priority, Assigned to, Raised by, Due, Status, Days overdue
- Summary: By person, By project

**5. Pending Approvals** (`approvals`)
- Columns: What, Project, Item, Submitted by, Since
- Summary: Waiting counts by type

**6. Procurement Spend** (`spend`)
- Columns: Vendor/Project, Taxable, CGST, SGST, IGST, Total, Paid, Pending
- Group by: Vendor or Project
- Note: From recorded vendor bills

**7. Deliveries Due vs Received** (`deliveries`)
- Columns: Project, Work phase, Scheduled, Due by date, Fully received, Due but not received

**8. Request Work Status** (`requests`)
- Columns: Request, Service, Project, Provider, Asked by, Asked on, Deadline, Status
- Summary: Status counts

**9. Per-Person Workload** (`workload`)
- Columns: Person, Roles, Tasks assigned, Done, Pending, Late, Open snags, Last task done
- Click person for detailed task list

### 14.4 Data Export
**URL:** `/export/`  
**Status:** Fully implemented

- Admin only
- Exports all data as ZIP
- One Excel workbook per app (one sheet per table)
- Files manifest (keys only; use CLI command for actual files)

---

## 15. SETTINGS AND CONFIGURATION

### 15.1 Settings Index
**URL:** `/settings/`  
**Status:** Fully implemented

Admin-editable settings:
1. Custom form fields (Tender, Vendor, Material item)
2. Task templates
3. Work phase templates
4. Tender document checklists
5. Tender search criteria
6. Request Work services
7. Service providers

### 15.2 Custom Form Fields
**Status:** Fully implemented

Add custom fields to:
- Tender form
- Vendor form
- Material item form

**Field Types:**
- Text
- Long text
- Number
- Date
- Choice (dropdown)
- Yes/No

**Field Properties:**
- Key (internal name)
- Label
- Field type
- Choices (for choice type)
- Required flag
- Order
- Active flag

### 15.3 Task Templates
**Status:** Fully implemented

- Name
- Description
- Role (who gets it)
- Project phase (when active)
- Frequency (Daily/Weekly/Once)
- Weekday (for weekly)
- Due time
- Kind (generic, site photos, video, etc.)
- Requires proof flag
- Active flag

### 15.4 Work Phase Templates
**Status:** Fully implemented

- Name
- Phases (one per line: Name | weeks)
- Active flag

### 15.5 Checklist Templates
**Status:** Fully implemented

- Name
- Items (one document per line, * prefix = optional)
- Active flag

### 15.6 Tender Search Profiles
**Status:** Fully implemented

- Name
- States/regions
- Min/max tender value
- Max security deposit
- Deadline requirements
- Project duration
- Preferred organisations
- Eligibility limit
- Tender preference
- Tenders to exclude
- Active flag

### 15.7 Services (Request Work)
**Status:** Fully implemented

- Name
- Description
- Phases offered in
- Provider (who does it)
- Active flag

### 15.8 Providers
**Status:** Fully implemented

- Name
- Contact person
- Email
- Phone
- Active flag

---

## 16. AUTOMATIC HANDOFF ENGINE

**Location:** `execution/handoff.py`  
**Status:** Fully implemented

### How It Works
When one person finishes a step, the next person's task appears automatically. Tasks close themselves when the step is complete.

### Handoff Chain

**Tender Stage:**
1. Tender sent for review → Bid officer reviews
2. Approved → Admin picks the project team
3. Filing → Bid officer files
4. Submitted + closed → Bid officer records result

**Design to BOQ:**
1. Architect issues drawings
2. Interior designer issues drawings
3. Estimator builds material list
4. Procurement prices and sends BOQ
5. PM approves BOQ

**After BOQ Approval:**
1. Procurement places orders
2. PM sets up work phases

**Execution to Handoff:**
1. All work phases done → Execution manager reports handoff
2. Client care verifies → PM approves

**Bills and Requests:**
- Vendor bills: Received → Verify (Procurement) → Request payment (Procurement) → Pay (Finance)
- Material requests: Raised → Accept/Order/Deliver (Procurement)

### Handoff Task Behavior
- Opens the page where work is done (no manual "mark done")
- Closes automatically when step completes
- If nobody holds a role, goes to admin
- 2-day default due period (`HANDOFF_DUE_DAYS`)
- Runs on every relevant record save
- Runs every 5 minutes via background job

---

## 17. BACKGROUND JOBS

**Worker:** `manage.py run_worker`  
**Status:** Fully implemented

### Registered Jobs

| Job | Frequency | Function |
|-----|-----------|----------|
| `generate_tasks` | 1 hour | Create recurring tasks from templates |
| `flag_overdue` | 30 minutes | Flag late tasks to admin/PM |
| `handoff_sync` | 5 minutes | Reconcile handoff tasks |
| `vault_expiry` | Daily | Warn about expiring vault documents |

### Job Infrastructure
- `JobRun` model tracks last run time and result
- Jobs run only if enough time has passed
- Results shown in admin

---

## 18. FEATURE STATUS SUMMARY

### Fully Implemented ✓
- Authentication and login system
- First-run setup wizard
- Position and permission system
- Employee management
- Login request workflow
- Activity and access logging
- Dashboard with KPIs
- Project management
- Tender workflow (find → file → win/lose)
- Document vault
- Drawing management
- Material list with Excel import
- Vendor management
- Quote comparison and selection
- BOQ generation and approval
- Purchase orders
- Vendor bills with GST calculation
- Bill payments
- Client payments
- Material receipts
- Site updates
- Work phases with templates
- Delivery scheduling
- Task system (manual and automatic)
- Handoff engine
- Handoff report generation
- Care items
- Snag management
- Work requests with provider portal
- File uploads with versioning
- Preview generation
- All 9 reports
- Data export
- Settings management
- Notification system (dashboard only)

### Partially Implemented / Known Limitations
- "Own work only" scope equals "assigned projects only" (same behavior)
- CorelDRAW files have no preview
- CAD preview: 2D only, zoom/drag, no layers, very new DWG may not convert
- Past-price matching uses fuzzy text (differently worded items missed)
- No PDF for purchase orders or client invoices
- No GST returns or tax invoice generation
- No email or WhatsApp notifications
- No idle timeout/auto-logout
- No hosting/HTTPS (out of scope)
- No backup system built-in
- Roles are fixed in code
- Worker must be running manually
- CDN dependency for frontend assets

### Not Implemented (Documented as Future)
- WhatsApp notifications (on hold)
- Multi-firm/tenant support
- Email notifications
- Mobile app
- API for external integrations

---

## 19. KNOWN LIMITATIONS

1. **First-run security**: The first visitor to an empty system becomes admin. Set up immediately and never leave `/setup/` reachable.

2. **Passwords visible**: Passwords are visible while typing (TextInput widget, not PasswordInput).

3. **Worker dependency**: Background worker must be running for:
   - File previews
   - Recurring tasks
   - Overdue flags
   - Handoff sync
   - No warning if it stops

4. **CDN dependency**: Frontend requires internet for:
   - Bootstrap CSS/JS
   - Bootstrap Icons
   - Google Fonts (Inter)
   - HTMX

5. **File size**: Maximum 2 GB per file upload

6. **CAD previews**: 2D only, zoom and drag, no layer switching

7. **CorelDRAW**: Upload/download only, no preview

8. **Browser testing**: Not tested on actual phones or with 1GB+ videos over mobile data

9. **Roles fixed**: Adding new roles requires code changes

10. **Preview process**: Runs on same machine, 3-minute limit, not containerized

---

*Document generated by analyzing the complete codebase. All features verified through model, view, URL, and template inspection.*
