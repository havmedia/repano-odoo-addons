from odoo import Command
from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestRepanoGlobalDiscountUi(HttpCase):

    def test_form_totals_widget(self):
        """The sale order form renders the extra totals rows without errors."""
        tax = self.env['account.tax'].create({'name': "19% UI", 'amount': 19.0, 'type_tax_use': 'sale'})
        product = self.env['product.product'].create({
            'name': "UI Product", 'list_price': 100.0, 'taxes_id': [Command.set(tax.ids)],
        })
        order = self.env['sale.order'].create({
            'partner_id': self.env['res.partner'].create({'name': "UI Customer"}).id,
            'order_line': [Command.create({'product_id': product.id, 'price_unit': 100.0})],
        })
        self.env['sale.order.discount'].with_context(active_model='sale.order', active_id=order.id).create({
            'discount_type': 'so_discount', 'discount_percentage': 0.15,
        }).action_apply_discount()
        self.assertTrue(order.repano_has_global_discount)
        self.start_tour(f'/odoo/action-sale.action_quotations_with_onboarding/{order.id}',
                        'repano_global_discount_form_totals', login='admin')
