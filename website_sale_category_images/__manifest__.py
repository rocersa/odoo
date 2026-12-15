{
    "name": "Website Sale Category Images",
    "summary": "Add category-level images to the product image carousel",
    "description": "Add extra images on product.public.category that are appended to the product image carousel for every product in the category and its parents.",
    "version": "19.0.1.1.4",
    "category": "Website",
    "author": "Rocersa",
    "license": "LGPL-3",
    "application": False,
    "installable": True,
    "depends": [
        "website_sale",
        "udoo_ec_multi_site",
    ],
    "data": [
        "security/ir.model.access.csv",
        "views/product_public_category_views.xml",
    ],
    'demo': ['demo/demo.xml'],
}
