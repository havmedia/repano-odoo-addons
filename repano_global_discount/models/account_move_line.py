from odoo import fields, models


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    repano_global_discount_percent = fields.Float(
        string="Global Discount Percentage", digits=(16, 4), copy=True,
        help="Set on global discount lines made from a percentage: the percentage given.")

    def _repano_is_global_discount(self):
        self.ensure_one()
        return (self.extra_tax_data or {}).get('computation_key', '').startswith('global_discount')
