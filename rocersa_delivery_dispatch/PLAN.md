# Rocersa Delivery Dispatch — Scaffold Plan

`date: 2026-12-15` · branch `feature/delivery-dispatch` (odoo repo, from
`origin/production`) · status: **plan for review, no module code written yet**

**Goal:** add an internal last-mile delivery workflow on top of Odoo 19
Enterprise — an **Internal** carrier, a **Pending** screen for ready internal
OUT orders, and mixed-company AU delivery runs using Stock Transport
(`stock_fleet_enterprise`).

**Architecture:** extend native `stock.picking.batch` as the delivery run and
`stock.picking` as the stop; use `fleet.vehicle` for the vehicle and driver;
keep `stock_fleet_enterprise`'s map, routing and gantt views. Relax the
single-company batch constraint **only** for one configured AU shared-yard
company tree. No new run model and no Field Service dependency.

**Module:** `rocersa_delivery_dispatch` · Odoo 19.0 · version `19.0.1.0.0` ·
depends `stock_fleet_enterprise`, `stock_delivery` · license `AGPL-3` ·
category `Rocersa/Inventory` · `application: False`.

---

## 1. Decisions in this scaffold

| # | Decision | Detail |
|---|---|---|
| D1 | Extend batch for mixed-company runs | Use `stock.picking.batch` as the run; override its company checks for the shared-yard tree instead of adding `rocersa.delivery.run`. |
| D2 | Explicit shared-yard scope | Add `delivery_shared_yard` boolean on `res.company` (set on the parent). Helper returns that root + all branches under it. No hard-coded AUC/AUG company names. |
| D3 | Internal carrier is flagged, not named | Add `is_internal_delivery` boolean on `delivery.carrier`. Create one **Internal Delivery** carrier, unpublished from websites. `Collect` and `Packing and strapping fee` stay unflagged. |
| D4 | Pending is derived, not stored | Pending = ready internal OUT pickings with no batch. Native `assigned` state; confirm whether partial availability is acceptable or require all moves reserved. |
| D5 | Run company is the shared-yard root | Mixed batches belong to the root company; `picking_type_id` is left empty on mixed runs, and dock rewriting is skipped for them. |
| D6 | Validate OUT on delivery completion | Batch/run validation marks stops done. Confirm whether OUT should validate on **departure** instead (existing `action_gabion_dispatch` pattern); if so, add a departure timestamp/status before phase 1. |
| D7 | No route optimiser | `batch_sequence` defaults to postcode sort; dispatcher reorders manually on the Enterprise map. Optimisation is a later phase. |

---

## 2. Planned module layout

```text
rocersa_delivery_dispatch/
  __init__.py
  __manifest__.py
  models/
    __init__.py
    res_company.py
    delivery_carrier.py
    stock_picking.py
    stock_picking_batch.py
  views/
    delivery_carrier_views.xml
    stock_picking_views.xml
    stock_picking_batch_views.xml
    menus.xml
  security/
    delivery_security.xml
  data/
    delivery_carrier_data.xml          # optional, after the delivery product is chosen
  tests/
    __init__.py
    test_delivery_dispatch.py
  PLAN.md                              # this file
```

No concrete models are planned, so no `ir.model.access.csv` is required unless
phase 1 adds one (e.g. a delivery stop detail model). If a concrete model is
added, add the ACL file and mirror `stock.group_stock_user` access.

---

## 3. Scaffold tasks

### Task 1: Module skeleton and manifest

**Files:** create `__init__.py`, `__manifest__.py`, `models/__init__.py`,
`tests/__init__.py`.

- Version `19.0.1.0.0`; bump on every later change.
- `depends`: `["stock_fleet_enterprise", "stock_delivery"]`.
  `stock_fleet_enterprise` brings `stock_fleet`, `fleet`,
  `stock_picking_batch`, `web_gantt`, `web_map`; `stock_delivery` brings
  `sale_stock`, `delivery`.
- Data list ordered: security, views, menus, optional data XML.
- Import model files once created; keep `tests/__init__.py` importing the test
  module.

**Verify:** module appears as installable in Apps on stage; installing it
installs/activates `stock_fleet`, `stock_fleet_enterprise` and dependencies.
Do not install on production until staging is verified.

### Task 2: Shared-yard company scope

**Files:** create `models/res_company.py`, inherit `res.company`.

