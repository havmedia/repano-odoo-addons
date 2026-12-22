from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command


class RepanoAccountMoveGlobalDiscount(models.TransientModel):
    """Global discount on a draft customer invoice / credit note.

    The invoice counterpart of the sale order 'Discount' wizard: it adds the same
    standard global discount lines (company discount product, one line per tax
    combination, ``extra_tax_data`` with a ``global_discount`` computation key).
    """
    _name = 'repano.account.move.global.discount'
    _description = "Global Discount on Invoices"

    move_id = fields.Many2one('account.move', required=True, ondelete='cascade')
    company_id = fields.Many2one(related='move_id.company_id')
    currency_id = fields.Many2one(related='move_id.currency_id')
    discount_type = fields.Selection(
        selection=[('percent', "Percentage"), ('amount', "Fixed Amount")],
        string="Discount Type", required=True, default='percent')
    discount_percentage = fields.Float(string="Percentage", digits=(16, 2))
    discount_amount = fields.Monetary(string="Amount")
    fixed_on = fields.Selection(
        selection=[('net', "Untaxed amount"), ('gross', "Total incl. taxes")],
        string="Fixed Amount Reduces",
        default=lambda self: self.env.company.repano_global_discount_fixed_on or 'net',
        required=True,
    )
    replace_existing = fields.Boolean(
        string="Replace Existing Global Discount", default=True,
        help="Remove the global discount given before instead of adding a second one.")
    has_global_discount = fields.Boolean(compute='_compute_has_global_discount')

    @api.depends('move_id')
    def _compute_has_global_discount(self):
        for wizard in self:
            wizard.has_global_discount = any(
                line._repano_is_global_discount() for line in wizard.move_id.invoice_line_ids)

    @api.constrains('discount_type', 'discount_percentage', 'discount_amount')
    def _check_discount(self):
        for wizard in self:
            if wizard.discount_type == 'percent' and not 0.0 <= wizard.discount_percentage <= 100.0:
                raise ValidationError(self.env._("The percentage must be between 0 and 100."))
            if wizard.discount_type == 'amount' and wizard.discount_amount < 0.0:
                raise ValidationError(self.env._("The discount amount cannot be negative."))

    def _get_discount_product(self):
        # The same product as discounts from sale orders: the company's discount
        # product, created on first use with the sale wizard's values.
        company = self.company_id
        if not company.sale_discount_product_id:
            values = self.env['sale.order.discount'].new({})._prepare_discount_product_values()
            values['company_id'] = company.id
            company.sudo().sale_discount_product_id = self.env['product.product'].create(values)
        return company.sale_discount_product_id

    def action_apply(self):
        self.ensure_one()
        move = self.move_id
        if move.state != 'draft' or not move.is_sale_document(include_receipts=True):
            raise UserError(self.env._("A global discount can only be given on draft customer invoices and credit notes."))
        self = self.with_company(self.company_id).with_context(lang=move.partner_id.lang or self.env.lang)
        AccountTax = self.env['account.tax']

        old_lines = move.invoice_line_ids.filtered(lambda line: line._repano_is_global_discount())
        if self.replace_existing and old_lines:
            move.invoice_line_ids = [Command.unlink(line.id) for line in old_lines]
            old_lines = old_lines.browse()

        is_percent = self.discount_type == 'percent'
        amount = self.discount_percentage if is_percent else self.discount_amount
        if (not amount) if is_percent else move.currency_id.is_zero(amount):
            return {'type': 'ir.actions.act_window_close'}

        discountable = move.invoice_line_ids.filtered(lambda line: line.display_type == 'product' and (
            not (line.extra_tax_data or {}).get('computation_key')
            or line in old_lines
        ))
        if not discountable:
            raise UserError(self.env._("There is no invoice line to give a discount on."))
        base_lines = [move._prepare_product_base_line_for_taxes_computation(line) for line in discountable]
        AccountTax._add_tax_details_in_base_lines(base_lines, move.company_id)
        AccountTax._round_base_lines_tax_details(base_lines, move.company_id)

        product = self._get_discount_product()
        discount_base_lines = move._repano_prepare_global_discount_lines(
            base_lines, move.company_id,
            amount_type='percent' if is_percent else 'fixed',
            amount=amount,
            computation_key=f'global_discount,repano_move_{self.id}',
            grouping_function=lambda base_line: {'product_id': product},
            fixed_on=self.fixed_on,
        )
        several = len({base_line['tax_ids'] for base_line in discount_base_lines}) > 1
        commands = []
        for base_line in discount_base_lines:
            name = self.env._("Global Discount")
            if is_percent:
                name = self.env._("%(label)s %(percent)s%%", label=name,
                                  percent=move._repano_format_percent(self.discount_percentage))
            if several:
                name = self.env._("%(name)s - On products with the following taxes %(taxes)s",
                                  name=name, taxes=", ".join(base_line['tax_ids'].mapped('name')))
            commands.append(Command.create({
                'display_type': 'product',
                'name': name,
                'product_id': base_line['product_id'].id,
                'price_unit': base_line['price_unit'],
                'quantity': base_line['quantity'],
                'tax_ids': [Command.set(base_line['tax_ids'].ids)],
                'extra_tax_data': AccountTax._export_base_line_extra_tax_data(base_line),
                'repano_global_discount_percent': self.discount_percentage if is_percent else 0.0,
                'sequence': 9999,
            }))
        move.invoice_line_ids = commands
        return {'type': 'ir.actions.act_window_close'}
