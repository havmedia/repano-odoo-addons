from odoo import Command
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged('post_install', '-at_install')
class TestRepanoGlobalDiscount(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids |= cls.env.ref('sales_team.group_sale_manager')
        company = cls.env.company
        company.repano_global_discount_show_percent = True
        company.repano_global_discount_fixed_on = 'net'
        # As set by the German chart of accounts (l10n_de).
        company.tax_calculation_rounding_method = 'round_globally'
        TaxGroup = cls.env['account.tax.group']
        cls.tax_19 = cls.env['account.tax'].create({
            'name': "19%", 'amount': 19.0, 'amount_type': 'percent', 'type_tax_use': 'sale',
            'tax_group_id': TaxGroup.create({'name': "MwSt 19%", 'sequence': 1}).id,
        })
        cls.tax_7 = cls.env['account.tax'].create({
            'name': "7%", 'amount': 7.0, 'amount_type': 'percent', 'type_tax_use': 'sale',
            'tax_group_id': TaxGroup.create({'name': "MwSt 7%", 'sequence': 2}).id,
        })
        cls.product_19 = cls._create_product(name="Beratung", lst_price=100.0, taxes_id=[Command.set(cls.tax_19.ids)])
        cls.product_7 = cls._create_product(name="Buch", lst_price=100.0, taxes_id=[Command.set(cls.tax_7.ids)])
        (cls.product_19 | cls.product_7).invoice_policy = 'order'

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _order(self, lines):
        """lines: [(product, price_unit, qty[, line discount %])]"""
        return self.env['sale.order'].create({
            'partner_id': self.partner_a.id,
            'order_line': [
                Command.create({
                    'product_id': product.id,
                    'price_unit': price,
                    'product_uom_qty': qty,
                    'discount': rest[0] if rest else 0.0,
                })
                for product, price, qty, *rest in lines
            ],
        })

    def _so_discount(self, order, percent=None, amount=None, replace=True):
        wizard = self.env['sale.order.discount'].with_context(
            active_model='sale.order', active_id=order.id,
        ).create({
            'discount_type': 'so_discount' if percent is not None else 'amount',
            'discount_percentage': (percent or 0.0) / 100.0,
            'discount_amount': amount or 0.0,
            'repano_replace_global_discount': replace,
        })
        wizard.action_apply_discount()

    def _invoice(self, lines):
        return self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': self.partner_a.id,
            'invoice_date': '2026-12-01',
            'invoice_line_ids': [
                Command.create({'product_id': product.id, 'price_unit': price, 'quantity': qty})
                for product, price, qty in lines
            ],
        })

    def _move_discount(self, move, percent=None, amount=None, replace=True):
        self.env['repano.account.move.global.discount'].create({
            'move_id': move.id,
            'discount_type': 'percent' if percent is not None else 'amount',
            'discount_percentage': percent or 0.0,
            'discount_amount': amount or 0.0,
            'replace_existing': replace,
        }).action_apply()

    def _tax_groups(self, record):
        return {
            group['group_name']: (group['base_amount_currency'], group['tax_amount_currency'])
            for subtotal in record.tax_totals['subtotals']
            for group in subtotal['tax_groups']
        }

    def assertGlobalDiscount(self, record, base, amount, percent, label):
        values = record.tax_totals['repano_global_discount']
        self.assertAlmostEqual(values['base_amount_currency'], base)
        self.assertAlmostEqual(values['amount_currency'], amount)
        self.assertAlmostEqual(values['percent'], percent, places=2)
        self.assertEqual(values['label'], label)
        # Net amount + discount = subtotal (net) = untaxed amount of the document.
        self.assertAlmostEqual(base + amount, record.amount_untaxed)
        self.assertAlmostEqual(record.tax_totals['subtotals'][0]['base_amount_currency'], record.amount_untaxed)
        # Same figures on the plain fields (custom reports, report builders).
        self.assertTrue(record.repano_has_global_discount)
        self.assertAlmostEqual(record.repano_amount_before_global_discount, base)
        self.assertAlmostEqual(record.repano_global_discount_amount, amount)
        self.assertAlmostEqual(record.repano_global_discount_percent, percent, places=2)
        self.assertEqual(record.repano_global_discount_label, label)

    def assertTaxesConsistent(self, record):
        """Bases per rate add up to the untaxed amount, VAT per rate = rate x base."""
        groups = record.tax_totals['subtotals'][0]['tax_groups']
        self.assertAlmostEqual(sum(group['base_amount_currency'] for group in groups), record.amount_untaxed)
        for group in groups:
            rate = self.env['account.tax'].browse(group['involved_tax_ids']).amount
            self.assertAlmostEqual(
                group['tax_amount_currency'],
                record.currency_id.round(group['base_amount_currency'] * rate / 100.0),
                msg=group['group_name'],
            )

    # ------------------------------------------------------------------
    # Sale orders
    # ------------------------------------------------------------------

    def test_percent_discount_example(self):
        """100 net, 15 % -> 85 net, 16.15 VAT, 101.15 total."""
        order = self._order([(self.product_19, 100.0, 1)])
        self._so_discount(order, percent=15)

        self.assertGlobalDiscount(order, 100.0, -15.0, 15.0, "Global Discount (15%)")
        self.assertAlmostEqual(order.amount_untaxed, 85.0)
        self.assertAlmostEqual(order.amount_tax, 16.15)
        self.assertAlmostEqual(order.amount_total, 101.15)
        self.assertEqual(self._tax_groups(order), {"MwSt 19%": (85.0, 16.15)})

        discount_lines = order.order_line.filtered(lambda line: line._is_global_discount())
        self.assertEqual(len(discount_lines), 1)
        self.assertEqual(discount_lines.repano_global_discount_percent, 15.0)
        # Booked as a line, but not printed as one.
        self.assertNotIn(discount_lines, order._get_order_lines_to_report())
        self.assertEqual(order._repano_lines_without_global_discount(), order.order_line - discount_lines)

    def test_line_discounts_untouched(self):
        """Line discounts stay on the lines; the net amount is after line discounts."""
        order = self._order([(self.product_19, 200.0, 1, 50.0)])
        self.assertAlmostEqual(order.order_line.price_subtotal, 100.0)
        self._so_discount(order, percent=15)
        self.assertGlobalDiscount(order, 100.0, -15.0, 15.0, "Global Discount (15%)")
        self.assertEqual(order.order_line.filtered('discount').discount, 50.0)

    def test_fixed_amount_shows_effective_percent(self):
        order = self._order([(self.product_19, 200.0, 1)])
        self._so_discount(order, amount=30.0)
        self.assertGlobalDiscount(order, 200.0, -30.0, 15.0, "Global Discount (15%)")
        self.assertAlmostEqual(order.amount_total, 202.30)

    def test_fixed_amount_uneven_percent(self):
        order = self._order([(self.product_19, 300.0, 1)])
        self._so_discount(order, amount=50.0)
        self.assertGlobalDiscount(order, 300.0, -50.0, 16.666666, "Global Discount (16.67%)")

    def test_fixed_amount_percent_hidden_by_setting(self):
        self.env.company.repano_global_discount_show_percent = False
        order = self._order([(self.product_19, 200.0, 1)])
        self._so_discount(order, amount=30.0)
        # The percentage is still computed, only not printed in the label.
        self.assertGlobalDiscount(order, 200.0, -30.0, 15.0, "Global Discount")
        # A percent discount always prints its percentage.
        self._so_discount(order, percent=10)
        self.assertGlobalDiscount(order, 200.0, -20.0, 10.0, "Global Discount (10%)")

    def test_decimal_percent(self):
        order = self._order([(self.product_19, 1000.0, 1)])
        self._so_discount(order, percent=12.5)
        self.assertGlobalDiscount(order, 1000.0, -125.0, 12.5, "Global Discount (12.5%)")

    def test_multiple_tax_rates(self):
        """7 % and 19 %: the discount is split per rate, VAT is computed per rate on the discounted base."""
        order = self._order([(self.product_19, 100.0, 1), (self.product_7, 100.0, 1)])
        self._so_discount(order, percent=10)

        discount_lines = order.order_line.filtered(lambda line: line._is_global_discount())
        self.assertEqual(len(discount_lines), 2)
        self.assertEqual(
            sorted((line.tax_ids.amount, line.price_subtotal) for line in discount_lines),
            [(7.0, -10.0), (19.0, -10.0)],
        )
        self.assertGlobalDiscount(order, 200.0, -20.0, 10.0, "Global Discount (10%)")
        self.assertEqual(self._tax_groups(order), {"MwSt 19%": (90.0, 17.10), "MwSt 7%": (90.0, 6.30)})
        self.assertAlmostEqual(order.amount_total, 203.40)
        self.assertTaxesConsistent(order)

    def test_multiple_tax_rates_fixed_amount(self):
        """A fixed amount is split pro rata over the rates (300 @ 19 %, 100 @ 7 %)."""
        order = self._order([(self.product_19, 300.0, 1), (self.product_7, 100.0, 1)])
        self._so_discount(order, amount=40.0)
        self.assertGlobalDiscount(order, 400.0, -40.0, 10.0, "Global Discount (10%)")
        self.assertEqual(self._tax_groups(order), {"MwSt 19%": (270.0, 51.30), "MwSt 7%": (90.0, 6.30)})

    def test_fixed_net_amount_exact_with_rounding(self):
        """50.00 net off 300 @ 19 % + 100 @ 7 %: the per-rate VAT rounding must not cost a cent."""
        order = self._order([(self.product_19, 300.0, 1), (self.product_7, 100.0, 1)])
        self._so_discount(order, amount=50.0)
        self.assertGlobalDiscount(order, 400.0, -50.0, 12.5, "Global Discount (12.5%)")
        self.assertAlmostEqual(order.amount_untaxed, 350.0)
        groups = self._tax_groups(order)
        self.assertAlmostEqual(sum(base for base, _tax in groups.values()), 350.0)
        self.assertAlmostEqual(order.amount_total, 350.0 + sum(tax for _base, tax in groups.values()))
        self.assertTaxesConsistent(order)

    def test_multiple_tax_rates_odd_percent_consistent(self):
        """12.5 % on 300 @ 19 % + 100 @ 7 %: Odoo's standard leaves the 19 % VAT a cent off here."""
        order = self._order([(self.product_19, 300.0, 1), (self.product_7, 100.0, 1)])
        self._so_discount(order, percent=12.5)
        self.assertGlobalDiscount(order, 400.0, -50.0, 12.5, "Global Discount (12.5%)")
        self.assertEqual(self._tax_groups(order), {"MwSt 19%": (262.5, 49.88), "MwSt 7%": (87.5, 6.13)})
        self.assertTaxesConsistent(order)
        order.action_confirm()
        invoice = order._create_invoices()
        invoice.action_post()
        self.assertTaxesConsistent(invoice)
        self.assertAlmostEqual(invoice.amount_total, order.amount_total)

    def test_round_per_line_company(self):
        """Rounding per line: the discount line's VAT is rounded on its own, like any other line."""
        self.env.company.tax_calculation_rounding_method = 'round_per_line'
        order = self._order([(self.product_19, 300.0, 1), (self.product_7, 100.0, 1)])
        self._so_discount(order, percent=12.5)
        self.assertGlobalDiscount(order, 400.0, -50.0, 12.5, "Global Discount (12.5%)")
        # 57.00 - 7.13 and 7.00 - 0.88
        self.assertEqual(self._tax_groups(order), {"MwSt 19%": (262.5, 49.87), "MwSt 7%": (87.5, 6.12)})

    def test_price_included_taxes(self):
        """Tax-included prices fall back to Odoo's own computation, net amount still exact."""
        tax_incl = self.tax_19.copy({'name': "19% incl.", 'price_include_override': 'tax_included'})
        order = self.env['sale.order'].create({
            'partner_id': self.partner_a.id,
            'order_line': [Command.create({
                'product_id': self.product_19.id, 'price_unit': 119.0, 'tax_ids': [Command.set(tax_incl.ids)],
            })],
        })
        self.assertAlmostEqual(order.amount_untaxed, 100.0)
        self._so_discount(order, percent=15)
        self.assertGlobalDiscount(order, 100.0, -15.0, 15.0, "Global Discount (15%)")
        self.assertAlmostEqual(order.amount_total, 101.15)
        self._so_discount(order, amount=20.0)
        self.assertGlobalDiscount(order, 100.0, -20.0, 20.0, "Global Discount (20%)")
        self.assertAlmostEqual(order.amount_total, 95.20)

    def test_fixed_gross_amount_odoo_standard(self):
        """'gross': 40.00 off the total incl. VAT, as standard Odoo does."""
        self.env.company.repano_global_discount_fixed_on = 'gross'
        order = self._order([(self.product_19, 100.0, 1)])
        self._so_discount(order, amount=40.0)
        self.assertAlmostEqual(order.amount_total, 119.0 - 40.0)
        values = order.tax_totals['repano_global_discount']
        self.assertAlmostEqual(values['amount_currency'], -33.61)
        self.assertEqual(values['label'], "Global Discount (33.61%)")

    def test_german_labels(self):
        self.env['res.lang']._activate_lang('de_DE')
        self.env['ir.module.module']._load_module_terms(['repano_global_discount'], ['de_DE'], overwrite=True)
        self.partner_a.lang = 'de_DE'
        order = self._order([(self.product_19, 100.0, 1)])
        self._so_discount(order, percent=12.5)
        order_de = order.with_context(lang='de_DE')
        values = order_de.tax_totals['repano_global_discount']
        self.assertEqual(values['label'], "Gesamtrabatt (12,5%)")
        self.assertEqual(values['base_label'], "Nettobetrag")
        self.assertEqual(values['subtotal_label'], "Zwischensumme (netto)")
        html = self.env['ir.actions.report']._render_qweb_html('sale.action_report_saleorder', order.ids)[0].decode()
        self.assertIn("Gesamtrabatt (12,5%)", html)
        self.assertIn("Zwischensumme (netto)", html)
        self.assertIn("Nettobetrag", html)

    def test_zero_percent_adds_nothing(self):
        order = self._order([(self.product_19, 100.0, 1)])
        self._so_discount(order, percent=0)
        self.assertNotIn('repano_global_discount', order.tax_totals)
        self.assertFalse(order.repano_has_global_discount)
        self.assertEqual(len(order.order_line), 1)
        self.assertAlmostEqual(order.amount_total, 119.0)

    def test_zero_percent_removes_discount(self):
        order = self._order([(self.product_19, 100.0, 1)])
        self._so_discount(order, percent=15)
        self._so_discount(order, percent=0)
        self.assertFalse(order.repano_has_global_discount)
        self.assertAlmostEqual(order.amount_untaxed, 100.0)

    def test_no_discount_unchanged(self):
        order = self._order([(self.product_19, 100.0, 1)])
        self.assertNotIn('repano_global_discount', order.tax_totals)
        self.assertFalse(order.repano_has_global_discount)
        self.assertEqual(order.repano_global_discount_amount, 0.0)

    def test_replace_existing_discount(self):
        order = self._order([(self.product_19, 100.0, 1)])
        self._so_discount(order, percent=10)
        self._so_discount(order, percent=15)
        self.assertEqual(len(order.order_line.filtered(lambda line: line._is_global_discount())), 1)
        self.assertGlobalDiscount(order, 100.0, -15.0, 15.0, "Global Discount (15%)")

    def test_stacked_discounts_when_not_replacing(self):
        order = self._order([(self.product_19, 100.0, 1)])
        self._so_discount(order, percent=10)
        self._so_discount(order, percent=10, replace=False)
        # 10 % of 100, then 10 % of 90 -> 19 off in total, shown as effective 19 %.
        self.assertGlobalDiscount(order, 100.0, -19.0, 19.0, "Global Discount (19%)")

    def test_lines_added_after_discount(self):
        """The stored 15 % no longer explains the amount: the effective share is shown."""
        order = self._order([(self.product_19, 100.0, 1)])
        self._so_discount(order, percent=15)
        order.order_line = [Command.create({'product_id': self.product_19.id, 'price_unit': 50.0})]
        self.assertGlobalDiscount(order, 150.0, -15.0, 10.0, "Global Discount (10%)")

    def test_report_prints_totals_block(self):
        order = self._order([(self.product_19, 100.0, 1)])
        self._so_discount(order, percent=15)
        html = self.env['ir.actions.report']._render_qweb_html('sale.action_report_saleorder', order.ids)[0].decode()
        self.assertIn("Net Amount", html)
        self.assertIn("Global Discount (15%)", html)
        self.assertIn("Subtotal (net)", html)
        discount_line = order.order_line.filtered(lambda line: line._is_global_discount())
        # The discount line's own description is not printed as a product line.
        self.assertNotIn(discount_line.name, html)

    # ------------------------------------------------------------------
    # Order -> invoice
    # ------------------------------------------------------------------

    def test_order_to_invoice(self):
        order = self._order([(self.product_19, 100.0, 1), (self.product_7, 100.0, 1)])
        self._so_discount(order, percent=15)
        order.action_confirm()
        invoice = order._create_invoices()

        discount_lines = invoice.invoice_line_ids.filtered(lambda line: line._repano_is_global_discount())
        self.assertEqual(len(discount_lines), 2)
        self.assertEqual(set(discount_lines.mapped('repano_global_discount_percent')), {15.0})
        self.assertGlobalDiscount(invoice, 200.0, -30.0, 15.0, "Global Discount (15%)")
        self.assertEqual(self._tax_groups(invoice), {"MwSt 19%": (85.0, 16.15), "MwSt 7%": (85.0, 5.95)})
        self.assertAlmostEqual(invoice.amount_total, order.amount_total)
        self.assertNotIn(discount_lines, invoice._get_move_lines_to_report())

        invoice.action_post()
        # Journal items: revenue net of the discount per rate, VAT on the discounted base.
        self.assertAlmostEqual(sum(invoice.line_ids.mapped('balance')), 0.0)
        tax_lines = invoice.line_ids.filtered('tax_line_id')
        self.assertEqual(
            sorted((line.tax_line_id.amount, -line.balance) for line in tax_lines),
            [(7.0, 5.95), (19.0, 16.15)],
        )
        self.assertEqual(
            sorted(-line.balance for line in invoice.line_ids.filtered(lambda line: line.display_type == 'product')),
            [-15.0, -15.0, 100.0, 100.0],
        )
        # Still described after posting.
        self.assertGlobalDiscount(invoice, 200.0, -30.0, 15.0, "Global Discount (15%)")

        html = self.env['ir.actions.report']._render_qweb_html('account.account_invoices', invoice.ids)[0].decode()
        self.assertIn("Global Discount (15%)", html)
        self.assertIn("Net Amount", html)

    def test_credit_note_keeps_discount(self):
        order = self._order([(self.product_19, 100.0, 1)])
        self._so_discount(order, amount=20.0)
        order.action_confirm()
        invoice = order._create_invoices()
        invoice.action_post()
        credit_note = invoice._reverse_moves()
        self.assertGlobalDiscount(credit_note, 100.0, -20.0, 20.0, "Global Discount (20%)")
        self.assertAlmostEqual(credit_note.amount_total, invoice.amount_total)

    # ------------------------------------------------------------------
    # Invoices without an order
    # ------------------------------------------------------------------

    def test_invoice_wizard_percent(self):
        invoice = self._invoice([(self.product_19, 100.0, 1)])
        self._move_discount(invoice, percent=15)
        self.assertGlobalDiscount(invoice, 100.0, -15.0, 15.0, "Global Discount (15%)")
        self.assertAlmostEqual(invoice.amount_total, 101.15)
        invoice.action_post()
        self.assertEqual(invoice.state, 'posted')

    def test_invoice_wizard_fixed_multi_tax_and_replace(self):
        invoice = self._invoice([(self.product_19, 300.0, 1), (self.product_7, 100.0, 1)])
        self._move_discount(invoice, percent=5)
        self._move_discount(invoice, amount=40.0)
        self.assertEqual(len(invoice.invoice_line_ids.filtered(lambda line: line._repano_is_global_discount())), 2)
        self.assertGlobalDiscount(invoice, 400.0, -40.0, 10.0, "Global Discount (10%)")
        self.assertEqual(self._tax_groups(invoice), {"MwSt 19%": (270.0, 51.30), "MwSt 7%": (90.0, 6.30)})
        self._move_discount(invoice, percent=0)
        self.assertFalse(invoice.repano_has_global_discount)
        self.assertAlmostEqual(invoice.amount_untaxed, 400.0)

    def test_invoice_rounding_odd_amounts(self):
        """3 x 33.33 @ 19 %, 15 %: amounts add up to the cent."""
        invoice = self._invoice([(self.product_19, 33.33, 3)])
        self._move_discount(invoice, percent=15)
        values = invoice.tax_totals['repano_global_discount']
        self.assertAlmostEqual(values['base_amount_currency'], 99.99)
        self.assertAlmostEqual(values['amount_currency'], -15.0)
        self.assertEqual(values['label'], "Global Discount (15%)")
        self.assertAlmostEqual(invoice.amount_untaxed, 84.99)
        self.assertAlmostEqual(invoice.amount_tax, 16.15)
        self.assertAlmostEqual(invoice.amount_total, 101.14)