- Add `delivery_shared_yard = fields.Boolean(...)`.
- Add helper on `res.company`:
  `_get_delivery_shared_company_ids()` returns the flagged root company and all
  descendants (`child_of root.id`), limited to companies in
  `self.env.user.company_ids`.
- Add helper `_delivery_company_is_in_shared_yard(company)` or equivalent for
  use by picking/batch checks.
- Keep the flag on the parent only; branches inherit membership through the
  parent path, not their own flag.

**Test:** root + two branches returns all three; an unrelated company is not
returned; a user without access to one branch does not get its id.

### Task 3: Internal carrier flag and configuration

**Files:** create `models/delivery_carrier.py`, `views/delivery_carrier_views.xml`,
`data/delivery_carrier_data.xml` (optional/commented in plan).

- Add `is_internal_delivery = fields.Boolean("Internal Delivery")`.
- Add the field to carrier form/list/search views near the provider fields.
- Configuration task (not necessarily data XML):
  - create the delivery product, company blank (consistent with the AU delivery
    products invariant);
  - create carrier **Internal Delivery**, `delivery_type='fixed'`, price 0 or
    the intended internal freight product, tick `is_internal_delivery`;
  - set `website_ids` empty / unpublished so it cannot be chosen on the
    websites, while remaining active for staff on quotations and pickings.
- Explicitly leave **Collect** (customer pickup) and **Packing and strapping
  fee** unflagged.

**Test:** pending selection matches only the flagged carrier; `Collect` and
`Packing and strapping fee` never enter the internal queue.

### Task 4: Picking eligibility and Pending screen

**Files:** create `models/stock_picking.py`, `views/stock_picking_views.xml`,
`views/menus.xml`.

- Computed fields on `stock.picking` (non-stored unless a stored field is
  needed for grouping/export):
  - `is_internal_delivery`: outgoing, destination usage customer, carrier
    flagged internal, company in shared-yard scope (or any company if the
    carrier is internal? keep scope explicit).
  - `delivery_pending`: `state == 'assigned'`, `not batch_id`,
    `is_internal_delivery`, not done/cancel.
  - `delivery_run_id` related alias to `batch_id` if the UI label needs it.
- Add a **Delivery → Pending** action with domain matching ready internal OUT
  pickings not in a batch. List columns: order/origin, customer, destination
  address/city/postcode, carrier, scheduled date, ready age, weight/volume,
  company. Kanban card for dispatcher triage.
- Add a **Create run** button/wizard path from selected pending pickings; phase 1
  can use a server action that creates a shared batch with the selected
  pickings (see Task 5), defaulting to vehicle/driver later on the form.
- Existing `gabion_store_location_id` / In Cage badge stays; storing in a bay
  under Output keeps the picking Ready and therefore still pending until
  batched.

**Test:** internal ready OUT with no batch is pending; once batched it leaves
pending; waiting/confirmed/done/cancelled, external carrier, non-outgoing, and
batch-assigned pickings are excluded; carrier change flips eligibility.

### Task 5: Batch as a shared-yard run

**Files:** create `models/stock_picking_batch.py`, `views/stock_picking_batch_views.xml`.

- Determine shared-run mode from `company_id.delivery_shared_yard`.
- Overrides on `stock.picking.batch`:
  - `allowed_picking_ids`: include outgoing pickings whose company is in the
    shared-yard tree (same states/company rules as core); keep the
    `picking_type_id` filter when a specific type is set, drop it for mixed
    runs.
  - `_sanity_check()`: accept pickings allowed by the shared-yard rule.
  - `_check_company()`: allow `picking_ids` from shared-yard branches; keep all
    other company checks (e.g. `user_id`, vehicle where applicable).
  - `has_dispatch_management`: `True` for shared-yard batches even with
    `picking_type_id` empty, so Stock Transport fields show.
  - `_prepare_name()` / create: custom run sequence (e.g. `RUN/26/0001`) for
    shared batches; leave native single-company names unchanged.
  - `_set_moves_destination_to_dock()`: no dock rewrite for mixed runs; leave
    each picking in its own warehouse output/cage. Single-company batches keep
    native dock behaviour.
  - `action_done()`: process pickings grouped by `picking.company_id`, calling
    `button_validate()` with each company's context (`with_company` plus
    `allowed_company_ids` containing the affected companies) so sequences,
    quants, emails and backorders run in the right company. Preserve core
    empty/backorder handling as closely as possible.
  - Map/Gantt: `action_picking_map_view` needs no change (filters by picking
    ids); adjust gantt grouping/colour or add a custom `delivery_yard` field if
    mixed batches with empty `picking_type_id` group poorly.
