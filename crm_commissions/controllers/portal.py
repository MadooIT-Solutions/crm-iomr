import os
from datetime import date, timedelta

from odoo import http
from odoo.http import request


def _brfmt(val):
    return f"{val or 0.0:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _settlement_portal_data(settlements, date_from, date_to):
    """Dados dos repasses exibidos no portal.

    Cada linha leva o nome do paciente. O fechamento leva os dados da fatura
    gerada para pagamento do médico (``commission.settlement.invoice_id``):
    data de pagamento, data de vencimento e status.
    """
    settlement_data = []
    for settlement in settlements:
        if date_from and settlement.date_from and str(settlement.date_from) < date_from:
            continue
        if date_to and settlement.date_from and str(settlement.date_from) > date_to:
            continue
        invoice = settlement.invoice_id
        payment_date = invoice._get_settlement_payment_date() if invoice else False
        info = {
            "settlement": settlement,
            "generated_invoice_state": invoice.state if invoice else "",
            "generated_invoice_payment_state": invoice.payment_state if invoice else "",
            "generated_invoice_due_date": invoice.invoice_date_due.strftime("%d/%m/%Y")
            if invoice and invoice.invoice_date_due
            else "-",
            "generated_invoice_payment_date": payment_date.strftime("%d/%m/%Y")
            if payment_date
            else "-",
            "lines": [],
        }
        for line in settlement.line_ids:
            order_name = ""
            invoice_state = ""
            payment_state = ""
            inv_line = (
                line.invoice_line_id
                or line.invoice_agent_line_id.object_id
            )
            if inv_line and inv_line.move_id:
                invoice_state = inv_line.move_id.state
                payment_state = inv_line.move_id.payment_state
                order_name = inv_line.move_id.invoice_origin or ""
            patient = line.partner_id or (
                inv_line.move_id.partner_id if inv_line and inv_line.move_id else False
            )
            info["lines"].append(
                {
                    "line": line,
                    "patient_name": patient.name if patient else "-",
                    "order_name": order_name,
                    "invoice_state": invoice_state,
                    "payment_state": payment_state,
                }
            )
        settlement_data.append(info)
    return settlement_data


