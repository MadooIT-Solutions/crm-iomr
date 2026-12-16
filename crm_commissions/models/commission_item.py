from odoo import fields, models


class CommissionItem(models.Model):
    _inherit = "commission.item"

    convenio_id = fields.Many2one(
        "res.partner",
        string="Convênio",
        domain="[('type_partner', '=', 'convenio')]",
        help="Convênio ao qual esta regra de comissão se aplica. "
             "Quando preenchido, a regra só será usada para vendas "
             "vinculadas a este convênio.",
    )