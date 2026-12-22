from odoo import fields, models
from odoo.fields import Command


class SaleOrderDiscount(models.TransientModel):
    _inherit = 'sale.order.discount'

    repano_replace_global_discount = fields.Boolean(
        string="Replace Existing Global Discount",
        default=True,
        help="Remove the global discount given before (if the order still allows it) "
             "instead of adding a second one on top of it.",
    )
    repano_has_global_discount = fields.Boolean(related='sale_order_id.repano_has_global_discount')
    repano_fixed_on = fields.Selection(
        selection=[('net', "Untaxed amount"), ('gross', "Total incl. taxes")],
        string="Fixed Amount Reduces",
        default=lambda self: self.env.company.repano_global_discount_fixed_on or 'net',
        required=True,
    )

    def _prepare_global_discount_so_lines(self, base_lines):
        values_list = super()._prepare_global_discount_so_lines(base_lines)
        if self.discount_type == 'so_discount':
            for values in values_list:
                values['repano_global_discount_percent'] = self.discount_percentage * 100.0
        return values_list

    def _repano_removable_global_discount_lines(self):
        lines = self.sale_order_id.order_line.filtered(lambda line: line._is_global_discount())
        # Confirmed orders keep their lines (standard rule), so do invoiced ones.
        return lines - lines._check_line_unlink()

    def _create_discount_lines(self):
        """Same as the standard method, with the lines of ``_repano_prepare_global_discount_lines``."""
        self.ensure_one()
        if self.repano_replace_global_discount:
            self._repano_removable_global_discount_lines().unlink()
        is_percent = self.discount_type == 'so_discount'
        amount = self.discount_percentage * 100.0 if is_percent else self.discount_amount
        # 0 % / 0.00: nothing to add (with "replace", this takes the discount off).
        if (not amount) if is_percent else self.currency_id.is_zero(amount):
            return

        self = self.with_context(lang=self.sale_order_id._get_lang())
        order = self.sale_order_id
        AccountTax = self.env['account.tax']
        discount_product = self._get_discount_product()
        base_lines = [line._prepare_base_line_for_taxes_computation()
                      for line in self._get_discountable_order_lines()]
        AccountTax._add_tax_details_in_base_lines(base_lines, order.company_id)
        AccountTax._round_base_lines_tax_details(base_lines, order.company_id)

        discount_base_lines = order._repano_prepare_global_discount_lines(
            base_lines, order.company_id,
            amount_type='percent' if is_percent else 'fixed',
            amount=amount,
            computation_key=f'global_discount,{self.id}',
            grouping_function=lambda base_line: {'product_id': discount_product},
            fixed_on=self.repano_fixed_on,
        )
        order.order_line = [
            Command.create(values)
            for values in self._prepare_global_discount_so_lines(discount_base_lines)
        ]