- Remember: `picking_type_id` stays empty for mixed runs; all picks still carry
  their own company, picking type, carrier and moves.

**Test:** mixed AUC + AUG outgoing pickings can be added to a root-company
batch; sanity check passes; a pick from an unrelated company is still rejected;
confirm/done validates both branches and moves stock; single-company standard
batches continue to reject cross-company pickings.

### Task 6: Security and record rules

**Files:** create `security/delivery_security.xml`.

- Users need access to both AU companies (and the shared root) to see and
  validate mixed runs. Do not silently broaden access beyond a user's allowed
  companies.
- Add/adjust a `stock.picking.batch` rule for shared-yard batches so a user
  with access to a branch can see a root-company run when appropriate, scoped
  to the shared-yard tree. Keep the core multi-company rule effective for all
  other batches.
- Check `stock.picking`, `stock.move`, `stock.move.line` record rules during
  validation: the action must have all affected companies in
  `allowed_company_ids`; never use `sudo()` to bypass permissions for a normal
  dispatcher.
- Menu groups: dispatcher uses `stock.group_stock_user`; driver view can be a
  later custom group or filtered by vehicle driver's partner/user. Fleet users
  need read access to vehicles if they manage drivers.

**Test:** dispatcher with root + both branches sees Pending and the shared run;
dispatcher without one branch cannot see or validate that branch's pickings;
unrelated company users cannot pull sibling pickings.

### Task 7: Views, menus, and Stock Transport UX

**Files:** `views/stock_picking_batch_views.xml`, `views/menus.xml`,
`views/stock_picking_views.xml`.

- Add a top-level **Delivery** menu (or under Inventory) with:
  - **Pending** — ready internal OUT pickings, no batch.
  - **Runs** — `stock.picking.batch` filtered to shared-yard/internal runs,
    list + kanban + gantt + map as provided by Stock Transport Enterprise.
  - **My deliveries** (optional phase 1.5) — runs/stops filtered by the current
    user's partner as vehicle driver (or by `user_id`).
- On the batch form inherit `stock_fleet.stock_picking_batch_form`:
  - show vehicle, driver, capacity, scheduled date/end date;
  - show company/yard;
  - hide or restrict dock for mixed runs;
  - keep the Map button and Validate flow; label batch "Delivery Run" where
    practical without renaming core fields.
- On picking form/list: show internal-delivery/pending/run fields and carrier
  flag where helpful.

**Test:** menu actions load without XML validation errors; pending list/kanban
opens; run form shows Stock Transport fields for a shared batch; map opens with
the batch's picking IDs; gantt loads.

### Task 8: Staging configuration and verification

**Prerequisites on staging:**

1. Install standard modules: Fleet, Batch Transfers, Stock Transport, Stock
   Transport Enterprise (bridge auto-installs with `web_map`/`web_gantt`).
2. Verify `res.company` branches: parent + Corten AU + Gabion1 AU (parent
   hierarchy is immutable once written in Odoo 19; verify it is already set).
3. Set `delivery_shared_yard` on the parent.
4. Configure vehicle: model, category max weight/volume, assigned driver;
   check product weights/volumes for the AU catalogue (capacity percentages are
   empty/misleading if product weight/volume is 0).
5. Create the Internal Delivery carrier and unpublish it from websites.
6. Enable `dispatch_management` on both AU OUT picking types (AUC and AUG) and
   configure Mapbox token under Settings → Map Routes.
7. Geocode clean AU delivery partners: existing `partner_latitude` values at
   `-24.7761086, 134.7550000` are fallback/centroid values and poison routing.

**Manual verification:**

- Confirm an order whose carrier is Internal; pay/release delivery so PICK +
  OUT exist; validate PICK so OUT is Ready; confirm it appears in Pending.
- Create a run with one AUC and one AUG order; assign vehicle/driver; check
  map order and capacity; validate the run; both pickings Done; stock moved in
  each company; run Done.
- Confirm Collect orders never appear in Pending.
- Confirm a standard non-shared batch still cannot mix companies.

### Task 9: Automated tests

**File:** `tests/test_delivery_dispatch.py`, `@tagged("post_install", "-at_install")`.

