# -*- coding: utf-8 -*-
{
    "name": "Gabion Cut Plan to MRP (staging experiment)",
    "version": "19.0.1.6.15",
    "summary": "Turn a gabion cut plan into a visible, per-PO manufacturing order",
    "description": """
Gabion cut plan to MRP (staging experiment).

The steel app keeps the cut optimiser (option C in the mapping doc). This
module adds the Odoo half: panel dimensions, a single Cut work centre and work
order, a manufacture-if-possible read on a delivery, a per-PO manufacturing
order for a cut group (the source panel is consumed, the wanted panels are
produced, and the kept remainder is an offcut byproduct), and a global-demand
planner.

Nothing is auto-validated: a person marks the MO done. Staging only. The test
script is gabion_cut/TESTING.md.
""",
    "author": "Rocersa",
    "category": "Rocersa/Manufacturing",
    "license": "AGPL-3",
    "depends": [
        "base_setup",
        "mrp",
        "sale_mrp",
        "delivery",
        "stock",
        "product",
    ],
    "data": [
        "security/ir.model.access.csv",
        "data/gabion_overview.xml",
        "views/res_config_settings_views.xml",
        "views/product_template_views.xml",
        "views/stock_picking_views.xml",
        "views/stock_picking_type_views.xml",
        "views/gabion_cut_operation_views.xml",
        "views/gabion_delivery_relocate_views.xml",
        "views/mrp_production_views.xml",
        "views/gabion_cut_plan_views.xml",
        "views/gabion_cut_demo_views.xml",
        "views/menus.xml",
        "report/gabion_operation_report.xml",
    ],
    "installable": True,
    "application": False,
    "post_init_hook": "post_init_hook",
    "uninstall_hook": "uninstall_hook",
    'demo': ['demo/demo.xml'],
}
