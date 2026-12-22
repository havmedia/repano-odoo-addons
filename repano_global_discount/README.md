# Repano Global Discount

A global discount (Gesamtrabatt), as a percentage or a fixed amount, printed in the
**totals block** of quotations, sales orders and invoices instead of as product lines.
Built for **Odoo 19.0**, depends on `sale`.

```
Nettobetrag                100,00
Gesamtrabatt (15%)         -15,00
Zwischensumme (netto)       85,00
MwSt. 19%                   16,15
Gesamt                     101,15
```

Line discounts (the *Disc. %* column) are not touched.

## How it works

The discount is **booked the standard Odoo way**: negative lines on the company's
discount product (*Sales > Settings*, the same product the standard *Discount* button
uses), **one line per tax combination**. Each line carries
`extra_tax_data['computation_key'] = 'global_discount,…'`, which is how Odoo itself
recognises a global discount (`special_type = 'global_discount'`). Because of that:

* taxes and journal items are ordinary Odoo lines, so revenue is reduced per rate and
  VAT is computed on the discounted base,
* the lines go from quotation to order to invoice (and credit note) through the
  standard `_prepare_invoice_line`. The `computation_key` travels in `extra_tax_data`,
  the percentage in the new `repano_global_discount_percent` field,
* e-invoicing (UBL / CII / XRechnung in `account_edi_ubl_cii`) keeps sending them as
  document-level allowances.

The module only changes how the lines are **calculated** (see below) and **shown**:

| Where | What |
|---|---|
| `tax_totals` (sale.order, account.move) | adds the key `repano_global_discount`: `base_amount_currency` (net amount before the discount), `amount_currency` (negative), `percent`, `label`, `base_label`, `subtotal_label`, plus the same amounts in company currency |
| PDF / portal (`account.document_tax_totals_template`, company-currency box) | rows *Nettobetrag* and *Gesamtrabatt (x%)* before the first subtotal, which is renamed *Zwischensumme (netto)* |
| Form view totals widget (`account.TaxTotalsField`) | the same rows |
| Line tables of the standard reports and the portal | discount lines are hidden (`_get_order_lines_to_report`, `_get_move_lines_to_report`) |
| Documents without a global discount | unchanged, nothing is added |

### Entering the discount

* **Quotation / order:** the standard **Discount** button (needs *Discounts* in Sales
  settings), with *Global Discount* (%) or *Fixed Amount*. Added options: *Fixed amount
  reduces* (untaxed amount / total incl. taxes) and *Replace existing global discount*
  (default on). That option works as long as the order is not confirmed. **0 %** removes
  the discount.
* **Customer invoice / credit note (draft):** new **Global Discount** button below the
  invoice lines, with the same options.

### Settings (Sales > Settings > Pricing > Global Discount, per company)

* **Fixed Global Discounts Reduce:** *Untaxed amount* (default: 50,00 off the net
  amount, and the VAT goes down with it) or *Total incl. taxes* (Odoo standard: 50,00
  off the amount payable).
* **Show Percentage of Fixed Global Discounts** (default on): for a fixed amount, the
  label shows its share of the net amount, e.g. *Gesamtrabatt (13,51%)*. A percentage
  discount always shows its percentage.

## Calculation and several tax rates

* The discount is split **pro rata over the tax combinations** of the discountable
  lines. Each share is rounded, and the rounding remainder goes to the largest share,
  so the shares add up exactly to the discount.
* Each share is a plain net line, and its VAT is computed like any other line.
  If the company **rounds globally** (as `l10n_de` sets up), the discount lines' VAT is
  set so that **VAT per rate = rate × (base per rate after the discount)**, exactly to
  the cent. Odoo's own wizard rounds discount lines on their own and can be a cent off
  there (e.g. 12.5 % off 300 € @ 19 %: Odoo 49,87 €, this module 49,88 € = 19 % of 262,50 €).
  It uses the same `manual_tax_amounts` mechanism Odoo uses for its own discount lines.
* If the company **rounds per line**, the discount line's VAT is rounded on its own,
  like any other line.
* **Price-included taxes** and **fixed amounts on the total incl. taxes** use Odoo's
  standard calculation. For tax-included prices, the net amount is still hit exactly.

The percentage shown is the one entered if it still explains the amount, within the
lines' rounding. Otherwise (lines added after the discount, an invoice billing only part
of the order, two discounts stacked) the effective share of the net amount is shown.

## Custom reports and report builders

Plain fields on `sale.order` and `account.move`:

| Field | Example |
|---|---|
| `repano_has_global_discount` | True |
| `repano_amount_before_global_discount` | 100,00 (Nettobetrag) |
| `repano_global_discount_amount` | -15,00 |
| `repano_global_discount_percent` | 15.0 |
| `repano_global_discount_label` | "Gesamtrabatt (15%)" (customer language) |

In a report builder's totals element (e.g. the HAV Report Builder):

* Row *Nettobetrag*: expr `o.repano_amount_before_global_discount`, condition `o.repano_has_global_discount`
* Row with label `{{ o.repano_global_discount_label }}`: expr `o.repano_global_discount_amount`, condition `o.repano_has_global_discount`
* Row *Zwischensumme (netto)*: expr `o.amount_untaxed` (unchanged meaning: untaxed amount after the discount)

Line table source without the discount lines: `o._repano_lines_without_global_discount()`.
It hides nothing else, so section subtotals of the builder stay intact.

## Limits

* The order's discount line is invoiced in full with the **first** invoice (standard
  Odoo, `invoice_policy = order`). With partial invoicing the percentage on that invoice
  becomes the effective one.
* A percentage discount is **not recomputed automatically** when lines change
  afterwards. Apply it again (it replaces the old one), the label then shows the
  effective percentage until you do.
* On a confirmed order the old discount lines cannot be removed (standard rule), so a
  new discount is added on top.
* With this module installed, Odoo's own `sale` test `TestTaxesGlobalDiscountSale`
  fails by design: it asserts the exact `tax_totals` dict and Odoo's own rounding of
  the discount wizard.

## Tests

`tests/test_global_discount.py` (25 cases) and `tests/test_ui.py` (form view tour):

```
odoo -d <db> -u repano_global_discount --test-tags /repano_global_discount --stop-after-init
```