Cover:
- carrier flag + pending domain (including external/collect/packing fee);
- pending switches off once batched, done, cancelled, or assigned to a batch;
- shared-yard helper (root + descendants, unrelated company excluded, user
  access respected);
- mixed batch eligibility + `_sanity_check`;
- unrelated company still rejected;
- confirm + validate mixed batch across two companies with mocked/created
  stock moves and locations (create companies/warehouses/picking types per
  company in setup; use a parent company and branches);
- sequence naming for shared runs and unchanged native naming;
- access rules for a user missing one branch;
- single-company batch regression.

Run tests on staging with `--test-tags /rocersa_delivery_dispatch` (no local
runner per `odoo/AGENTS.md`). Push only when ready to trigger a staging build.

---

## 4. Key implementation notes

**Shared-yard helper shape:**

```python
def _get_delivery_shared_company_ids(self):
    roots = self.sudo().search([("delivery_shared_yard", "=", True)])
    if not roots:
        return self.browse()
    companies = self.sudo().search([("id", "child_of", roots.ids)])
    return companies & self.env.user.company_ids
```

**Pending domain shape:**

```python
[
    ("picking_type_code", "=", "outgoing"),
    ("location_dest_id.usage", "=", "customer"),
    ("carrier_id.is_internal_delivery", "=", True),
    ("state", "=", "assigned"),
    ("batch_id", "=", False),
]
```

plus shared-yard company filter.

**Batch eligibility shape:** override `_compute_allowed_picking_ids` so a
shared-yard batch searches allowed states in `company_id in shared_tree_ids`
instead of `company_id = batch.company_id`; leave non-shared batches with the
core exact-company domain.

**Record rule shape:** relative to `company_ids` context, allow a batch if its
company is in the shared tree and the user has access to the relevant branch;
test both read and write/validate. Do not use `sudo()` inside validation.

**Validation shape:** group pickings by `company_id`; for each group call
`pickings.with_company(company).with_context(allowed_company_ids=allowed).button_validate()`;
check `env.user.company_ids` covers the group; collect results/actions and
return the core shape (including backorder wizards if any).

---

## 5. Risks and gotchas

- `stock_fleet` attrs `has_dispatch_management` to `picking_type_id`; a mixed
  run with no picking type will hide vehicle/capacity fields unless overridden.
- `stock_fleet._set_moves_destination_to_dock()` writes one company's dock onto
  all moves; must be skipped for mixed runs.
- Batch form/report headers use the batch company; per-picking delivery slips
  keep their own company branding. Decide whether the run report should list
  each stop's company.
- Gantt default grouping is `picking_type_id,dock_id`; empty type on mixed runs
  needs a grouping/colour adjustment for a clean board.
- Odoo 19 company hierarchy `parent_id` is write-once/immutable; verify the
  hierarchy before configuring the flag.
- Mapbox routing is not route optimisation; 25-point limit; stored partner
  coordinates are trusted.
- Existing `stock_fleet` filters include suspicious “Tomorrow / Next 7 Days”
  domains and only sort by zip on create; avoid depending on them for the
  delivery workflow.
- Existing custom `gabion_cut.action_gabion_dispatch` validates OUT at
  departure; reconcile any new delivery completion step with that behaviour so
  stock is not validated twice or at the wrong time.
- `sale_pick_on_payment` creates the pick only when released; Pending must not
  imply paid — it only means the OUT is Ready.

---

## 6. Open questions before coding Tasks 4–6

1. **Ready** — accept native `state == 'assigned'` (includes partial stock) or
   require every move fully reserved?
2. **Validation timing** — validate OUT when the run leaves the yard, or when
   the delivery completes? (Recommend completing, with a separate departed
   marker if needed.)
3. **Internal carrier** — exact name, delivery product/price, and whether it
   must be hidden from all websites (it should be).
4. **Mixed-run scope** — is the shared root the AU parent only, and are there
   any other branches under it that must not share the yard?
5. **Proof of delivery** — phase 1 or later (photo/signature/note on the
   stop)?

---

## 7. Verification commands

From the odoo worktree:

```bash
# view XML validation (when views exist)
uv run --with lxml python scripts/odoo-view-validate.py rocersa_delivery_dispatch/views/*.xml
# python compile (when py files exist)
python3 -m py_compile rocersa_delivery_dispatch/models/*.py
# staging build / tests after commit+push to feature/delivery-dispatch
# odoo.sh build runs; staging shell test-tags /rocersa_delivery_dispatch
```
