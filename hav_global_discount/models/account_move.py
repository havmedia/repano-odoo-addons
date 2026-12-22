from odoo import api, fields, models


class AccountMove(models.Model):
    _name = 'account.move'
    _inherit = ['account.move', 'hav.global.discount.mixin']

    hav_has_global_discount = fields.Boolean(
        string="Has Global Discount", compute='_compute_hav_global_discount')
    hav_amount_before_global_discount = fields.Monetary(
        string="Net Amount before Global Discount", compute='_compute_hav_global_discount')
    hav_global_discount_amount = fields.Monetary(
        string="Global Discount Amount", compute='_compute_hav_global_discount',
        help="Negative: what the global discount takes off the net amount.")
    hav_global_discount_percent = fields.Float(
        string="Global Discount (%)", compute='_compute_hav_global_discount', digits=(16, 2),
        help="The percentage given or, for a fixed amount, its share of the net amount.")
    hav_global_discount_label = fields.Char(
        string="Global Discount Label", compute='_compute_hav_global_discount',
        help="Caption of the discount row, e.g. 'Global Discount (15%)'.")

    @api.depends('tax_totals')
    @api.depends_context('lang')
    def _compute_hav_global_discount(self):
        return super()._compute_hav_global_discount()

    def _compute_tax_totals(self):
        super()._compute_tax_totals()
        for move in self:
            if not move.tax_totals or not any(
                line._hav_is_global_discount() for line in move.invoice_line_ids
            ):
                continue
            base_lines, _tax_lines = move._get_rounded_base_and_tax_lines()
            tax_totals = dict(move.tax_totals)
            move.tax_totals = move._hav_add_global_discount_to_tax_totals(
                tax_totals, base_lines, move.currency_id, move.company_id,
            )

    def _get_move_lines_to_report(self):
        # The global discount is printed in the totals block, not as lines.
        return super()._get_move_lines_to_report().filtered(
            lambda line: not line._hav_is_global_discount())

    def _hav_lines_without_global_discount(self):
        """Invoice lines minus the global discount lines (for hand-made reports)."""
        self.ensure_one()
        return self.invoice_line_ids.filtered(lambda line: not line._hav_is_global_discount())

    def action_hav_open_global_discount_wizard(self):
        self.ensure_one()
        return {
            'name': self.env._("Global Discount"),
            'type': 'ir.actions.act_window',
            'res_model': 'hav.account.move.global.discount',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_move_id': self.id},
        }
