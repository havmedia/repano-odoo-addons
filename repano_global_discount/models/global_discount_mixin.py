from odoo import api, models
from odoo.tools.misc import formatLang


class RepanoGlobalDiscountMixin(models.AbstractModel):
    """Shared by sale.order and account.move.

    The global discount itself is the standard Odoo one: negative lines on the
    company's discount product, one per tax combination, recognised by
    ``extra_tax_data['computation_key']`` starting with ``global_discount`` (their
    base line gets ``special_type == 'global_discount'``). Taxes, journal items,
    the order -> invoice flow and e-invoicing (UBL/CII allowances) therefore stay
    untouched. This mixin only *describes* those lines for the totals block:

        Net amount                 100.00   <- amount_untaxed - discount
        Global discount (15%)      -15.00   <- sum of the discount lines
        Subtotal (net)              85.00   <- amount_untaxed (first subtotal)
        VAT 19%                     16.15
        Total                      101.15

    The description is added to ``tax_totals`` under the key
    ``repano_global_discount`` (read by the QWeb totals template and the form
    widget) and exposed as plain fields for hand-made reports (``repano_*`` fields
    declared on each document, because a Monetary field needs its currency).
    """
    _name = 'repano.global.discount.mixin'
    _description = "Global discount in the totals block"

    def _compute_repano_global_discount(self):
        for record in self:
            values = (record.tax_totals or {}).get('repano_global_discount')
            record.repano_has_global_discount = bool(values)
            record.repano_amount_before_global_discount = values['base_amount_currency'] if values else 0.0
            record.repano_global_discount_amount = values['amount_currency'] if values else 0.0
            record.repano_global_discount_percent = values['percent'] if values else 0.0
            record.repano_global_discount_label = values['label'] if values else False

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @api.model
    def _repano_is_global_discount_base_line(self, base_line):
        return base_line.get('special_type') == 'global_discount'

    @api.model
    def _repano_format_percent(self, percent):
        """15.0 -> '15', 12.5 -> '12,5' (German), 12.345 -> '12,35'."""
        text = formatLang(self.env, round(percent, 2), digits=2)
        decimal_point = self.env['res.lang']._get_data(code=self.env.lang or 'en_US').decimal_point or '.'
        if decimal_point in text:
            text = text.rstrip('0').rstrip(decimal_point)
        return text

    @api.model
    def _repano_prepare_global_discount_lines(self, base_lines, company, amount_type, amount,
                                           computation_key, grouping_function, fixed_on='net'):
        """The global discount lines for ``base_lines``, ready to become order / invoice lines.

        :param amount_type: 'percent' (``amount`` in [0, 100]) or 'fixed'
        :param fixed_on:    for 'fixed': 'net' takes ``amount`` off the untaxed amount,
                            'gross' off the total including taxes (Odoo standard)

        Odoo's own ``account.tax._prepare_global_discount_lines`` forces the VAT of
        the discount lines (``manual_tax_amounts``) so the *total* comes out at the
        cent. With several tax rates that can leave the VAT of a rate one cent off
        "rate x discounted base", and the bases of the rates one cent off the
        untaxed amount. Here the discount is a plain net amount per tax
        combination instead (split pro rata, rounding remainder on the largest
        share) and the VAT is computed on it like on any other line: the untaxed
        amount, the bases per rate and the VAT per rate always agree.

        Odoo's method is still used for 'gross' fixed amounts and when a tax is
        price-included (a net price unit would be read as gross there).
        """
        AccountTax = self.env['account.tax']

        def standard(target):
            return AccountTax._prepare_global_discount_lines(
                base_lines=base_lines,
                company=company,
                amount_type=amount_type,
                amount=target,
                computation_key=computation_key,
                grouping_function=grouping_function,
            )

        if not base_lines:
            return []
        if amount_type == 'fixed' and fixed_on == 'gross':
            return standard(amount)
        if any(tax.price_include for base_line in base_lines for tax in base_line['tax_ids']):
            if amount_type == 'percent':
                return standard(amount)
            return self._repano_standard_lines_for_net_amount(base_lines, company, amount, standard)

        currency = base_lines[0]['currency_id']
        discountable = AccountTax._prepare_discountable_base_lines(base_lines, company)
        groups = AccountTax._reduce_base_lines_with_grouping_function(
            discountable,
            grouping_function=grouping_function,
            computation_key=computation_key,
        )
        if not groups:
            return []
        group_bases = [group['tax_details']['raw_total_excluded_currency'] for group in groups]
        untaxed = sum(group_bases)
        if currency.is_zero(untaxed):
            return []
        target = currency.round(untaxed * amount / 100.0) if amount_type == 'percent' else currency.round(amount)

        shares = [currency.round(target * base / untaxed) for base in group_bases]
        largest = max(range(len(shares)), key=lambda index: abs(group_bases[index]))
        shares[largest] = currency.round(shares[largest] + target - sum(shares))

        discount_lines = []
        for group, share in zip(groups, shares):
            if currency.is_zero(share):
                continue
            discount_lines.append(AccountTax._prepare_base_line_for_taxes_computation(
                group,
                price_unit=-share,
                quantity=1.0,
                discount=0.0,
                computation_key=computation_key,
                manual_tax_amounts=None,
                manual_total_excluded_currency=None,
                manual_total_excluded=None,
            ))
        AccountTax._add_tax_details_in_base_lines(discount_lines, company)
        AccountTax._round_base_lines_tax_details(discount_lines, company)
        if company.tax_calculation_rounding_method == 'round_globally':
            self._repano_align_discount_taxes(base_lines, discount_lines, company)
        return discount_lines

    @api.model
    def _repano_align_discount_taxes(self, base_lines, discount_lines, company):
        """Round the VAT of the discount lines *together* with the document's lines.

        Odoo rounds lines with their own ``computation_key`` (as global discount
        lines have) separately, even when the company rounds globally: 12.5 % off
        300.00 @ 19 % gives 57.00 - 7.13 = 49.87 VAT, where the discounted base
        262.50 calls for 49.88. The difference between the VAT of all lines rounded
        together and the VAT of the document's lines alone is stored as the VAT of
        the discount lines (``manual_tax_amounts``, the mechanism Odoo uses for its
        own global discount lines), so each rate prints "rate x base" exactly.
        """
        AccountTax = self.env['account.tax']

        def taxes_per_tax(lines):
            copies = [AccountTax._prepare_base_line_for_taxes_computation(line) for line in lines]
            AccountTax._add_tax_details_in_base_lines(copies, company)
            AccountTax._round_base_lines_tax_details(copies, company)
            totals = {}
            for line in copies:
                for tax_data in line['tax_details']['taxes_data']:
                    amounts = totals.setdefault(tax_data['tax'], [0.0, 0.0])
                    amounts[0] += tax_data['tax_amount_currency']
                    amounts[1] += tax_data['tax_amount']
            return totals

        before = taxes_per_tax(base_lines)
        merged = [
            AccountTax._prepare_base_line_for_taxes_computation(line, computation_key=None)
            for line in discount_lines
        ]
        after = taxes_per_tax(list(base_lines) + merged)

        changed = False
        for tax, (after_currency, after_company) in after.items():
            before_currency, before_company = before.get(tax, (0.0, 0.0))
            targets = [
                tax_data
                for line in discount_lines
                for tax_data in line['tax_details']['taxes_data']
                if tax_data['tax'] == tax and not tax_data['is_reverse_charge']
            ]
            if not targets:
                continue
            for index, (key, wanted) in enumerate((
                ('tax_amount_currency', after_currency - before_currency),
                ('tax_amount', after_company - before_company),
            )):
                rounding = (discount_lines[0]['currency_id'] if index == 0 else company.currency_id)
                delta = rounding.round(wanted - sum(tax_data[key] for tax_data in targets))
                if not rounding.is_zero(delta):
                    # Onto the largest share: one cent at most in practice.
                    max(targets, key=lambda tax_data: abs(tax_data[key]))[key] += delta
                    changed = True
        if changed:
            AccountTax._fix_base_lines_tax_details_on_manual_tax_amounts(discount_lines, company)

    @api.model
    def _repano_standard_lines_for_net_amount(self, base_lines, company, amount, standard):
        """Odoo's 'fixed' lines (a gross amount) that take ``amount`` off the untaxed amount.

        Only for price-included taxes: start from the pro rata VAT, then correct the
        cent the per-rate rounding may add or take (a few rounds at most).
        """
        AccountTax = self.env['account.tax']
        currency = base_lines[0]['currency_id']

        def untaxed_of(lines):
            return sum(
                line['tax_details']['total_excluded_currency'] + line['tax_details']['delta_total_excluded_currency']
                for line in lines
            )

        discountable = AccountTax._prepare_discountable_base_lines(base_lines, company)
        untaxed = untaxed_of(discountable)
        taxes = sum(
            tax_data['tax_amount_currency']
            for line in discountable for tax_data in line['tax_details']['taxes_data']
        )
        if currency.is_zero(untaxed):
            return standard(amount)
        gross = currency.round(amount * (untaxed + taxes) / untaxed)
        discount_lines = standard(gross)
        for _attempt in range(5):
            delta = currency.round(amount + untaxed_of(discount_lines))
            if currency.is_zero(delta):
                break
            gross = currency.round(gross + delta)
            discount_lines = standard(gross)
        return discount_lines

    def _repano_add_global_discount_to_tax_totals(self, tax_totals, base_lines, currency, company):
        """Describe the global discount lines of ``base_lines`` in ``tax_totals``.

        ``base_lines`` must already carry rounded tax details (the same lines the
        tax totals were computed from). Nothing is added when there is no global
        discount line, so documents without one print exactly as before.
        """
        if not tax_totals:
            return tax_totals
        discount_lines = [line for line in base_lines if self._repano_is_global_discount_base_line(line)]
        if not discount_lines:
            return tax_totals

        amount_currency = 0.0
        amount = 0.0
        for base_line in discount_lines:
            tax_details = base_line['tax_details']
            amount_currency += tax_details['total_excluded_currency'] + tax_details['delta_total_excluded_currency']
            amount += tax_details['total_excluded'] + tax_details['delta_total_excluded']
        if currency.is_zero(amount_currency):
            return tax_totals

        # tax_totals['base_amount_currency'] is the untaxed amount *after* the
        # discount (cash rounding already taken out): add the discount back.
        base_amount_currency = tax_totals['base_amount_currency'] - amount_currency
        base_amount = tax_totals['base_amount'] - amount
        effective_percent = (-amount_currency / base_amount_currency * 100.0) if base_amount_currency else 0.0

        # The percentage typed in the discount wizard, if all lines carry the same
        # one and it still explains the amount (e.g. not when lines were added to
        # the order afterwards, or an invoice only bills part of the order).
        nominal = {
            base_line['record'].repano_global_discount_percent
            for base_line in discount_lines
            if base_line.get('record') is not None
            and 'repano_global_discount_percent' in base_line['record']._fields
        }
        percent = effective_percent
        is_percent_discount = False
        if len(nominal) == 1 and next(iter(nominal)):
            nominal_percent = next(iter(nominal))
            expected = currency.round(base_amount_currency * nominal_percent / 100.0)
            tolerance = currency.rounding * len(discount_lines) + currency.rounding / 2.0
            if abs(expected + amount_currency) <= tolerance:
                percent = nominal_percent
                is_percent_discount = True

        show_percent = is_percent_discount or company.repano_global_discount_show_percent
        label = self.env._("Global Discount")
        if show_percent and percent:
            label = self.env._("%(label)s (%(percent)s%%)", label=label, percent=self._repano_format_percent(percent))

        tax_totals['repano_global_discount'] = {
            'label': label,
            'base_label': self.env._("Net Amount"),
            'subtotal_label': self.env._("Subtotal (net)"),
            'amount_currency': amount_currency,
            'amount': amount,
            'base_amount_currency': base_amount_currency,
            'base_amount': base_amount,
            'percent': percent,
            'is_percent_discount': is_percent_discount,
            'show_percent': bool(show_percent and percent),
        }
        return tax_totals
