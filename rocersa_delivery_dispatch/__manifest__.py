{
    "name": "Rocersa Delivery Dispatch",
    "version": "19.0.1.0.5",
    "summary": "Internal delivery runs on Stock Transport",
    "category": "Rocersa/Inventory",
    "license": "AGPL-3",
    "author": "Rocersa",
    "depends": ["stock_fleet_enterprise", "stock_delivery"],
    "data": [
        "security/delivery_security.xml",
        "views/delivery_carrier_views.xml",
        "views/stock_picking_views.xml",
        "views/stock_picking_batch_views.xml",
        "views/delivery_map_views.xml",
        "views/menus.xml",
        "data/delivery_sequence_data.xml",
    ],
    "assets": {
        "web.assets_backend_lazy": [
            "rocersa_delivery_dispatch/static/src/delivery_map/*.js",
            "rocersa_delivery_dispatch/static/src/delivery_map/*.xml",
            "rocersa_delivery_dispatch/static/src/delivery_map/*.scss",
        ],
    },
    "installable": True,
    "application": False,
}
