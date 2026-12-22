from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    repano_global_discount_show_percent = fields.Boolean(
        string="Show Percentage of Fixed Global Discounts",
        default=True,
        help="For a global discount given as a fixed amount, print the percentage of the "
             "net amount it represents, e.g. 'Global Discount (12.5%)'.",
    )

    repano_global_discount_fixed_on = fields.Selection(
        selection=[
            ('net', "Untaxed amount"),
            ('gross', "Total incl. taxes (Odoo standard)"),
        ],
        string="Fixed Global Discounts Reduce",
        default='net',
        required=True,
        help="A global discount of 50.00 takes 50.00 off the untaxed amount (the VAT "
             "shrinks with it), or 50.00 off the total including taxes as in standard Odoo.",
    )
