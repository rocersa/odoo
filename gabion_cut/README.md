# gabion_cut

Staging experiment for the AU gabion cut plan on Odoo manufacturing. It is the
Odoo half of **option C** in
`docs/investigations/2026-11-23-gabion-cut-plan-odoo-mrp.md`: the cut optimiser
stays in the steel app; Odoo records the result as a visible, per-PO MO.

## What it adds

| Piece | Where |
|---|---|
| Panel dimensions (`gauge`, `length`, `height`) parsed from the code | `product.template` / `product.product` |
| One **Cut** work centre and one **Cut** work order per MO | `mrp.workcenter` / `mrp.workorder` |
| Per-cut shop-floor instructions on the MO, each output marked to its pick and offcuts to stock (`sources × source → part → pick + offcut → stock`) | MO **Cut lines** tab + **Destination pick** |
| Manufacture-if-possible read on a delivery | `stock.picking.gabion_cut_*` |
| One MO per cut group, for the pick's PO | `gabion.cut.create_cut_order()` |
| Global-demand bias across all open picks (+ quotations at a weight) | `gabion.cut.plan_all()` |
| Staging seed: 2026-10-29 AU stocktake and demo orders | `gabion.cut.demo.action_load()` |
| Per-company enable flag; auto-on for `Gabion%` companies, off for Corten | `res.company.gabion_cut_enabled`, Settings → **Gabion Cut** |

## Mechanism

`create_cut_order(payload)` creates an `mrp.production` with no BoM:

- `origin` = the sale order; `sale_line_id` and `reference_ids` carry the SO
  link (Odoo 19's `stock.reference` replaces the old procurement group).
- Raw move: the source panel, from `AUG/Stock` to the production location.
- Finished moves: the wanted panels, from production to `AUG/Stock`; the
  delivery move is linked through `move_dest_ids`, so its `move_orig_ids`
  traces to the MO and it waits until the MO is done.
- A kept remainder is a finished byproduct move for the offcut product.
- Work order: one **Cut** operation (the saw and edge time estimates are
  combined into its planned duration).
- Multi-step manufacturing (3-step): Odoo's native routing creates the **Pick
  Components** transfer Stock → Pre-Production; the MO consumes Pre-Production
  and produces to Post-Production; the Store step returns panels **and offcut
  by-products** to Stock. Each cut line also shows where that offcut is already
  stocked (flagging multiple locations) so it is put away consistently.

Nothing auto-validates. The MO is left confirmed for a person to produce.

## The global-demand bias

The planner reads every open outgoing delivery and every quotation. A
confirmed line weighs 1.0; a quotation weighs 0.35 (a strong signal, not a
commitment). It chooses a source panel by score:

```
score = − source panels × 10
        − lost area (m²) × 10
        − source demand × 8
        + other open demand served × 12
        + 20 when the remainder becomes an offcut another pick can use
        + 5 when the source is an offcut an earlier cut produced
```

The weights are experiment defaults, recorded in
`docs/gabion-cut-model-weights.md` (root workspace) so they can be tuned
against a test case. They are not production setpoints.

## Files

- `models/cut_utils.py` — pure parse/cut/offcut helpers and the weights.
- `models/gabion_cut.py` — planner and `create_cut_order`.
- `models/stock_picking.py` — the read on the pick and the two actions.
- `models/gabion_cut_plan.py` — the plan wizard and the global-plan action.
- `models/gabion_cut_demo.py` — idempotent staging seed.
- `data/au_stocktake_2026-10-29.csv` — 174 AU panel codes, 41,846 panels.
- `TESTING.md` — Harry's staging test script.
