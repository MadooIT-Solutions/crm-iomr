# Copyright 2026 IOMR - Rodrigo
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from lxml import etree

from odoo.tests.common import TransactionCase


class TestSettlementInvoiceButton(TransactionCase):
    def test_01_invoice_button_allows_orientadora_settlements(self):
        """O Faturamento precisa faturar liquidações de Orientadora.

        O botão herdado do ``account_commission_oca`` só aparecia para
        ``agent_type == 'agent'``. A Orientadora é cadastrada com
        ``agent_type = 'orientadora'``, então o botão ficava oculto mesmo
        para usuários do grupo de faturamento. Médicos antigos continuam
        com 'agent' e seguem funcionando.
        """
        view = self.env.ref("account_commission_oca.view_settlement_form")
        arch = (
            self.env["commission.settlement"].sudo().get_view(view.id, "form")["arch"]
        )
        buttons = etree.fromstring(arch).xpath("//button[@name='action_invoice']")
        self.assertTrue(buttons, "Botão Faturar não encontrado no formulário.")
        invisible = buttons[0].get("invisible", "")
        self.assertIn("orientadora", invisible)

    def test_02_make_invoice_wizard_accepts_orientadora(self):
        """O domínio do wizard também não pode descartar a Orientadora."""
        view = self.env.ref("account_commission_oca.commission_make_invoice_form")
        arch = self.env["commission.make.invoice"].get_view(view.id, "form")["arch"]
        fields = etree.fromstring(arch).xpath("//field[@name='settlement_ids']")
        self.assertTrue(fields, "Campo settlement_ids não encontrado no wizard.")
        self.assertIn("orientadora", fields[0].get("domain", ""))
