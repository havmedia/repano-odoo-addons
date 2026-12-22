from odoo import fields, models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    repano_global_discount_percent = fields.Float(
        string="Global Discount Percentage", digits=(16, 4), copy=True,
        help="Set on global discount lines made from a percentage: the percentage given.")

    def _prepare_invoice_line(self, **optional_values):
        values = super()._prepare_invoice_line(**optional_values)
        if self.repano_global_discount_percent:
            values['repano_global_discount_percent'] = self.repano_global_discount_percent
        return values
