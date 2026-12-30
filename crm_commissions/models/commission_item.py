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
    multiply_fixed_by_qty = fields.Boolean(
        string="Multiplicar Valor Fixo",
        default=True,
        help=(
            "When enabled, the fixed commission amount is multiplied by the "
            "quantity from the sale order line to calculate the commission. "
            "When disabled, the fixed amount is used as-is regardless of quantity."
        ),
    )