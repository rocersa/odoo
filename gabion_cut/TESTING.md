# Gabion cut → Odoo MRP: staging test

**Branch:** `work/run-the-first-gabion-cut-plan-to-odoo-mrp-staging-experiment`
**Repo:** `rocersa/odoo`
**Environment:** pushing the branch makes odoo.sh build it. Open the branch's
build from odoo.sh (Branches → this branch → *Connect*). The URL is
`<project>-<branch>-<build>.dev.odoo.com`. This is a branch preview, not
production.

**Staging only.** Do not install this on production.

## What this proves

The design Harry set on 2026-11-27: manufacturing is visible, nothing
auto-validates, the MO belongs to the pick's PO, the pick waits while the MO is
open, and the panel remainder is an offcut. The global-demand bias plans two
open picks against one panel.

## Steps

1. **Install.** Apps → search **Gabion Cut** → **Install**.
   The **Gabion Cut Plan** company setting turns on for `Gabion%` companies on
   install (Settings → Gabion Cut); it stays off for Corten companies, where the
   cut buttons, tab and planner are hidden.
2. **Load the data.** Manufacturing → **Gabion Cut** → **Staging demo** →
   **Load test data**.
   Expect: *174 stocktake rows set at <location>; orders GAB-CUT-10194,
   GAB-CUT-OFFCUT, GAB-CUT-DEMO-A/B ready.*
   This loads the reconciled 2026-10-29 AU panel count (41,846 panels) and
   creates the demo parts, orders and picks. The loader uses **Gabion1 AU**
   when the build has it (a production-clone staging build, so `AUG/Stock`);
   on an empty branch build it uses the current company and names its stock
   location in the message.
   The production guards are active on a clone build: `sale_shipping_guard`
   blocks a physical order with no carrier, and `sale_pick_on_payment` holds the
   delivery until payment. The loader sets a zero-cost **Gabion Cut Demo**
   delivery method and releases the delivery by hand, so the demo picks exist
   without a payment.
3. **The pick sees the cut.** Sales → Orders → **GAB-CUT-10194** → its
   delivery. Open the **Gabion Cut** tab.
   Expect:
   - **Manufacture Possible** checked.
   - Preview: `2 × Gab4.5-1800-375 from 1 × Gab4.5-1800-900`.
   - The pick is **Waiting** (the part is not in stock; the source is).
4. **Create the MO for the PO.** On the pick, click **Create cut MOs**
   (or **Cut plan** → **Create MOs**).
   Expect an MO:
   - `Origin` = `GAB-CUT-10194` (the sale order).
   - Source document / sale order = that order.
   - Components: `Gab4.5-1800-900` × 1.
   - Finished: `Gab4.5-1800-375` × 2.
   - Work order: one **Cut** with a planned time > 0.
   - With 3-step manufacturing: a **Pick Components** transfer
     (Stock → Pre-Production) is created and assigned; the MO waits for it.
   - **Cut lines** tab: one row per cut pattern, e.g.
     `1 × Gab4.5-1800-900 → 2 × Gab4.5-1800-375 → <pick>` — the shop-floor
     instruction, with each output marked to its pick and any offcut marked
     `→ Stock`. The MO header also names the **Destination pick**.
   - The delivery still **waits** while the MO is open.
   - The pick now shows a **Cut MOs (n)** smart button (top, with the other
     counters) that opens the MOs made for this pick.
5. **Complete the cut.** On the MO, click **Produce** / **Mark as Done**.
   Expect:
   - `AUG/Stock`: `1800×900` falls by 1; `1800×375` rises by 2.
   - The delivery goes **Ready/Assigned**; validate it.
   - The delivery move's *Source Document* / traceability points at the MO
     (`move_orig_ids`).
6. **The byproduct case.** Open **GAB-CUT-OFFCUT**'s delivery → **Create cut
   MOs**.
   Expect: source `2100×750` × 1; finished `975×750` × 1; byproduct (kept
   offcut) `Gab4.5-1050-750` × 1. Mark done.
   Expect quants: `2100×750` −1, `975×750` +1, `1050×750` +1. Validate the
   pick.
7. **Global demand.** Manufacturing → **Gabion Cut** → **Plan all open picks**.
   Expect two lines:
   - `GAB-CUT-DEMO-A`: 1 × `975×750` from 1 × `2100×750`, leaving a
     `1050×750` offcut.
   - `GAB-CUT-DEMO-B`: 1 × `975×750` from that `1050×750` offcut.
   One source panel serves both picks. Planned alone, A would take the
   lower-waste `1500×750`; the bias chooses `2100×750` because B can use the
   1050 offcut.
8. **Complete the demo.** **Create MOs** from the global plan. Mark
   **GAB-CUT-DEMO-A** done first (its offcut feeds B), then open
   **GAB-CUT-DEMO-B** → **Check Availability** → **Mark as Done**. Validate
   both picks.

## What to look for

- Nothing is completed silently: the MO is a visible, deliberate action.
- The MO's origin and sale-order link name the PO the output belongs to.
- The pick waits, then goes Ready when the parts land.
- Quants reconcile to the stocktake plus the cut: one source consumed, the
  outputs received, the remainder either an offcut product or lost to the kerf.
- Two open picks share one panel in the global plan (the bias), not two
  independent cuts.

## Verified locally (Odoo 19 branch source)

Before pushing, the module was run on a local Odoo 19 database built from the
19 source (`odoo -i gabion_cut --test-enable --test-tags /gabion_cut`):

- **0 failed, 0 error(s) of 6 tests.**
- `action_load`: 174 stocktake rows (41,846 panels) set at the stock location;
  the four demo orders/picks created.
- **10194**: plan `2 × Gab4.5-1800-375 from 1 × Gab4.5-1800-900`; MO `origin` =
  the sale order, and the delivery traces to it; the source went 332 → 331 and
  the output 0 → 2; the pick went confirmed → assigned after the MO, then done.
- **Offcut**: `1 × 975×750 from 1 × 2100×750 + offcut 1050×750`; the source went
  292 → 291, the output 0 → 1 and the offcut 0 → 1; the pick done.
- **Global**: DEMO-A takes 1 × 2100×750 and leaves the 1050×750; DEMO-B cuts its
  975×750 from that offcut, not from a second panel.

The local run used the default company (`My Company`); a production-clone
staging build uses Gabion1 AU. The staging build may carry other open gabion
picks; the plan will serve them too, but the 10194 MO still consumes one
1800×900 and produces 2 × 1800×375.

## Known limits (experiment code)

- The planner is a Python stub for the experiment; the steel app's optimiser
  remains the production planner (option C). The stub reads Odoo quants and
  open demand, and applies the recorded weights.
- A per-PO MO consumes a whole source panel; the remainder is a byproduct
  offcut. The second pick consumes the offcut, so a shared panel is not pooled
  into one MO.
- Scrap below the 150 mm usable floor is implicit in the consumption/production
  difference; no separate `stock.scrap` record is posted (panel units do not
  make a useful scrap quantity).
- The offcut product lookup checks **both orientations**. Catalogue codes are
  long-edge first (`Gab5.2-1050-450`), but a remainder is measured off the cut
  axis and can come out short-edge first (`450 x 1050`); the lookup tries the
  remainder's own code and its swapped twin. A remainder with no product in
  either orientation is a warning, not a shortage (the wanted part is still
  cuttable, the byproduct is omitted as implicit loss).
- The seed sets the stocktake at `AUG/Stock`; bay locations are not created.
