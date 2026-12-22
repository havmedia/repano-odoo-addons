from odoo import api, fields, models


class SaleOrder(models.Model):
    _name = 'sale.order'
    _inherit = ['sale.order', 'repano.global.discount.mixin']

    repano_has_global_discount = fields.Boolean(
        string="Has Global Discount", compute='_compute_repano_global_discount')
    repano_amount_before_global_discount = fields.Monetary(
        string="Net Amount before Global Discount", compute='_compute_repano_global_discount')
    repano_global_discount_amount = fields.Monetary(
        string="Global Discount Amount", compute='_compute_repano_global_discount',
        help="Negative: what the global discount takes off the net amount.")
    repano_global_discount_percent = fields.Float(
        string="Global Discount (%)", compute='_compute_repano_global_discount', digits=(16, 2),
        help="The percentage given or, for a fixed amount, its share of the net amount.")
    repano_global_discount_label = fields.Char(
        string="Global Discount Label", compute='_compute_repano_global_discount',
        help="Caption of the discount row, e.g. 'Global Discount (15%)'.")

    @api.depends('tax_totals')
    @api.depends_context('lang')
    def _compute_repano_global_discount(self):
        return super()._compute_repano_global_discount()

    def _compute_tax_totals(self):
        # Same base lines as sale.order._compute_tax_totals, rebuilt here because
        # the standard method does not hand them out.
        super()._compute_tax_totals()
        AccountTax = self.env['account.tax']
        for order in self:
            order_lines = order._get_priced_lines()
            if not any(line._is_global_discount() for line in order_lines):
                continue
            base_lines = [line._prepare_base_line_for_taxes_computation() for line in order_lines]
            base_lines += order._add_base_lines_for_early_payment_discount()
            AccountTax._add_tax_details_in_base_lines(base_lines, order.company_id)
            AccountTax._round_base_lines_tax_details(base_lines, order.company_id)
            tax_totals = dict(order.tax_totals)
            order.tax_totals = order._repano_add_global_discount_to_tax_totals(
                tax_totals, base_lines,
                order.currency_id or order.company_id.currency_id, order.company_id,
            )

    def _get_order_lines_to_report(self):
        # The global discount is printed in the totals block, not as lines.
        return super()._get_order_lines_to_report().filtered(
            lambda line: not line._is_global_discount())

    def _repano_lines_without_global_discount(self):
        """Order lines minus the global discount lines (for hand-made reports)."""
        self.ensure_one()
        return self.order_line.filtered(lambda line: not line._is_global_discount())