class CustomerPortal(http.Controller):

    @http.route(
        ["/my/opportunities", "/my/opportunities/page/<int:page>"],
        type="http",
        auth="user",
        website=True,
    )
    def my_opportunities(self, page=1, **kw):
        partner = request.env.user.partner_id
        if partner.type_partner not in ("doctorint", "doctorext"):
            return request.redirect("/my")

        show_all = partner.show_all_values
        today = date.today()
        date_from = kw.get("date_from")
        date_to = kw.get("date_to")
        if not date_from:
            date_from = (today - timedelta(days=30)).strftime("%Y-%m-%d")
        if not date_to:
            date_to = today.strftime("%Y-%m-%d")

        domain_open = [
            ("doctor", "=", partner.id),
            ("type", "=", "opportunity"),
            ("probability", ">", 0),
        ]
        if date_from:
            domain_open.append(("create_date", ">=", date_from + " 00:00:00"))
        if date_to:
            domain_open.append(("create_date", "<=", date_to + " 23:59:59"))

        open_opportunities = request.env["crm.lead"].search(
            domain_open, order="create_date desc",
        )

        domain_lost = [
            ("doctor", "=", partner.id),
            ("type", "=", "opportunity"),
            ("probability", "=", 0),
        ]
        if date_from:
            domain_lost.append(("create_date", ">=", date_from + " 00:00:00"))
        if date_to:
            domain_lost.append(("create_date", "<=", date_to + " 23:59:59"))

        lost_opportunities = request.env["crm.lead"].with_context(active_test=False).search(
            domain_lost, order="create_date desc",
        )

        commission_rate = partner.commission_id.fix_qty or 0.0

        follow_up = request.env["crm.stage"].search([("name", "=", "Follow-up")], limit=1)
        negociacao = request.env["crm.stage"].search([("name", "=", "Negociação")], limit=1)
        ganho_convenio = request.env["crm.stage"].search([("name", "=", "GANHO - 100% CONVÊNIO")], limit=1)
        wanted_stages = [s for s in (follow_up, negociacao, ganho_convenio) if s]
        wanted_stages.sort(key=lambda s: s.sequence)

        opportunities_by_stage = []
        total_opps = 0
        total_commission_val = 0.0
        summary_cards_html = ""
        for stage in wanted_stages:
            opps = open_opportunities.filtered(lambda l, s=stage: l.stage_id == s)
            stage_name = stage.sudo().name
            stage_count = len(opps)
            stage_commission = sum(
                opp.expected_revenue * (opp.commission_percent or commission_rate)
                / 100.0
                for opp in opps
            )
            total_opps += stage_count
            total_commission_val += stage_commission
            stage_commission_fmt = _brfmt(stage_commission)
            tooltip_map = {"Follow-up": "Oportunidades em fase de Follow-up (acompanhamento)", "Negocia\u00e7\u00e3o": "Oportunidades em fase de Negocia\u00e7\u00e3o"}
            stage_tooltip = tooltip_map.get(stage_name, "Oportunidades neste est\u00e1gio")
            card_html = (
                '<div class="card o_portal_commission_card" style="min-width:160px">'
                '<div class="card-body py-3 px-3 text-center" style="background-color:#8EBAA6;border-radius:12px">'
                '<div class="fw-bold small text-uppercase mb-1" style="color:#ffffff" title="%s">'
                % stage_tooltip
                + stage_name
                + '</div>'
                "<div>"
                '<span class="badge me-1" style="background:rgba(255,255,255,0.2);color:#ffffff">'
                + str(stage_count)
            )
            if show_all:
                card_html += (
                    '</span>'
                    '<span class="ms-1 small fw-bold" style="color:#ffffff">R$ '
                    + stage_commission_fmt
                )
            card_html += "</span></div></div></div>"
            summary_cards_html += card_html

            opportunity_data = [
                {
                    "id": opp.id,
                    "name": opp.name,
                    "stage_name": stage_name,
                    "partner_name": opp.sudo().partner_id.name or "-",
                    "email_from": opp.email_from or "",
                    "phone": opp.phone or "",
                    "mobile": opp.mobile or "",
                    "date_str": opp.create_date.strftime("%d/%m/%Y")
                    if opp.create_date
                    else "-",
                    "referred_names": ", ".join(
                        opp.sudo().referred_partner.mapped("name")
                    )
                    or "-",
                    "expected_revenue_fmt": _brfmt(opp.expected_revenue or 0.0) if show_all else "",
                    "commission_fmt": _brfmt(
                        opp.expected_revenue
                        * (opp.commission_percent or commission_rate)
                        / 100.0
                    ) if show_all else "",
                    "probability": opp.probability or 0,
                    "priority": opp.priority or "",
                    "date_deadline": opp.date_deadline.strftime("%d/%m/%Y")
                    if opp.date_deadline
                    else "",
                    "user_name": opp.user_id.sudo().name or "",
                    "team_name": opp.team_id.sudo().name or "",
                    "source_name": opp.source_id.sudo().name or "",
                    "campaign_name": opp.campaign_id.sudo().name or "",
                    "tag_names": ", ".join(opp.sudo().tag_ids.mapped("name")) or "",
                    "street": opp.street or "",
                    "street2": opp.street2 or "",
                    "city": opp.city or "",
                    "state_name": opp.state_id.sudo().name or "",
                    "zip": opp.zip or "",
                    "create_date": opp.create_date.strftime("%d/%m/%Y %H:%M")
                    if opp.create_date
                    else "",
                    "date_open": opp.date_open.strftime("%d/%m/%Y")
                    if opp.date_open
                    else "",
                    "commission_percent": opp.commission_percent or 0,
                    "discount_percent": opp.discount_percent or 0,
                    "margin_percent": opp.margin_percent or 0,
                    "is_crm_score": opp.is_crm_score or 0,
                    "description": opp.description or "",
                }
                for opp in opps
            ]
            opportunities_by_stage.append(
                {
                    "stage_name": stage_name,
                    "count": stage_count,
                    "data": opportunity_data,
                }
            )

        total_commission_fmt = _brfmt(total_commission_val) if show_all else ""
        total_card_html = (
            '<div class="card o_portal_commission_card" style="min-width:160px">'
            '<div class="card-body py-3 px-3 text-center" style="background-color:#8EBAA6;border-radius:12px">'
            '<div class="fw-bold small text-uppercase mb-1" style="color:#ffffff" title="Total de oportunidades e repasses em todos os est\u00e1gios">Total</div>'
            "<div>"
            '<span class="badge me-1" style="background:rgba(255,255,255,0.2);color:#ffffff">'
            + str(total_opps)
        )
        if show_all:
            total_card_html += (
                '</span>'
                '<span class="ms-1 small fw-bold" style="color:#ffffff">R$ '
                + total_commission_fmt
            )
        total_card_html += "</span></div></div></div>"

        accordion_html = ""
        for group in opportunities_by_stage:
            rows = ""
            for d in group["data"]:
                if show_all:
                    rows += (
                        "<tr>"
                        "<td>%s</td>"
                        "<td>%s</td><td>%s</td><td>%s</td>"
                        "<td>R$ %s</td><td>R$ %s</td>"
                        "</tr>"
                        % (
                            d["name"],
                            d["partner_name"],
                            d["date_str"],
                            d["referred_names"],
                            d["expected_revenue_fmt"],
                            d["commission_fmt"],
                        )
                    )
                else:
                    rows += (
                        "<tr>"
                        "<td>%s</td>"
                        "<td>%s</td><td>%s</td><td>%s</td>"
                        "</tr>"
                        % (
                            d["name"],
                            d["partner_name"],
                            d["date_str"],
                            d["referred_names"],
                        )
                    )
            headers = '<th title="Nome da oportunidade registrada no CRM">Oportunidade</th><th title="Nome do paciente vinculado \u00e0 oportunidade">Paciente</th><th title="Data em que a oportunidade foi criada">Data da Indica\u00e7\u00e3o</th><th title="Profissional que indicou o paciente">Indica\u00e7\u00e3o</th>'
            if show_all:
                headers += '<th title="Receita esperada para esta oportunidade">Expectativa</th><th title="Valor estimado do repasse para esta oportunidade">Repasse</th>'
            accordion_html += (
                '<details class="mb-3" style="cursor:pointer">'
                '<summary class="fw-bold py-2 px-3" style="background-color:#8EBAA6;color:#ffffff;border-radius:8px;font-size:12px;text-transform:uppercase;letter-spacing:0.5px">'
                "%s"
                '<span class="badge ms-2" style="background-color:#6A6D70;color:#ffffff">%d</span>'
                "</summary>"
                '<table class="table table-striped mb-0 mt-2">'
                "<thead><tr>%s</tr></thead><tbody>%s</tbody></table></details>"
                % (group["stage_name"], group["count"], headers, rows)
            )

        commissions = request.env["commission.settlement"].sudo().search(
            [("agent_id", "=", partner.id)],
            order="date_from desc",
        )

        settlement_data = _settlement_portal_data(commissions, date_from, date_to)

        settled_order_names = set()
        for s in settlement_data:
            for line_data in s["lines"]:
                if line_data["order_name"]:
                    for name in line_data["order_name"].split(", "):
                        settled_order_names.add(name.strip())

        pending_agents = request.env["sale.order.line.agent"].sudo().search([
            ("agent_id", "=", partner.id),
            ("object_id.order_id.state", "=", "sale"),
        ])

        pending_data = []
        pending_by_order = {}
        for agent_line in pending_agents:
            order = agent_line.object_id.order_id
            if order.name in settled_order_names:
                continue
            if date_from and order.date_order and str(order.date_order.date()) < date_from:
                continue
            if date_to and order.date_order and str(order.date_order.date()) > date_to:
                continue
            order_id = order.id
            opportunity = order.opportunity_id
            if order_id not in pending_by_order:
                pending_by_order[order_id] = {
                    "order_name": order.name,
                    "partner_name": order.sudo().partner_id.name or "-",
                    "order_date": order.date_order.strftime("%d/%m/%Y") if order.date_order else "",
                    "opportunity_name": opportunity.name if opportunity else "-",
                    "referred_names": ", ".join(
                        order.sudo().referred_partner.mapped("name")
                    ) or "-",
                    "amount": 0.0,
                }
            pending_by_order[order_id]["amount"] += agent_line.amount or 0.0
        for vals in pending_by_order.values():
            vals["amount_fmt"] = _brfmt(vals["amount"])
            pending_data.append(vals)

        uninvoiced_orders = request.env["sale.order"].search([
            ("doctor_id", "=", partner.id),
            ("state", "=", "sale"),
            ("invoice_status", "=", "to invoice"),
        ], order="date_order desc")

        uninvoiced_orders_data = []
        for order in uninvoiced_orders:
            if date_from and order.date_order and str(order.date_order.date()) < date_from:
                continue
            if date_to and order.date_order and str(order.date_order.date()) > date_to:
                continue
            opportunity = order.opportunity_id
            comm_pct = (
                opportunity.commission_percent
                if opportunity and opportunity.commission_percent
                else commission_rate
            )
            uninvoiced_orders_data.append({
                "order_name": order.name,
                "partner_name": order.sudo().partner_id.name or "-",
                "order_date": order.date_order.strftime("%d/%m/%Y") if order.date_order else "",
                "opportunity_name": opportunity.name if opportunity else "-",
                "commission_fmt": _brfmt(
                    (order.amount_total or 0.0) * comm_pct / 100.0
                ),
            })

        ganhos_total = 0.0
        faturado_total = 0.0
        nao_faturado_total = 0.0
        for s in settlement_data:
            state = s["settlement"].state
            for line_data in s["lines"]:
                val = line_data["line"].settled_amount or 0.0
                if state != "cancel":
                    ganhos_total += val
                if line_data["invoice_state"] == "posted":
                    faturado_total += val
                elif state not in ("cancel",):
                    nao_faturado_total += val

        for pd in pending_data:
            amt = pd["amount"] or 0.0
            ganhos_total += amt
            nao_faturado_total += amt

        ganhos_total_fmt = _brfmt(ganhos_total) if show_all else ""
        faturado_total_fmt = _brfmt(faturado_total) if show_all else ""
        nao_faturado_total_fmt = _brfmt(nao_faturado_total) if show_all else ""

        lost_data = []
        for opp in lost_opportunities:
            lost_data.append({
                "name": opp.name,
                "partner_name": opp.sudo().partner_id.name or "-",
                "date_str": opp.create_date.strftime("%d/%m/%Y")
                if opp.create_date
                else "-",
                "referred_names": ", ".join(
                    opp.sudo().referred_partner.mapped("name")
                )
                or "-",
                "expected_revenue_fmt": _brfmt(opp.expected_revenue or 0.0) if show_all else "",
                "lost_reason": opp.lost_reason_id.sudo().name or "-",
            })

        return request.render(
            "crm_commissions.portal_my_opportunities_list",
            {
                "open_opportunities": open_opportunities,
                "summary_cards_html": summary_cards_html,
                "total_card_html": total_card_html,
                "accordion_html": accordion_html,
                "settlements": settlement_data,
                "pending_data": pending_data,
                "uninvoiced_orders_data": uninvoiced_orders_data,
                "ganhos_total_fmt": ganhos_total_fmt,
                "faturado_total_fmt": faturado_total_fmt,
                "nao_faturado_total_fmt": nao_faturado_total_fmt,
                "lost_data": lost_data,
                "show_all_values": show_all,
                "date_from": date_from,
                "date_to": date_to,
            },
        )

    @http.route(
        ["/my/opportunity/<int:lead_id>"],
        type="http",
        auth="user",
        website=True,
    )
    def my_opportunity_detail(self, lead_id, **kw):
        return request.redirect("/my/opportunities")

    @http.route(
        ["/my/indicacoes", "/my/indicacoes/page/<int:page>"],
        type="http",
        auth="user",
        website=True,
    )
    def my_indicacoes(self, page=1, **kw):
        partner = request.env.user.partner_id
        if partner.type_partner not in ("doctorint", "doctorext"):
            return request.redirect("/my")

        show_all = False
        today = date.today()
        date_from = kw.get("date_from")
        date_to = kw.get("date_to")
        if not date_from:
            date_from = (today - timedelta(days=30)).strftime("%Y-%m-%d")
        if not date_to:
            date_to = today.strftime("%Y-%m-%d")

        domain_open = [
            "|",
            ("doctor", "=", partner.id),
            ("referred_partner", "in", partner.id),
            ("type", "=", "opportunity"),
            ("stage_id.is_won", "=", False),
            ("referred_partner", "!=", False),
        ]
        if date_from:
            domain_open.append(("create_date", ">=", date_from + " 00:00:00"))
        if date_to:
            domain_open.append(("create_date", "<=", date_to + " 23:59:59"))

        open_opportunities = request.env["crm.lead"].search(
            domain_open, order="create_date desc",
        )

        domain_lost = [
            "|",
            ("doctor", "=", partner.id),
            ("referred_partner", "in", partner.id),
            ("type", "=", "opportunity"),
            ("active", "=", False),
            ("referred_partner", "!=", False),
        ]
        if date_from:
            domain_lost.append(("create_date", ">=", date_from + " 00:00:00"))
        if date_to:
            domain_lost.append(("create_date", "<=", date_to + " 23:59:59"))

        lost_opportunities = request.env["crm.lead"].with_context(active_test=False).search(
            domain_lost, order="create_date desc",
        )

        commission_rate = partner.commission_id.fix_qty or 0.0

        # Split the open opportunities by origin: where the portal user is the
        # doctor and where they indicated another doctor.
        my_patients = open_opportunities.filtered(
            lambda l: l.doctor == partner and l.referred_partner
        )
        my_indications = open_opportunities.filtered(
            lambda l: l.doctor != partner and partner in l.referred_partner
        )

        opportunities_by_stage = []
        total_opps = 0
        total_commission_val = 0.0
        summary_cards_html = ""
        for stage in open_opportunities.stage_id.sorted(lambda s: s.sequence):
            opps = open_opportunities.filtered(lambda l, s=stage: l.stage_id == s)
            stage_name = stage.sudo().name
            stage_count = len(opps)
            stage_commission = sum(
                opp.expected_revenue * (opp.commission_percent or commission_rate)
                / 100.0
                for opp in opps
            )
            total_opps += stage_count
            total_commission_val += stage_commission
            stage_commission_fmt = _brfmt(stage_commission)
            tooltip_map = {"Follow-up": "Oportunidades em fase de Follow-up (acompanhamento)", "Negocia\u00e3o": "Oportunidades em fase de Negocia\u00e7\u00e3o"}
            stage_tooltip = tooltip_map.get(stage_name, "Oportunidades neste est\u00e1gio")
            card_html = (
                '<div class="card o_portal_commission_card" style="min-width:160px">'
                '<div class="card-body py-3 px-3 text-center" style="background-color:#8EBAA6;border-radius:12px">'
                '<div class="fw-bold small text-uppercase mb-1" style="color:#ffffff" title="%s">'
                % stage_tooltip
                + stage_name
                + '</div>'
                "<div>"
                '<span class="badge me-1" style="background:rgba(255,255,255,0.2);color:#ffffff">'
                + str(stage_count)
            )
            if show_all:
                card_html += (
                    '</span>'
                    '<span class="ms-1 small fw-bold" style="color:#ffffff">R$ '
                    + stage_commission_fmt
                )
            card_html += "</span></div></div></div>"
            summary_cards_html += card_html

            opportunity_data = [
                {
                    "id": opp.id,
                    "name": opp.name,
                    "stage_name": stage_name,
                    "partner_name": opp.sudo().partner_id.name or "-",
                    "email_from": opp.email_from or "",
                    "phone": opp.phone or "",
                    "mobile": opp.mobile or "",
                    "date_str": opp.create_date.strftime("%d/%m/%Y")
                    if opp.create_date
                    else "-",
                    "referred_names": ", ".join(
                        opp.sudo().referred_partner.mapped("name")
                    )
                    or "-",
                    "expected_revenue_fmt": _brfmt(opp.expected_revenue or 0.0) if show_all else "",
                    "commission_fmt": _brfmt(
                        opp.expected_revenue
                        * (opp.commission_percent or commission_rate)
                        / 100.0
                    ) if show_all else "",
                    "probability": opp.probability or 0,
                    "priority": opp.priority or "",
                    "date_deadline": opp.date_deadline.strftime("%d/%m/%Y")
                    if opp.date_deadline
                    else "",
                    "user_name": opp.user_id.sudo().name or "",
                    "team_name": opp.team_id.sudo().name or "",
                    "source_name": opp.source_id.sudo().name or "",
                    "campaign_name": opp.campaign_id.sudo().name or "",
                    "tag_names": ", ".join(opp.sudo().tag_ids.mapped("name")) or "",
                    "street": opp.street or "",
                    "street2": opp.street2 or "",
                    "city": opp.city or "",
                    "state_name": opp.state_id.sudo().name or "",
                    "zip": opp.zip or "",
                    "create_date": opp.create_date.strftime("%d/%m/%Y %H:%M")
                    if opp.create_date
                    else "",
                    "date_open": opp.date_open.strftime("%d/%m/%Y")
                    if opp.date_open
                    else "",
                    "commission_percent": opp.commission_percent or 0,
                    "discount_percent": opp.discount_percent or 0,
                    "margin_percent": opp.margin_percent or 0,
                    "is_crm_score": opp.is_crm_score or 0,
                    "description": opp.description or "",
                }
                for opp in opps
            ]
            opportunities_by_stage.append(
                {
                    "stage_name": stage_name,
                    "count": stage_count,
                    "data": opportunity_data,
                }
            )

        won_domain = [
            "|",
            ("doctor", "=", partner.id),
            ("referred_partner", "in", partner.id),
            ("type", "=", "opportunity"),
            ("stage_id.is_won", "=", True),
            ("referred_partner", "!=", False),
        ]
        if date_from:
            won_domain.append(("create_date", ">=", date_from + " 00:00:00"))
        if date_to:
            won_domain.append(("create_date", "<=", date_to + " 23:59:59"))
        won_opportunities = request.env["crm.lead"].search(won_domain)
        won_commission = sum(
            opp.expected_revenue * (opp.commission_percent or commission_rate) / 100.0
            for opp in won_opportunities
        )
        ganhos_card_html = (
            '<div class="card o_portal_commission_card" style="min-width:160px">'
            '<div class="card-body py-3 px-3 text-center" style="background-color:#8EBAA6;border-radius:12px">'
            '<div class="fw-bold small text-uppercase mb-1" style="color:#ffffff" title="Total de oportunidades ganhas no período">Ganhos</div>'
            "<div>"
            '<span class="badge me-1" style="background:rgba(255,255,255,0.2);color:#ffffff">'
            + str(len(won_opportunities))
        )
        if show_all:
            ganhos_card_html += (
                '</span>'
                '<span class="ms-1 small fw-bold" style="color:#ffffff">R$ '
                + _brfmt(won_commission)
            )
        ganhos_card_html += "</span></div></div></div>"
        summary_cards_html += ganhos_card_html

        total_commission_fmt = _brfmt(total_commission_val) if show_all else ""
        total_card_html = (
            '<div class="card o_portal_commission_card" style="min-width:160px">'
            '<div class="card-body py-3 px-3 text-center" style="background-color:#8EBAA6;border-radius:12px">'
            '<div class="fw-bold small text-uppercase mb-1" style="color:#ffffff" title="Total de oportunidades e repasses em todos os est\u00e1gios">Total</div>'
            "<div>"
            '<span class="badge me-1" style="background:rgba(255,255,255,0.2);color:#ffffff">'
            + str(total_opps)
        )
        if show_all:
            total_card_html += (
                '</span>'
                '<span class="ms-1 small fw-bold" style="color:#ffffff">R$ '
                + total_commission_fmt
            )
        total_card_html += "</span></div></div></div>"

        def _indicacoes_table(opps, origin_key):
            if origin_key == "indicou":
                doctor_header = (
                    '<th title="Médico que recebeu a indicação">Médico que recebeu</th>'
                )

                def doctor_cell(opp):
                    return opp.sudo().doctor.name or "-"

            else:
                doctor_header = (
                    '<th title="Médico que indicou o paciente">Médico que indicou</th>'
                )

                def doctor_cell(opp):
                    return ", ".join(
                        opp.sudo().referred_partner.mapped("name")
                    ) or "-"

            headers = (
                '<th title="Nome da oportunidade registrada no CRM">Oportunidade</th>'
                '<th title="Nome do paciente vinculado à oportunidade">Paciente</th>'
                '<th title="Data em que a oportunidade foi criada">Data da Indicação</th>'
                + doctor_header
            )
            if show_all:
                headers += (
                    '<th title="Receita esperada para esta oportunidade">Expectativa</th>'
                    '<th title="Valor estimado do repasse para esta oportunidade">Repasse</th>'
                )
            headers += '<th title="Estágio atual da oportunidade">Estágio</th>'
            rows = ""
            for opp in sorted(
                opps,
                key=lambda o: (
                    o.sudo().stage_id.sequence or 0,
                    -(o.create_date.timestamp() if o.create_date else 0),
                ),
            ):
                cells = (
                    "<td>%s</td>"
                    "<td>%s</td>"
                    "<td>%s</td>"
                    "<td>%s</td>"
                    % (
                        opp.name,
                        opp.sudo().partner_id.name or "-",
                        opp.create_date.strftime("%d/%m/%Y")
                        if opp.create_date
                        else "-",
                        doctor_cell(opp),
                    )
                )
                if show_all:
                    cells += "<td>R$ %s</td><td>R$ %s</td>" % (
                        _brfmt(opp.expected_revenue or 0.0),
                        _brfmt(
                            opp.expected_revenue
                            * (opp.commission_percent or commission_rate)
                            / 100.0
                        ),
                    )
                cells += "<td>%s</td>" % (opp.sudo().stage_id.name or "-")
                rows += "<tr>%s</tr>" % cells
            if not rows:
                rows = (
                    '<tr><td colspan="%d" class="text-muted">Nenhuma oportunidade no período.</td></tr>'
                    % (7 if show_all else 5)
                )
            return (
                '<table class="table table-striped mb-0 mt-2">'
                "<thead><tr>%s</tr></thead><tbody>%s</tbody></table>"
                % (headers, rows)
            )

        accordion_html = ""
        for origin_name, origin_key, origin_opps in (
            ("O que o médico indicou", "indicou", my_indications),
            ("O que foi indicado", "indicado", my_patients),
        ):
            accordion_html += (
                '<div class="mb-4">'
                '<div class="fw-bold py-2 px-3 mb-2" style="background-color:#8EBAA6;color:#ffffff;border-radius:8px;font-size:12px;text-transform:uppercase;letter-spacing:0.5px">'
                "%s"
                '<span class="badge ms-2" style="background-color:#6A6D70;color:#ffffff">%d</span>'
                "</div>%s</div>"
                % (origin_name, len(origin_opps), _indicacoes_table(origin_opps, origin_key))
            )

        # Fetch settlement data (repasses)
        commissions = request.env["commission.settlement"].sudo().search(
            [("agent_id", "=", partner.id)],
            order="date_from desc",
        )

        settlement_data = _settlement_portal_data(commissions, date_from, date_to)

        settled_order_names = set()
        for s in settlement_data:
            for line_data in s["lines"]:
                if line_data["order_name"]:
                    for name in line_data["order_name"].split(", "):
                        settled_order_names.add(name.strip())

        pending_agents = request.env["sale.order.line.agent"].sudo().search([
            ("agent_id", "=", partner.id),
            ("object_id.order_id.state", "=", "sale"),
        ])

        pending_data = []
        pending_by_order = {}
        for agent_line in pending_agents:
            order = agent_line.object_id.order_id
            if order.name in settled_order_names:
                continue
            if date_from and order.date_order and str(order.date_order.date()) < date_from:
                continue
            if date_to and order.date_order and str(order.date_order.date()) > date_to:
                continue
            order_id = order.id
            opportunity = order.opportunity_id
            referred = (
                opportunity.referred_partner
                if opportunity and opportunity.referred_partner
                else order.referred_partner
            )
            if partner in referred:
                origin = "indicou"
            elif referred:
                origin = "indicado"
            else:
                origin = False
            if order_id not in pending_by_order:
                receiving_doctor = (
                    opportunity.doctor if opportunity else order.doctor_id
                )
                pending_by_order[order_id] = {
                    "order_name": order.name,
                    "partner_name": order.sudo().partner_id.name or "-",
                    "order_date": order.date_order.strftime("%d/%m/%Y") if order.date_order else "",
                    "opportunity_name": opportunity.name if opportunity else "-",
                    "referred_names": ", ".join(
                        order.sudo().referred_partner.mapped("name")
                    ) or "-",
                    "indicated_by_names": ", ".join(
                        referred.mapped("name")
                    ) or "-",
                    "doctor_name": receiving_doctor.sudo().name
                    if receiving_doctor
                    else "-",
                    "stage_name": opportunity.stage_id.name
                    if opportunity and opportunity.stage_id
                    else "-",
                    "origin": origin,
                    "amount": 0.0,
                }
            pending_by_order[order_id]["amount"] += agent_line.amount or 0.0
        for vals in pending_by_order.values():
            vals["amount_fmt"] = _brfmt(vals["amount"])
            pending_data.append(vals)

        def _pending_table(rows, origin_key):
            if origin_key == "indicou":
                doctor_header = (
                    '<th title="Médico que recebeu a indicação">Médico que recebeu</th>'
                )
            else:
                doctor_header = (
                    '<th title="Médico que indicou o paciente">Médico que indicou</th>'
                )
            headers = (
                '<th title="Número do pedido de venda gerado">Pedido</th>'
                '<th title="Nome do paciente no pedido">Paciente</th>'
                '<th title="Data do pedido de venda">Data</th>'
                '<th title="Oportunidade de origem no CRM">Oportunidade</th>'
                + doctor_header
            )
            if show_all:
                headers += '<th title="Valor do repasse gerado pelo pedido">Valor</th>'
            headers += '<th title="Estágio atual da oportunidade de origem">Estágio</th>'
            body = ""
            for pd in rows:
                doctor_value = (
                    pd["doctor_name"]
                    if origin_key == "indicou"
                    else pd["indicated_by_names"]
                )
                body += (
                    "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>%s<td>%s</td></tr>"
                    % (
                        pd["order_name"],
                        pd["partner_name"],
                        pd["order_date"],
                        pd["opportunity_name"],
                        doctor_value,
                        "<td>R$ %s</td>" % pd["amount_fmt"] if show_all else "",
                        pd["stage_name"],
                    )
                )
            return (
                '<table class="table table-striped">'
                "<thead><tr>%s</tr></thead><tbody>%s</tbody></table>"
                % (headers, body)
            )

        pending_html = ""
        for origin_title, origin_key in (
            ("O que o médico indicou", "indicou"),
            ("O que foi indicado", "indicado"),
        ):
            origin_rows = [pd for pd in pending_data if pd["origin"] == origin_key]
            if origin_rows:
                pending_html += (
                    '<h5 class="text-muted mt-3">%s</h5>%s'
                    % (origin_title, _pending_table(origin_rows, origin_key))
                )

        uninvoiced_orders = request.env["sale.order"].search([
            ("doctor_id", "=", partner.id),
            ("state", "=", "sale"),
            ("invoice_status", "=", "to invoice"),
        ], order="date_order desc")

        uninvoiced_orders_data = []
        for order in uninvoiced_orders:
            if date_from and order.date_order and str(order.date_order.date()) < date_from:
                continue
            if date_to and order.date_order and str(order.date_order.date()) > date_to:
                continue
            opportunity = order.opportunity_id
            comm_pct = (
                opportunity.commission_percent
                if opportunity and opportunity.commission_percent
                else commission_rate
            )
            uninvoiced_orders_data.append({
                "order_name": order.name,
                "partner_name": order.sudo().partner_id.name or "-",
                "order_date": order.date_order.strftime("%d/%m/%Y") if order.date_order else "",
                "opportunity_name": opportunity.name if opportunity else "-",
                "commission_fmt": _brfmt(
                    (order.amount_total or 0.0) * comm_pct / 100.0
                ),
            })

        ganhos_total = 0.0
        faturado_total = 0.0
        nao_faturado_total = 0.0
        for s in settlement_data:
            state = s["settlement"].state
            for line_data in s["lines"]:
                val = line_data["line"].settled_amount or 0.0
                if state != "cancel":
                    ganhos_total += val
                if line_data["invoice_state"] == "posted":
                    faturado_total += val
                elif state not in ("cancel",):
                    nao_faturado_total += val

        for pd in pending_data:
            amt = pd["amount"] or 0.0
            ganhos_total += amt
            nao_faturado_total += amt

        ganhos_total_fmt = _brfmt(ganhos_total) if show_all else ""
        faturado_total_fmt = _brfmt(faturado_total) if show_all else ""
        nao_faturado_total_fmt = _brfmt(nao_faturado_total) if show_all else ""

        lost_data = []
        for opp in lost_opportunities:
            lost_data.append({
                "name": opp.name,
                "partner_name": opp.sudo().partner_id.name or "-",
                "date_str": opp.create_date.strftime("%d/%m/%Y")
                if opp.create_date
                else "-",
                "referred_names": ", ".join(
                    opp.sudo().referred_partner.mapped("name")
                )
                or "-",
                "lost_reason": opp.lost_reason_id.sudo().name or "-",
                "expected_revenue_fmt": _brfmt(opp.expected_revenue or 0.0) if show_all else "",
                "doctor_name": opp.sudo().doctor.name or "-",
                "origin": "indicado" if opp.doctor == partner else "indicou",
            })

        def _lost_table(rows, origin_key):
            if origin_key == "indicou":
                doctor_header = (
                    '<th title="Médico que recebeu a indicação">Médico que recebeu</th>'
                )
            else:
                doctor_header = (
                    '<th title="Médico que indicou o paciente">Médico que indicou</th>'
                )
            headers = (
                '<th title="Nome da oportunidade perdida">Oportunidade</th>'
                '<th title="Nome do paciente">Paciente</th>'
                '<th title="Data em que a oportunidade foi criada">Data da Indicação</th>'
                + doctor_header
            )
            if show_all:
                headers += '<th title="Receita esperada para esta oportunidade">Expectativa</th>'
            headers += '<th title="Motivo pelo qual a oportunidade foi perdida">Motivo</th>'
            body = ""
            for ld in rows:
                doctor_value = (
                    ld["doctor_name"] if origin_key == "indicou" else ld["referred_names"]
                )
                body += (
                    "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td>%s<td>%s</td></tr>"
                    % (
                        ld["name"],
                        ld["partner_name"],
                        ld["date_str"],
                        doctor_value,
                        "<td>R$ %s</td>" % ld["expected_revenue_fmt"] if show_all else "",
                        ld["lost_reason"],
                    )
                )
            return (
                '<table class="table table-striped">'
                "<thead><tr>%s</tr></thead><tbody>%s</tbody></table>"
                % (headers, body)
            )

        lost_html = ""
        for origin_title, origin_key in (
            ("O que o médico indicou", "indicou"),
            ("O que foi indicado", "indicado"),
        ):
            origin_rows = [ld for ld in lost_data if ld["origin"] == origin_key]
            if origin_rows:
                lost_html += (
                    '<h5 class="text-muted mt-3">%s</h5>%s'
                    % (origin_title, _lost_table(origin_rows, origin_key))
                )

        return request.render(
            "crm_commissions.portal_my_opportunities_list",
            {
                "open_opportunities": open_opportunities,
                "summary_cards_html": summary_cards_html,
                "total_card_html": total_card_html,
                "accordion_html": accordion_html,
                "settlements": settlement_data,
                "pending_data": pending_data,
                "pending_html": pending_html,
                "uninvoiced_orders_data": uninvoiced_orders_data,
                "ganhos_total_fmt": ganhos_total_fmt,
                "faturado_total_fmt": faturado_total_fmt,
                "nao_faturado_total_fmt": nao_faturado_total_fmt,
                "lost_data": lost_data,
                "lost_html": lost_html,
                "show_all_values": show_all,
                "date_from": date_from,
                "date_to": date_to,
                "indicacoes_page": True,
            },
        )

    @http.route(
        ["/my/repasse-rules"],
        type="http",
        auth="user",
        website=True,
    )
    def repasse_rules(self, **kw):
        groups = [
            {
                "name": "Consulta",
                "rows": [
                    {"tipo": "Honorário", "convenio": "Particular", "repasse": "60%", "base": "Receita Líquida", "equacao": "[preço consulta - impostos - taxa cartão] x 60%", "obs": "Taxa cartão varia conforme forma de pgto. Impostos: 16,33%"},
                    {"tipo": "Honorário", "convenio": "Convênios", "repasse": "60%", "base": "Receita Líquida", "equacao": "[preço consulta - impostos] x 60%", "obs": "Impostos: 16,33%"},
                    {"tipo": "Honorário", "convenio": "Unimed*", "repasse": "60%", "base": "Receita Líquida", "equacao": "[preço consulta - impostos - taxas] x 60%", "obs": "Impostos: 27,5% | Taxas: 2,50%"},
                    {"tipo": "Honorário", "convenio": "Humana", "repasse": "R$ 35,00", "base": "Valor Fixo", "equacao": "Não se aplica", "obs": "-"},
                ],
            },
            {
                "name": "Exames realizados por médico",
                "rows": [
                    {"tipo": "Honorário + Taxa", "convenio": "Particular", "repasse": "50%", "base": "Receita Líquida", "equacao": "[preço exame - impostos - taxa cartão] x 50%", "obs": "Taxa cartão varia. Impostos: 11,73%"},
                    {"tipo": "Honorário + Taxa", "convenio": "Convênios", "repasse": "50%", "base": "Receita Líquida", "equacao": "[preço exame - impostos] x 50%", "obs": "Impostos: 11,73%"},
                    {"tipo": "Honorário + Taxa", "convenio": "Unimed*", "repasse": "50%", "base": "Receita Líquida", "equacao": "[preço exame - impostos - taxas] x 50%", "obs": "Impostos: 27,5% | Taxas: 2,50%"},
                    {"tipo": "Honorário + Taxa", "convenio": "Humana", "repasse": "Tabela", "base": "Tabela Humana", "equacao": "Não se aplica", "obs": "Baseada no valor líquido que o médico recebe da Unimed."},
                ],
            },
            {
                "name": "Exames realizados por técnico",
                "rows": [
                    {"tipo": "Honorário + Taxa", "convenio": "Particular", "repasse": "25%", "base": "Receita Líquida", "equacao": "[preço exame - impostos - taxa cartão] x 25%", "obs": "Taxa cartão varia. Impostos: 11,73%"},
                    {"tipo": "Honorário + Taxa", "convenio": "Convênios", "repasse": "25%", "base": "Receita Líquida", "equacao": "[preço exame - impostos] x 25%", "obs": "Impostos: 11,73%"},
                    {"tipo": "Honorário + Taxa", "convenio": "Unimed*", "repasse": "25%", "base": "Receita Líquida", "equacao": "[preço exame - impostos - taxas] x 25%", "obs": "Impostos: 27,5% | Taxas: 2,50%"},
                    {"tipo": "Honorário + Taxa", "convenio": "Humana", "repasse": "-", "base": "N/A", "equacao": "Não se aplica", "obs": "Não gera repasse."},
                ],
            },
            {
                "name": "Lente de contato",
                "rows": [
                    {"tipo": "Rígidas e Gelatinosas", "convenio": "Particular", "repasse": "20%", "base": "Receita Bruta", "equacao": "preço de venda da lente x 20%", "obs": "-"},
                ],
            },
            {
                "name": "Cirurgia (honorário)",
                "rows": [
                    {"tipo": "Honorário", "convenio": "Particular", "repasse": "100%", "base": "Receita Líquida", "equacao": "[preço honorário - impostos - taxa cartão] x 100%", "obs": "Taxa cartão varia. Impostos: 11,73%"},
                    {"tipo": "Honorário", "convenio": "Convênios", "repasse": "100%", "base": "Receita Líquida", "equacao": "[preço honorário - impostos] x 100%", "obs": "Impostos: 11,73%"},
                    {"tipo": "Honorário", "convenio": "Unimed", "repasse": "-", "base": "Receita Líquida", "equacao": "[preço honorário - impostos - taxas] x % de repasse", "obs": "-"},
                    {"tipo": "Honorário", "convenio": "Humana", "repasse": "Tabela", "base": "Tabela Humana", "equacao": "Não se aplica", "obs": "Baseada no valor líquido que o médico recebe da Unimed."},
                ],
            },
            {
                "name": "LIO (Lente Intraocular)",
                "rows": [
                    {"tipo": "Trifocal Tórica", "convenio": "Particular", "repasse": "R$ 1.900,00", "base": "Valor Fixo", "equacao": "N/A", "obs": "Desconto comercial também aplicado ao repasse."},
                    {"tipo": "Trifocal", "convenio": "Particular", "repasse": "R$ 1.700,00", "base": "Valor Fixo", "equacao": "N/A", "obs": ""},
                    {"tipo": "Foco Estendido Tórica", "convenio": "Particular", "repasse": "R$ 1.900,00", "base": "Valor Fixo", "equacao": "N/A", "obs": ""},
                    {"tipo": "Foco Estendido", "convenio": "Particular", "repasse": "R$ 1.700,00", "base": "Valor Fixo", "equacao": "N/A", "obs": ""},
                    {"tipo": "Monofocal Plus Tórica", "convenio": "Particular", "repasse": "R$ 1.400,00", "base": "Valor Fixo", "equacao": "N/A", "obs": ""},
                    {"tipo": "Monofocal Plus", "convenio": "Particular", "repasse": "R$ 1.400,00", "base": "Valor Fixo", "equacao": "N/A", "obs": ""},
                    {"tipo": "Bifocal", "convenio": "Particular", "repasse": "R$ 1.400,00", "base": "Valor Fixo", "equacao": "N/A", "obs": ""},
                    {"tipo": "Tórica", "convenio": "Particular", "repasse": "R$ 1.400,00", "base": "Valor Fixo", "equacao": "N/A", "obs": ""},
                    {"tipo": "Asférica", "convenio": "Particular", "repasse": "R$ 1.100,00", "base": "Valor Fixo", "equacao": "N/A", "obs": ""},
                    {"tipo": "Esférica", "convenio": "Particular", "repasse": "R$ 645,00", "base": "Valor Fixo", "equacao": "N/A", "obs": ""},
                    {"tipo": "SA60AT", "convenio": "Particular", "repasse": "R$ 250,00", "base": "Valor Fixo", "equacao": "N/A", "obs": ""},
                    {"tipo": "Una MFA5", "convenio": "Particular", "repasse": "R$ 180,00", "base": "Valor Fixo", "equacao": "N/A", "obs": ""},
                ],
            },
            {
                "name": "Cola Orgânica",
                "rows": [
                    {"tipo": "Cola Orgânica", "convenio": "Particular", "repasse": "R$ 200,00", "base": "Valor Fixo", "equacao": "N/A", "obs": ""},
                ],
            },
        ]

        return request.render(
            "crm_commissions.portal_repasse_rules",
            {"groups": groups},
        )

    @http.route(
        ["/my/repasse-rules/download"],
        type="http",
        auth="user",
        website=True,
    )
    def repasse_rules_download(self, **kw):
        partner = request.env.user.partner_id
        if partner.type_partner not in ("doctorint", "doctorext"):
            return request.redirect("/my")
        xlsx_path = os.path.join(
            os.path.dirname(os.path.realpath(__file__)),
            "..",
            "Regras de Repasse dos Médico(a)s Sócios.xlsx",
        )
        if os.path.isfile(xlsx_path):
            with open(xlsx_path, "rb") as f:
                content = f.read()
            headers = [
                ("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                ("Content-Disposition", "attachment; filename=Regras de Repasse dos Médico(a)s Sócios.xlsx"),
                ("Content-Length", str(len(content))),
            ]
            return request.make_response(content, headers=headers)
        return request.redirect("/my/repasse-rules")
