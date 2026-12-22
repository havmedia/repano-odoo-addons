{
    'name': 'HAV Global Discount',
    'summary': 'Global discount (percent or fixed amount) shown in the totals block '
               'of quotations, orders and invoices instead of as product lines',
    'description': """
Global discount in the totals block
===================================

A global discount (Gesamtrabatt) is booked the standard Odoo way - one
discount line per tax combination, so VAT, journal items and e-invoicing
(UBL / CII allowances) stay correct - but it is *printed* in the totals
block instead of as product lines::

    Net amount                 100,00
    Global discount (15%)      -15,00
    Subtotal (net)              85,00
    VAT 19%                     16,15
    Total                      101,15

* Percent or fixed amount, on quotations / orders and on customer invoices
* For a fixed amount the effective percentage is shown (configurable)
* Same figures in the PDF, the portal, the form view and for the
  HAV Report Builder (plain fields on the document)
""",
    'author': 'HAV Media GmbH',
    'website': 'https://hav.media',
    'category': 'Sales/Sales',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': [
        'sale',
    ],
    'data': [
        'security/ir.model.access.csv',
        'report/tax_totals_templates.xml',
        'wizard/sale_order_discount_views.xml',
        'wizard/account_move_global_discount_views.xml',
        'views/account_move_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'repano_global_discount/static/src/tax_totals/*.xml',
        ],
        'web.assets_tests': [
            'repano_global_discount/static/tests/tours/*.js',
        ],
    },
    'images': ['static/description/banner.png'],
    'installable': True,
}
