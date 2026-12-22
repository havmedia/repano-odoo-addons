from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    hav_global_discount_show_percent = fields.Boolean(
        related='company_id.hav_global_discount_show_percent', readonly=False)
    hav_global_discount_fixed_on = fields.Selection(
        related='company_id.hav_global_discount_fixed_on', readonly=False)
