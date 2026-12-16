# Copyright 2026 IOMR - Rodrigo
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.osv import expression
from odoo.tools import float_round

_logger = logging.getLogger(__name__)


class Commission(models.Model):
    _inherit = "commission"

    commission_type = fields.Selection(
        selection_add=[
            ("progressive", "Progressive by performance"),
            ("coordinator", "Coordinator (via policy)"),
        ],
        ondelete={
            "progressive": "set default",
            "coordinator": "set default",
        },
    )
    amount_base_type = fields.Selection(
        selection_add=[("net_amount_deduction", "Net (Gross - Taxes - Card Fee)")],
        ondelete={"net_amount_deduction": "set default"},
    )
    tax_deduction_pct = fields.Float(
        string="Tax Deduction (%)",
        default=0.0,
        help=(
            "Fixed percentage of taxes to deduct from the commission base "
            "before applying the commission rate (used with "
            "'Net (Gross - Taxes - Card Fee)' base type). Only used when "
            "'Deduct Line Taxes' is off, for products that carry no taxes."
        ),
    )
    deduct_taxes = fields.Boolean(
        string="Deduct Line Taxes",
        default=False,
        help=(
            "Deduct from the commission base the taxes actually charged on "
            "the line (price_total - price_subtotal), taken from the "
            "product's own tax configuration. This follows the repasse rule "
            "'[preço - impostos - taxa cartão]' and replaces the fixed "
            "'Tax Deduction (%)'."
        ),
    )
    deduct_card_fee = fields.Boolean(
        default=False,
        help=(
            "Deduct the credit card fee (sale_credit_card_fee) "
            "from the commission base before applying the commission rate."
        ),
    )
    deduct_proportional_discount = fields.Boolean(
        string="Desconto Proporcional",
        default=False,
        help=(
            "If enabled, when a sale order line has a discount, the same discount "
            "percentage will be applied to reduce the commission amount. "
            "This follows the rule: commission = base * rate * (1 - discount/100)."
        ),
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
    progressive_line_ids = fields.One2many(
        string="Progressive rates",
        comodel_name="commission.progressive.line",
        inverse_name="commission_id",
    )
    is_crm_bonus = fields.Float(
        string="IS-CRM bonus (%)",
        default=0.25,
        help="Additional percentage when IS-CRM >= 95%",
    )
    is_crm_penalty = fields.Float(
        string="IS-CRM penalty (%)",
        default=0.25,
        help="Penalty percentage when IS-CRM < 95%",
    )
    min_margin = fields.Float(
        string="Minimum margin (%)",
        default=35.0,
        help="Minimum profit margin for full commission validation",
    )
    max_discount = fields.Float(
        string="Max discount (%)",
        default=5.0,
        help="Maximum discount allowed without management approval",
    )
    invoice_state = fields.Selection(
        selection=[
            ("open", "Invoice Based"),
            ("paid", "Payment Based"),
        ],
        string="Invoice Status",
        default="paid",
        help="Invoice commissions are closed only after the invoice is "
        "paid, using the payment date as the settlement date.",
    )
    categ_ids = fields.Many2many(
        "product.category",
        string="Product Categories",
        help=(
            "Only apply this commission to products in these categories. "
            "Leave empty to apply to all."
        ),
    )
    agent_rule_ids = fields.One2many(
        "commission.agent.rule",
        "commission_id",
        string="Agent Rules",
        help="Specific rules linking agents and categories to this commission.",
    )

    def _get_progressive_rate(self, performance_pct):
        self.ensure_one()
        lines = self.progressive_line_ids.sorted(key=lambda rec: rec.sequence)
        for line in lines:
            if line.percent_from <= performance_pct <= line.percent_to:
                return line
        last_line = lines[-1] if lines else False
        if last_line and performance_pct > last_line.percent_to:
            return last_line
        if lines:
            return lines[0]
        return False

    def compute_progressive_commission(self, base_amount, performance_pct, is_crm_ok):
        self.ensure_one()
        rate = self._get_progressive_rate(performance_pct)
        if not rate:
            return 0.0
        commission_amount = base_amount * (rate.commission_percent / 100.0)
        if is_crm_ok:
            commission_amount += base_amount * (self.is_crm_bonus / 100.0)
        else:
            commission_amount -= base_amount * (self.is_crm_penalty / 100.0)
        return max(commission_amount, 0.0)


class CommissionProgressiveLine(models.Model):
    _name = "commission.progressive.line"
    _description = "Commission progressive rate line"
    _order = "sequence, id"

    commission_id = fields.Many2one(
        "commission",
        string="Commission",
        required=True,
        ondelete="cascade",
    )
    sequence = fields.Integer(default=10)
    percent_from = fields.Float(string="Performance from (%)", required=True)
    percent_to = fields.Float(string="Performance to (%)", required=True)
    commission_percent = fields.Float(
        string="Commission rate (%)",
        required=True,
        help="Base commission percentage for this range",
    )

    @api.constrains("percent_from", "percent_to")
    def _check_percent_ranges(self):
        for line in self:
            if line.percent_to < line.percent_from:
                raise ValidationError(
                    _("Upper limit cannot be lower than lower limit.")
                )
            if line.percent_from < 0 or line.percent_to < 0:
                raise ValidationError(_("Percentages must be non-negative."))


class CommissionTarget(models.Model):
    _name = "crm.commission.target"
    _description = "Commission monthly/quarterly target"
    _order = "target_date desc"

    _sql_constraints = [
        (
            "unique_agent_target_month",
            "UNIQUE (agent_id, target_date)",
            "Já existe uma meta mensal para esta vendedora neste mês.",
        ),
    ]

    name = fields.Char(compute="_compute_name", store=True)
    target_scope = fields.Selection(
        selection=[
            ("salesperson", "Vendedor(a)"),
            ("team", "Equipe de Vendas"),
        ],
        string="Aplicar meta a",
        default="salesperson",
        required=True,
        help="Individual: meta para um/a vendedor(a) específico/a. "
        "Equipe de Vendas: a meta é aplicada a todos os membros da equipe "
        "selecionada ao clicar em 'Aplicar à Equipe'.",
    )
    team_id = fields.Many2one(
        "crm.team",
        string="Equipe de Vendas",
        help="Equipe cujos membros receberão esta meta. São considerados os "
        "membros da equipe no CRM, os Membros de Comissão com esta equipe e "
        "os contatos com 'Equipe de Vendas' preenchida.",
    )
    agent_id = fields.Many2one(
        "res.partner",
        string="Salesperson",
        domain=[("type_partner", "in", ["orientadora", "sdr"])],
    )
    target_date = fields.Date(string="Target month", required=True)
    target_amount = fields.Monetary(
        string="Monthly target",
        currency_field="currency_id",
        required=True,
        help="Valor individual da meta. No modo 'Equipe de Vendas' com "
        "'Dividir meta para equipe' marcado, este valor é o total da equipe "
        "e é dividido igualmente entre os membros.",
    )
    split_team_target = fields.Boolean(
        string="Dividir meta para equipe",
        default=False,
        help="Divide igualmente o valor da meta entre os membros da equipe "
        "ao clicar em 'Aplicar à Equipe'. Sem esta opção, cada membro recebe "
        "o valor integral digitado.",
    )
    quarterly_target_amount = fields.Monetary(
        string="Quarterly target",
        currency_field="currency_id",
        compute="_compute_quarterly_target",
        store=True,
    )
    achieved_amount = fields.Monetary(
        string="Achieved",
        currency_field="currency_id",
        compute="_compute_achieved",
        store=True,
    )
    performance_pct = fields.Float(
        string="Performance (%)",
        compute="_compute_performance",
        store=True,
    )
    is_crm_score = fields.Float(
        string="IS-CRM score (%)",
        default=100.0,
        help="CRM Health Index score for this period",
    )
    is_crm_ok = fields.Boolean(
        string="IS-CRM OK",
        compute="_compute_is_crm_ok",
        store=True,
    )
    commission_id = fields.Many2one(
        "commission",
        string="Commission rule",
        related="agent_id.commission_id",
        readonly=True,
    )
    currency_id = fields.Many2one(
        "res.currency",
        default=lambda self: self.env.company.currency_id,
        required=True,
    )
    company_id = fields.Many2one(
        "res.company",
        default=lambda self: self.env.company,
        required=True,
    )
    invoice_date = fields.Date(
        string="Settlement date",
        related="target_date",
        readonly=True,
    )
    state = fields.Selection(
        selection=[
            ("draft", "Draft"),
            ("in_progress", "In progress"),
            ("achieved", "Achieved"),
            ("lost", "Lost"),
        ],
        compute="_compute_state",
        store=True,
        readonly=True,
        default="draft",
    )
    quarter = fields.Char(
        compute="_compute_quarter",
        store=True,
    )

    @api.model
    def _normalize_target_month(self, value):
        """Keep one canonical target date per month (always day 1)."""
        if not value:
            return value
        return fields.Date.to_date(value).replace(day=1)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("target_date"):
                vals["target_date"] = self._normalize_target_month(vals["target_date"])
        targets = super().create(vals_list)
        if not self.env.context.get("crm_commissions_skip_legacy_target_sync"):
            self.env["commission.target"].sudo()._sync_from_crm_targets(targets)
        keys = targets._get_quarterly_bonus_keys()
        if keys:
            targets._invalidate_quarterly_target_values(keys)
            self.env["crm.commission.quarterly.bonus"].sudo()._sync_for_keys(keys)
        return targets

    def write(self, vals):
        if vals.get("target_date"):
            vals["target_date"] = self._normalize_target_month(vals["target_date"])
        quarterly_sync_fields = {
            "target_scope",
            "agent_id",
            "target_date",
            "target_amount",
            "team_id",
            "currency_id",
        }
        legacy_sync_fields = (quarterly_sync_fields - {"team_id"}) | {
            "state",
            "achieved_amount",
            "performance_pct",
        }
        should_sync_quarterly = bool(quarterly_sync_fields.intersection(vals))
        should_sync_legacy = bool(legacy_sync_fields.intersection(vals))
        old_keys = self._get_quarterly_bonus_keys() if should_sync_quarterly else set()
        result = super().write(vals)
        if should_sync_legacy and not self.env.context.get(
            "crm_commissions_skip_legacy_target_sync"
        ):
            self.env["commission.target"].sudo()._sync_from_crm_targets(self)
        if should_sync_quarterly:
            keys = old_keys | self._get_quarterly_bonus_keys()
            if keys:
                self._invalidate_quarterly_target_values(keys)
                self.env["crm.commission.quarterly.bonus"].sudo()._sync_for_keys(keys)
        return result

    def unlink(self):
        keys = self._get_quarterly_bonus_keys()
        if not self.env.context.get("crm_commissions_skip_legacy_target_sync"):
            linked_targets = (
                self.env["commission.target"]
                .sudo()
                .search(
                    [
                        ("crm_target_id", "in", self.ids),
                    ]
                )
            )
            for linked_target in linked_targets:
                if linked_target.origin_type != "manual":
                    linked_target.unlink()
                else:
                    linked_target.write({"crm_target_id": False})
        result = super().unlink()
        if keys:
            self._invalidate_quarterly_target_values(keys)
            self.env["crm.commission.quarterly.bonus"].sudo()._sync_for_keys(keys)
        return result

    def _get_quarter_bounds(self):
        self.ensure_one()
        if not self.target_date:
            return False, False
        quarter_start_month = ((self.target_date.month - 1) // 3) * 3 + 1
        date_from = self.target_date.replace(month=quarter_start_month, day=1)
        date_to = date_from + relativedelta(months=3, days=-1)
        return date_from, date_to

    def _get_quarterly_bonus_keys(self):
        keys = set()
        for target in self:
            if target.target_scope != "salesperson" or not target.agent_id:
                continue
            quarter = f"Q{(target.target_date.month - 1) // 3 + 1}"
            keys.add((target.agent_id.id, target.target_date.year, quarter))
        return keys

    def _invalidate_quarterly_target_values(self, keys, refresh_achieved=False):
        """Invalidate stored aggregates whenever a monthly target changes."""
        if not keys:
            return
        target_model = self.sudo().with_context(active_test=False)
        key_domains = []
        for agent_id, year, quarter in sorted(keys):
            if not quarter or quarter not in {"Q1", "Q2", "Q3", "Q4"}:
                continue
            first_month = (int(quarter[1:]) - 1) * 3 + 1
            date_from = fields.Date.from_string(f"{year}-{first_month:02d}-01")
            date_to = date_from + relativedelta(months=3, days=-1)
            key_domains.append(
                [
                    ("agent_id", "=", agent_id),
                    ("target_date", ">=", date_from),
                    ("target_date", "<=", date_to),
                ]
            )
        if not key_domains:
            return
        domain = [("target_scope", "=", "salesperson")] + expression.OR(key_domains)
        targets = target_model.search(domain)
        if refresh_achieved:
            targets.invalidate_recordset(["achieved_amount"])
        targets.modified(["target_date", "agent_id"])

    def _refresh_from_sale_changes(self):
        """Refresh monthly achievements and already finalized bonus totals."""
        keys = self._get_quarterly_bonus_keys()
        if not keys:
            return
        self._invalidate_quarterly_target_values(keys, refresh_achieved=True)
        self.env["commission.target"].sudo()._sync_from_crm_targets(self)
        bonuses = (
            self.env["crm.commission.quarterly.bonus"]
            .sudo()
            .search(
                [
                    ("agent_id", "in", self.agent_id.ids),
                    ("is_finalized", "=", True),
                ]
            )
        )
        bonuses.modified(["monthly_targets"])
        bonuses._finalize_if_closed()

    @api.model
    def _sync_all_legacy_targets(self):
        """Backfill/refresh the targets consumed by commission calculations."""
        targets = self.sudo().search([("target_scope", "=", "salesperson")])
        targets_without_company = targets.filtered(lambda target: not target.company_id)
        if targets_without_company:
            targets_without_company.write({"company_id": self.env.company.id})
        legacy_targets = (
            self.env["commission.target"].sudo()._sync_from_crm_targets(targets)
        )
        self._sync_settlement_line_targets()
        return legacy_targets

    def _sync_settlement_line_targets(self):
        """Link existing CRM performance settlement lines to their source target."""
        lines = (
            self.env["commission.settlement.line"]
            .sudo()
            .search(
                [
                    ("target_id", "=", False),
                    ("settlement_id.settlement_type", "=", "crm_performance"),
                ]
            )
        )
        if not lines:
            return
        targets = self.sudo().search(
            [
                ("target_scope", "=", "salesperson"),
                ("agent_id", "in", lines.mapped("settlement_id.agent_id").ids),
            ]
        )
        targets_by_key = {
            (target.agent_id.id, target.target_date): target for target in targets
        }
        for line in lines:
            key = (line.settlement_id.agent_id.id, line.date)
            target = targets_by_key.get(key)
            if target:
                line.target_id = target.id

    @api.model
    def _sync_settlement_line_quarterly_bonuses(self):
        """Link existing CRM recovery settlement lines to their source bonus.

        O espelho de ``_sync_settlement_line_targets`` para as linhas de
        recuperação: ``_prepare_settlement_line_vals`` grava o bônus na
        criação, mas as linhas lançadas antes disso ficavam sem a origem e
        a coluna "Related quarterly bonus" aparecia vazia. A chave é o
        agente + a data da linha, que nas recuperações é sempre o
        ``date_to`` do bônus (um bônus por agente e por trimestre).
        """
        lines = (
            self.env["commission.settlement.line"]
            .sudo()
            .search(
                [
                    ("quarterly_bonus_id", "=", False),
                    ("settlement_id.settlement_type", "=", "crm_quarterly_recovery"),
                ]
            )
        )
        if not lines:
            return
        bonuses = (
            self.env["crm.commission.quarterly.bonus"]
            .sudo()
            .search(
                [
                    ("agent_id", "in", lines.mapped("settlement_id.agent_id").ids),
                    ("state", "=", "recovered"),
                    ("lost_commission_recovered", ">", 0),
                ]
            )
        )
        bonuses_by_key = {
            (bonus.agent_id.id, bonus.date_to): bonus for bonus in bonuses
        }
        for line in lines:
            key = (line.settlement_id.agent_id.id, line.date)
            bonus = bonuses_by_key.get(key)
            if bonus:
                line.quarterly_bonus_id = bonus.id

    @api.model
    def _sync_all_quarterly_bonuses(self):
        """Backfill/refresh every automatically managed quarterly record."""
        targets = self.sudo().search([("target_scope", "=", "salesperson")])
        targets.invalidate_recordset(["achieved_amount"])
        targets.modified(["target_date", "agent_id"])
        keys = targets._get_quarterly_bonus_keys()
        manual_keys = (
            self.env["crm.commission.quarterly.bonus"]
            .sudo()
            .search([("monthly_targets", "=", False)])
            ._get_quarterly_bonus_keys()
        )
        return (
            self.env["crm.commission.quarterly.bonus"]
            .sudo()
            ._sync_for_keys(keys | manual_keys)
        )

    @api.depends("target_date")
    def _compute_quarter(self):
        for rec in self:
            if rec.target_date:
                month = rec.target_date.month
                q = (month - 1) // 3 + 1
                rec.quarter = f"Q{q}/{rec.target_date.year}"

    @api.depends("agent_id", "target_date")
    def _compute_name(self):
        for rec in self:
            if rec.agent_id and rec.target_date:
                rec.name = f"{rec.agent_id.name} - {rec.target_date.strftime('%m/%Y')}"

    @api.depends("target_date")
    def _compute_quarterly_target(self):
        for rec in self:
            if rec.target_date:
                month = rec.target_date.month
                q_start = ((month - 1) // 3) * 3 + 1
                date_from = rec.target_date.replace(month=q_start, day=1)
                date_to = date_from + relativedelta(months=3, days=-1)
                targets = self.search(
                    [
                        ("agent_id", "=", rec.agent_id.id),
                        ("target_date", ">=", date_from),
                        ("target_date", "<=", date_to),
                    ]
                )
                rec.quarterly_target_amount = sum(targets.mapped("target_amount"))

    @api.depends("agent_id", "target_date")
    def _compute_achieved(self):
        for rec in self:
            if not rec.agent_id or not rec.target_date:
                continue
            period_code = rec.target_date.strftime("%Y-%m")
            members = (
                self.env["commission.member"]
                .sudo()
                .search(
                    [
                        ("partner_id", "=", rec.agent_id.id),
                        ("member_type", "=", "orientadora"),
                    ]
                )
            )
            sales = (
                self.env["commission.sale"]
                .sudo()
                .search(
                    [
                        ("owner_member_id", "in", members.ids),
                        ("period_code", "=", period_code),
                        ("status", "in", ("confirmed", "invoiced")),
                    ]
                )
            )
            if sales:
                rec.achieved_amount = sum(sales.mapped("hospital_gross_amount"))
                continue
            month_start = rec.target_date.replace(day=1)
            next_month = month_start + relativedelta(months=1)
            agent_domain = expression.OR(
                [
                    [("partner_id.agent_ids", "=", rec.agent_id.id)],
                    [("order_line.agent_ids.agent_id", "=", rec.agent_id.id)],
                ]
            )
            orders = self.env["sale.order"].search(
                agent_domain
                + [
                    ("date_order", ">=", month_start),
                    ("date_order", "<", next_month),
                    ("state", "in", ["sale", "done"]),
                ]
            )
            rec.achieved_amount = sum(orders.mapped("amount_total"))

    @api.depends("achieved_amount", "target_amount")
    def _compute_performance(self):
        for rec in self:
            if rec.target_amount:
                rec.performance_pct = (rec.achieved_amount / rec.target_amount) * 100.0
            else:
                rec.performance_pct = 0.0

    @api.depends("is_crm_score")
    def _compute_is_crm_ok(self):
        for rec in self:
            rec.is_crm_ok = rec.is_crm_score >= 95.0

    @api.depends("performance_pct", "target_date")
    def _compute_state(self):
        current_month = fields.Date.context_today(self).replace(day=1)
        for rec in self:
            if rec.performance_pct >= 100:
                rec.state = "achieved"
            elif rec.target_date and rec.target_date < current_month:
                rec.state = "lost"
            elif rec.performance_pct > 0:
                rec.state = "in_progress"
            else:
                rec.state = "draft"

    def _skip_settlement(self):
        """Return whether this target already has an active settlement line.

        Também pula metas cujo agente não tem regra de comissão, porque
        ``commission.settlement.line.commission_id`` é obrigatório e a
        criação da linha falharia no meio do fechamento.

        Linhas de valor zero não contam como fechamento: elas ficam ocultas
        na tela e, se a base da comissão aparecer depois, precisam permitir um
        novo fechamento (o fechamento em si ignora metas de valor zero, então
        não há risco de acumular linhas zeradas).
        """
        self.ensure_one()
        if not self.commission_id:
            return True
        return bool(
            self.env["commission.settlement.line"].search_count(
                [
                    ("settlement_id.settlement_type", "=", "crm_performance"),
                    ("settlement_id.state", "!=", "cancel"),
                    ("settled_amount", "!=", 0.0),
                    "|",
                    ("target_id", "=", self.id),
                    "&",
                    ("target_id", "=", False),
                    ("settlement_id.agent_id", "=", self.agent_id.id),
                    ("date", "=", self.target_date),
                ]
            )
        )

    @api.model
    def _select_rate_line(self, lines, performance_pct, from_field, to_field):
        """Faixa correspondente à performance.

        Quando o valor cai numa lacuna entre faixas (50→51, 80→81, ...),
        devolve a faixa imediatamente acima; só usa a última quando a
        performance passa de todos os limites.
        """
        for line in lines:
            if line[from_field] <= performance_pct <= line[to_field]:
                return line
        for line in lines:
            if performance_pct < line[from_field]:
                return line
        return lines[-1] if lines else False

    @api.model
    def _rate_for_period(self, performance_pct, date_from, date_to, commission):
        """Taxa base da Política de Comissionamento vigente no período.

        Se não houver política para o período, cai nas faixas progressivas
        da regra de comissão do agente. É o mesmo cálculo usado pelo
        fechamento do bônus trimestral, para os dois tipos de settlement
        falarem a mesma moeda.
        """
        policy = (
            self.env["commission.policy"]
            .sudo()
            .search(
                [
                    ("active", "=", True),
                    ("date_start", "<=", date_to),
                ]
                + expression.OR(
                    [
                        [("date_end", "=", False)],
                        [("date_end", ">=", date_from)],
                    ]
                ),
                order="date_start desc",
                limit=1,
            )
        )
        if policy:
            line = self._select_rate_line(
                policy.line_ids.sorted(key=lambda item: item.sequence),
                performance_pct,
                "delivery_pct_from",
                "delivery_pct_to",
            )
            return line.base_rate if line else 0.0
        if commission:
            line = self._select_rate_line(
                commission.progressive_line_ids.sorted(key=lambda item: item.sequence),
                performance_pct,
                "percent_from",
                "percent_to",
            )
            return line.commission_percent if line else 0.0
        return 0.0

    def _get_rate_for_performance(self, performance_pct):
        """Taxa base aplicável à meta, considerando o mês de referência."""
        self.ensure_one()
        reference = self.target_date or fields.Date.context_today(self)
        date_from = reference.replace(day=1)
        date_to = date_from + relativedelta(months=1, days=-1)
        return self._rate_for_period(
            performance_pct, date_from, date_to, self.commission_id
        )

    def _get_commission_base(self):
        """Base elegível do período da meta: vendas − impostos − taxa cartão.

        Usa as vendas de comissão já sincronizadas do mês, com a mesma
        regra do bônus trimestral e do relatório de resultado.
        """
        self.ensure_one()
        members = (
            self.env["commission.member"]
            .sudo()
            .search(
                [
                    ("partner_id", "=", self.agent_id.id),
                    ("member_type", "=", "orientadora"),
                ]
            )
        )
        sales = (
            self.env["commission.sale"]
            .sudo()
            .search(
                [
                    ("owner_member_id", "in", members.ids),
                    ("period_code", "=", self.target_date.strftime("%Y-%m")),
                    ("status", "in", ("confirmed", "invoiced")),
                ]
            )
        )
        total = 0.0
        for sale in sales:
            if sale.is_lens_sale:
                lens_rate = sale._get_lens_rate()
                if lens_rate:
                    total += sale._get_commissionable_amount() * lens_rate / 100.0
            else:
                total += sale._get_commissionable_amount()
        return total

    def _get_period_sales(self):
        """Vendas de comissão do mês da meta, usadas no fechamento."""
        self.ensure_one()
        period_code = self.target_date.strftime("%Y-%m") if self.target_date else False
        members = (
            self.env["commission.member"]
            .sudo()
            .search(
                [
                    ("partner_id", "=", self.agent_id.id),
                    ("member_type", "=", "orientadora"),
                ]
            )
        )
        return self.env["commission.sale"].sudo().search(
            [
                ("owner_member_id", "in", members.ids),
                ("period_code", "=", period_code),
                ("status", "in", ("confirmed", "invoiced")),
            ]
        )

    def _refresh_closing_indicators(self):
        """Recalcula os indicadores do mês para o fechamento da comissão.

        No fechamento a comissão passa a considerar o último IS-CRM registrado
        dentro do mês de fechamento (``crm_pct`` da última venda do mês) e a
        performance (%) mais recente da meta do mês correspondente, em vez de
        valores em cache ou de médias sobre as vendas do período.
        """
        self.ensure_one()
        if not self.agent_id or not self.target_date:
            return
        sales = self._get_period_sales()
        achieved_amount = sum(sales.mapped("hospital_gross_amount"))
        self.achieved_amount = achieved_amount
        self.performance_pct = (
            (achieved_amount / self.target_amount * 100.0) if self.target_amount else 0.0
        )
        self.is_crm_score = sales._get_last_crm_pct() if sales else 100.0
        policy = (
            self.env["commission.policy"]
            .sudo()
            .search(
                [
                    ("active", "=", True),
                    ("date_start", "<=", self.target_date),
                ]
                + expression.OR(
                    [
                        [("date_end", "=", False)],
                        [("date_end", ">=", self.target_date)],
                    ]
                ),
                order="date_start desc",
                limit=1,
            )
        )
        crm_min_pct = policy.crm_min_pct if policy else 95.0
        self.is_crm_ok = self.is_crm_score >= crm_min_pct

    def _calculate_crm_performance_commission(self):
        """Valor da comissão CRM Performance da meta (Política 2026).

        Valor = base_elegível × taxa_final / 100
        taxa_final = taxa_base + bônus_IS_CRM (ou - penalidade_IS_CRM)

        No fechamento a comissão é recalculada com o último IS-CRM registrado
        dentro do mês de fechamento e a performance (%) mais recente da meta do
        mês correspondente.
        """
        if not self.agent_id:
            return 0.0
        base = self._get_commission_base()
        if not base:
            return 0.0
        self._refresh_closing_indicators()
        rate = self._get_rate_for_performance(self.performance_pct)
        commission = self.commission_id
        if commission:
            if self.is_crm_ok:
                rate += commission.is_crm_bonus
            else:
                rate -= commission.is_crm_penalty
        return max(base * rate / 100.0, 0.0)

    @api.constrains("target_scope", "agent_id", "team_id")
    def _check_target_scope(self):
        for rec in self:
            if rec.target_scope == "salesperson" and not rec.agent_id:
                raise ValidationError(
                    _("Selecione o/a vendedor(a) para a meta individual.")
                )
            if rec.target_scope == "team" and not rec.team_id:
                raise ValidationError(
                    _("Selecione a equipe de vendas para aplicar a meta coletiva.")
                )

    @api.model
    def _get_team_member_partners(self, team):
        """Contatos que pertencem à equipe de vendas informada.

        A equipe pode estar cadastrada em três lugares e todos são usados no
        dia a dia:

        * ``crm.team.member`` -- membros da equipe nativa do CRM;
        * ``commission.member.team_id`` -- membros do módulo de comissões;
        * ``res.partner.crm_team_id`` -- equipe mantida no próprio contato.

        Nenhuma das fontes é confiável sozinha: quem cadastrou a equipe em um
        lugar não aparece nos outros. Por isso as três são unidas, sem filtro
        de perfil, e o contato repetido é contado uma única vez.
        """
        if not team:
            return self.env["res.partner"]
        partners = team.crm_team_member_ids.user_id.partner_id
        partners |= (
            self.env["commission.member"]
            .sudo()
            .search([("team_id", "=", team.id), ("active", "=", True)])
            .mapped("partner_id")
        )
        partners |= (
            self.env["res.partner"]
            .sudo()
            .search([("crm_team_id", "=", team.id), ("active", "=", True)])
        )
        return partners

    @api.model
    def _get_team_of_partner(self, partner):
        """Equipe de vendas do contato, procurando nas três fontes de cadastro.

        Mesma ordem de precedência de ``_get_team_member_partners``: o contato,
        o membro de comissão e por fim a equipe nativa do CRM.
        """
        if not partner:
            return self.env["crm.team"]
        if partner.crm_team_id:
            return partner.crm_team_id
        team = (
            self.env["commission.member"]
            .sudo()
            .search([("partner_id", "=", partner.id)], limit=1)
            .team_id
        )
        if team:
            return team
        return (
            self.env["crm.team"]
            .sudo()
            .search(
                [("crm_team_member_ids.user_id.partner_id", "=", partner.id)],
                limit=1,
            )
        )

    def _split_team_target_amount(self, partners):
        """Reparte igualmente o valor da equipe entre as pessoas informadas.

        Quando o valor não fecha exatamente (1000 por 3, por exemplo), a sobra
        de centavos é distribuída uma unidade por vez entre as primeiras
        pessoas, para que a soma das metas individuais seja exatamente igual ao
        valor digitado -- sem sobra e sem buraco na conciliação do trimestre.
        """
        self.ensure_one()
        if not partners:
            return {}
        digits = self.currency_id.decimal_places
        unit = 10**-digits
        total = float_round(self.target_amount, precision_digits=digits)
        share = float_round(total / len(partners), precision_digits=digits)
        amounts = dict.fromkeys(partners.ids, share)
        remainder = int(round((total - share * len(partners)) / unit))
        if remainder:
            step = unit if remainder > 0 else -unit
            for partner in partners.sorted("id")[: abs(remainder)]:
                amounts[partner.id] = float_round(
                    amounts[partner.id] + step, precision_digits=digits
                )
        return amounts

    def action_apply_team(self):
        """Aplica a meta da equipe a todos os seus membros.

        Quando alguém já possui meta no mês, a confirmação é pedida antes para
        decidir entre substituir ou manter as metas existentes.
        """
        self.ensure_one()
        if self.target_scope != "team":
            raise UserError(
                _("Esta ação só se aplica a metas no modo 'Equipe de Vendas'.")
            )
        partners = self._get_team_member_partners(self.team_id)
        if not partners:
            raise UserError(
                _(
                    "Nenhum membro encontrado na equipe selecionada. Verifique "
                    "os membros em Vendas › Equipes e em Comissões › Membros."
                )
            )
        existing = self.env["crm.commission.target"].search(
            [
                ("target_date", "=", self.target_date),
                ("agent_id", "in", partners.ids),
            ]
        )
        if existing and not self.env.context.get(
            "crm_commissions_team_apply_confirmed"
        ):
            return self._action_confirm_team_apply(existing)
        return self._apply_team_targets(partners, existing)

    def _action_confirm_team_apply(self, existing):
        """Abre a confirmação para decidir o que fazer com as metas existentes."""
        self.ensure_one()
        wizard = self.env["crm.commission.target.team.apply"].create(
            {"target_id": self.id}
        )
        wizard.conflict_ids = existing.agent_id
        return wizard.action_open_wizard()

    def _apply_team_targets(self, partners, existing):
        """Cria (ou sobrescreve) as metas individuais da equipe.

        Com 'Dividir meta para equipe' o valor digitado é o total da equipe e
        é repartido entre quem recebe a meta agora; sem ele, cada pessoa recebe
        o valor integral. Quem já tinha meta no mês só é substituído quando o
        usuário confirmar na tela de confirmação.
        """
        self.ensure_one()
        replace_existing = (
            self.env.context.get("crm_commissions_team_apply_confirmed") == "replace"
        )
        # Quem já tem meta individual no mês é quem o usuário pode querer
        # manter ou substituir; o registro temporário da equipe não conta.
        kept = existing.filtered(
            lambda t: t.target_scope == "salesperson" and not replace_existing
        )
        # Quem recebe a meta agora: todos da equipe, menos quem teve a meta
        # mantida. 'receiving' é quem ainda não tem registro no mês e por isso
        # precisa de create -- os demais são re gravados, já que a constraint
        # UNIQUE(agent_id, target_date) proíbe criar um segundo registro.
        recipients = partners - kept.agent_id
        receiving = recipients - existing.agent_id
        overwritten = existing.filtered(lambda t: t.agent_id in recipients)

        amounts = {}
        if self.split_team_target:
            amounts = self._split_team_target_amount(recipients)

        overwritten.write(
            {
                "target_scope": "salesperson",
                "team_id": self.team_id.id,
                "target_date": self.target_date,
                "is_crm_score": self.is_crm_score,
                "currency_id": self.currency_id.id,
            }
        )
        # a meta individual difere por pessoa, então vai uma a uma
        for target in overwritten:
            target.target_amount = amounts.get(target.agent_id.id, self.target_amount)

        created = self.env["crm.commission.target"]
        for partner in receiving:
            created |= self.env["crm.commission.target"].create(
                {
                    "target_scope": "salesperson",
                    "agent_id": partner.id,
                    "team_id": self.team_id.id,
                    "target_date": self.target_date,
                    "target_amount": amounts.get(partner.id, self.target_amount),
                    "is_crm_score": self.is_crm_score,
                    "currency_id": self.currency_id.id,
                }
            )

        kept_partners = kept.agent_id
        target_date = self.target_date
        partner_ids = partners.ids
        self.unlink()

        if kept_partners:
            self._notify_kept(
                kept_partners, len(created) + len(overwritten), target_date
            )

        action = self.env["ir.actions.act_window"]._for_xml_id(
            "crm_commissions.action_crm_commission_target"
        )
        action["domain"] = [
            ("agent_id", "in", partner_ids),
            ("target_date", "=", target_date),
        ]
        return action

    def _notify_kept(self, kept, created_count, target_date):
        """Avisa quem ficou com a meta original e por quê.

        Sem isso o usuário não tem como perceber que a meta não alcançou todo
        mundo: o registro de equipe é removido e nada mais explica o silêncio.
        """
        self.ensure_one()
        month = fields.Date.to_string(target_date)
        names = ", ".join(kept.sorted(lambda p: p.display_name).mapped("name"))
        self.env.user._bus_send(
            "simple_notification",
            {
                "title": _("Meta aplicada à equipe"),
                "message": _(
                    "Meta de %(month)s criada para %(created)d pessoa(s) da "
                    "equipe. Estas já possuiam meta em %(month)s e foram "
                    "mantidas: %(names)s.",
                    month=month,
                    created=created_count,
                    names=names,
                ),
                "type": "warning",
                "sticky": True,
            },
        )


class CommissionQuarterlyBonus(models.Model):
    _name = "crm.commission.quarterly.bonus"
    _description = "Quarterly commission bonus/recovery"
    _order = "year desc, quarter desc, agent_id"

    _sql_constraints = [
        (
            "unique_agent_quarter",
            "UNIQUE (agent_id, year, quarter)",
            "Já existe um bônus trimestral para esta vendedora neste trimestre.",
        ),
    ]

    name = fields.Char(compute="_compute_name", store=True)
    agent_id = fields.Many2one(
        "res.partner",
        string="Agent",
        required=True,
    )
    team_id = fields.Many2one(
        "crm.team",
        string="Sales team",
    )
    quarter = fields.Char(required=True)
    year = fields.Integer(required=True)
    date_from = fields.Date(
        string="Quarter start",
        compute="_compute_quarter_dates",
        store=True,
    )
    date_to = fields.Date(
        string="Quarter end",
        compute="_compute_quarter_dates",
        store=True,
    )
    monthly_targets = fields.Many2many(
        "crm.commission.target",
        string="Monthly targets",
        readonly=True,
    )
    auto_generated = fields.Boolean(
        string="Automatically generated",
        default=False,
        readonly=True,
    )
    target_count = fields.Integer(
        string="Monthly goals",
        compute="_compute_totals",
        store=True,
    )
    has_all_months = fields.Boolean(
        string="All quarterly goals present",
        compute="_compute_totals",
        store=True,
    )
    missing_months = fields.Char(
        string="Missing months",
        compute="_compute_totals",
        store=True,
    )
    total_target = fields.Monetary(
        string="Total quarterly target",
        currency_field="currency_id",
        compute="_compute_totals",
        store=True,
    )
    total_achieved = fields.Monetary(
        string="Total achieved",
        currency_field="currency_id",
        compute="_compute_totals",
        store=True,
    )
    quarterly_pct = fields.Float(
        string="Quarterly performance (%)",
        compute="_compute_totals",
        store=True,
    )
    is_finalized = fields.Boolean(
        string="Quarter finalized",
        default=False,
        readonly=True,
    )
    is_eligible = fields.Boolean(
        string="Individual eligible",
        compute="_compute_totals",
        store=True,
    )
    team_total_target = fields.Monetary(
        string="Team target",
        currency_field="currency_id",
        compute="_compute_team_totals",
        store=True,
    )
    team_total_achieved = fields.Monetary(
        string="Team achieved",
        currency_field="currency_id",
        compute="_compute_team_totals",
        store=True,
    )
    team_quarterly_pct = fields.Float(
        string="Team performance (%)",
        compute="_compute_team_totals",
        store=True,
    )
    is_team_eligible = fields.Boolean(
        string="Team/coordinator eligible",
        compute="_compute_team_totals",
        store=True,
    )
    lost_commission_recovered = fields.Monetary(
        string="Lost commission recovered",
        currency_field="currency_id",
        compute="_compute_recovery",
        store=True,
    )
    bonus_amount = fields.Monetary(
        string="Special bonus amount",
        currency_field="currency_id",
        help=(
            "O prêmio especial não possui fórmula na política; preencha após a "
            "decisão da equipe."
        ),
    )
    prize_type = fields.Selection(
        selection=[
            ("raffle", "Sorteio"),
            ("celebration", "Celebração coletiva"),
            ("other", "Outro"),
        ],
        string="Prize type",
    )
    prize_description = fields.Char(string="Prize description")
    state = fields.Selection(
        selection=[
            ("pending", "Pending"),
            ("incomplete", "Incomplete goals"),
            ("eligible", "Eligible"),
            ("recovered", "Recovered/Paid"),
            ("lost", "Lost"),
        ],
        default="pending",
        readonly=True,
    )
    currency_id = fields.Many2one(
        "res.currency",
        default=lambda self: self.env.company.currency_id,
        required=True,
    )
    company_id = fields.Many2one(
        "res.company",
        string="Company",
        default=lambda self: self.env.company,
        required=True,
    )
    invoice_date = fields.Date(
        string="Settlement date",
        related="date_to",
        readonly=True,
        help="Data usada pelo fechamento de comissões: o fim do trimestre.",
    )

    @api.depends("agent_id", "quarter", "year")
    def _compute_name(self):
        for rec in self:
            rec.name = f"{rec.agent_id.name} - {rec.quarter}/{rec.year}"

    @api.depends("quarter", "year")
    def _compute_quarter_dates(self):
        for rec in self:
            if rec.quarter not in {"Q1", "Q2", "Q3", "Q4"} or not rec.year:
                rec.date_from = False
                rec.date_to = False
                continue
            first_month = (int(rec.quarter[1:]) - 1) * 3 + 1
            rec.date_from = fields.Date.from_string(f"{rec.year}-{first_month:02d}-01")
            rec.date_to = rec.date_from + relativedelta(months=3, days=-1)

    @api.depends(
        "monthly_targets",
        "monthly_targets.target_date",
        "monthly_targets.target_amount",
        "monthly_targets.achieved_amount",
        "is_finalized",
    )
    def _compute_totals(self):
        month_names = {
            1: "Jan",
            2: "Fev",
            3: "Mar",
            4: "Abr",
            5: "Mai",
            6: "Jun",
            7: "Jul",
            8: "Ago",
            9: "Set",
            10: "Out",
            11: "Nov",
            12: "Dez",
        }
        for rec in self:
            targets = rec.monthly_targets
            target_months = {
                target.target_date.month for target in targets if target.target_date
            }
            rec.target_count = len(targets)
            rec.has_all_months = len(target_months) == 3
            valid_quarter = rec.quarter in {"Q1", "Q2", "Q3", "Q4"}
            rec.missing_months = ", ".join(
                month_names[month]
                for month in range(1, 13)
                if month not in target_months
                and valid_quarter
                and (int(rec.quarter[1:]) - 1) * 3 + 1
                <= month
                <= int(rec.quarter[1:]) * 3
            )
            rec.total_target = sum(targets.mapped("target_amount"))
            rec.total_achieved = sum(targets.mapped("achieved_amount"))
            rec.quarterly_pct = (
                (rec.total_achieved / rec.total_target) * 100.0
                if rec.total_target
                else 0.0
            )
            rec.is_eligible = bool(
                rec.is_finalized
                and rec.has_all_months
                and rec.total_target
                and rec.total_achieved >= rec.total_target
            )

    @api.depends(
        "team_id",
        "agent_id",
        "date_from",
        "date_to",
        "monthly_targets",
        "is_finalized",
    )
    def _compute_team_totals(self):
        for rec in self:
            team = rec.team_id or rec.agent_id.crm_team_id
            if not team and rec.agent_id:
                team = self.env["crm.commission.target"]._get_team_of_partner(
                    rec.agent_id
                )
            if not team or not rec.date_from or not rec.date_to:
                rec.team_total_target = 0.0
                rec.team_total_achieved = 0.0
                rec.team_quarterly_pct = 0.0
                rec.is_team_eligible = False
                continue
            agent_ids = (
                self.env["crm.commission.target"]._get_team_member_partners(team).ids
            )
            if rec.agent_id.id not in agent_ids:
                agent_ids.append(rec.agent_id.id)
            targets = (
                self.env["crm.commission.target"]
                .sudo()
                .search(
                    [
                        ("target_scope", "=", "salesperson"),
                        ("agent_id", "in", agent_ids),
                        ("target_date", ">=", rec.date_from),
                        ("target_date", "<=", rec.date_to),
                    ]
                )
            )
            rec.team_total_target = sum(targets.mapped("target_amount"))
            rec.team_total_achieved = sum(targets.mapped("achieved_amount"))
            rec.team_quarterly_pct = (
                (rec.team_total_achieved / rec.team_total_target) * 100.0
                if rec.team_total_target
                else 0.0
            )
            target_months = {
                target.target_date.month for target in targets if target.target_date
            }
            rec.is_team_eligible = bool(
                rec.is_finalized
                and len(target_months) == 3
                and rec.team_total_target
                and rec.team_total_achieved >= rec.team_total_target
            )

    @api.depends(
        "monthly_targets",
        "monthly_targets.agent_id",
        "monthly_targets.target_date",
        "monthly_targets.performance_pct",
        "monthly_targets.target_amount",
        "monthly_targets.achieved_amount",
        "date_from",
        "date_to",
        "is_finalized",
    )
    def _compute_recovery(self):
        for rec in self:
            if not (
                rec.is_finalized
                and rec.has_all_months
                and rec.total_target
                and rec.total_achieved >= rec.total_target
            ):
                rec.lost_commission_recovered = 0.0
                continue
            rec.lost_commission_recovered = rec._calculate_lost_commission()

    def _get_quarterly_bonus_keys(self):
        keys = set()
        for bonus in self:
            if (
                bonus.agent_id
                and bonus.quarter in {"Q1", "Q2", "Q3", "Q4"}
                and bonus.year
            ):
                keys.add((bonus.agent_id.id, bonus.year, bonus.quarter))
        return keys

    @api.model
    def _sync_for_keys(self, keys):
        """Create or refresh exactly one bonus per salesperson and quarter."""
        target_model = self.env["crm.commission.target"].sudo()
        for agent_id, year, quarter in sorted(keys):
            if quarter not in {"Q1", "Q2", "Q3", "Q4"}:
                continue
            first_month = (int(quarter[1:]) - 1) * 3 + 1
            date_from = fields.Date.from_string(f"{year}-{first_month:02d}-01")
            date_to = date_from + relativedelta(months=3, days=-1)
            targets = target_model.search(
                [
                    ("target_scope", "=", "salesperson"),
                    ("agent_id", "=", agent_id),
                    ("target_date", ">=", date_from),
                    ("target_date", "<=", date_to),
                ],
                order="target_date",
            )
            bonuses = self.search(
                [
                    ("agent_id", "=", agent_id),
                    ("year", "=", year),
                    ("quarter", "=", quarter),
                ],
                order="id",
            )
            bonus = bonuses[:1]
            duplicates = bonuses[1:]
            if duplicates and duplicates.filtered(
                lambda item: item.auto_generated and not item.is_finalized
            ):
                duplicates.filtered(
                    lambda item: item.auto_generated and not item.is_finalized
                ).unlink()
            if not targets:
                if bonus and bonus.auto_generated and not bonus.is_finalized:
                    bonus.unlink()
                continue
            team = targets[:1].team_id or targets.agent_id[:1].crm_team_id
            values = {
                "monthly_targets": [(6, 0, targets.ids)],
                "team_id": team.id,
                "currency_id": targets[:1].currency_id.id,
            }
            if bonus:
                bonus.write(values)
            else:
                bonus = self.create(
                    {
                        **values,
                        "agent_id": agent_id,
                        "year": year,
                        "quarter": quarter,
                        "auto_generated": True,
                    }
                )
            bonus._finalize_if_closed()
            # Verifica se a equipe atingiu a meta para criar bônus da coordenadora
            self._sync_coordinator_bonus(team, year, quarter, date_from, date_to)

    def _sync_coordinator_bonus(self, team, year, quarter, date_from, date_to):
        """Cria/atualiza bônus trimestral para a coordenadora da equipe.

        Conforme Política de Comissionamento 2026: 'A Coordenadora também
        participa do bônus se a equipe atingir a meta coletiva do trimestre.'
        """
        if not team:
            return
        # Encontra a coordenadora (líder da equipe)
        coordinator_user = team.user_id
        if not coordinator_user:
            return
        coordinator_partner = coordinator_user.partner_id
        if (
            not coordinator_partner
            or coordinator_partner.type_partner != "coordenadora"
        ):
            return

        # Verifica se TODAS as orientadoras da equipe atingiram a meta trimestral
        orientadoras = (
            self.env["commission.member"]
            .sudo()
            .search(
                [
                    ("member_type", "=", "orientadora"),
                    ("team_id", "=", team.id),
                ]
            )
        )
        if not orientadoras:
            return

        team_total_target = 0.0
        team_total_achieved = 0.0
        has_all_months = True
        target_months = set()

        for orientadora in orientadoras:
            targets = (
                self.env["crm.commission.target"]
                .sudo()
                .search(
                    [
                        ("target_scope", "=", "salesperson"),
                        ("agent_id", "=", orientadora.partner_id.id),
                        ("target_date", ">=", date_from),
                        ("target_date", "<=", date_to),
                    ]
                )
            )
            team_total_target += sum(targets.mapped("target_amount"))
            team_total_achieved += sum(targets.mapped("achieved_amount"))
            for t in targets:
                target_months.add(t.target_date.month)

        # Verifica se tem os 3 meses do trimestre
        quarter_months = {
            "Q1": {1, 2, 3},
            "Q2": {4, 5, 6},
            "Q3": {7, 8, 9},
            "Q4": {10, 11, 12},
        }.get(quarter, set())
        has_all_months = quarter_months.issubset(target_months)

        # Cria ou atualiza bônus para a coordenadora
        existing = self.search(
            [
                ("agent_id", "=", coordinator_partner.id),
                ("year", "=", year),
                ("quarter", "=", quarter),
            ],
            order="id",
            limit=1,
        )

        if (
            team_total_target > 0
            and team_total_achieved >= team_total_target
            and has_all_months
        ):
            values = {
                "monthly_targets": [(6, 0, [])],
                "team_id": team.id,
                "currency_id": self.env.company.currency_id.id,
            }
            if existing:
                existing.write(values)
            else:
                existing = self.create(
                    {
                        **values,
                        "agent_id": coordinator_partner.id,
                        "year": year,
                        "quarter": quarter,
                        "auto_generated": True,
                    }
                )
            existing._finalize_if_closed()
        elif existing and existing.auto_generated and not existing.is_finalized:
            existing.unlink()

    def _get_rate_for_performance(self, performance_pct):
        self.ensure_one()
        date_from = self.date_from or fields.Date.context_today(self)
        date_to = self.date_to or fields.Date.context_today(self)
        # Mesma regra da meta, porém valendo o período inteiro do trimestre.
        return self.env["crm.commission.target"]._rate_for_period(
            performance_pct, date_from, date_to, self.agent_id.commission_id
        )

    def _get_monthly_commission_base(self, target):
        self.ensure_one()
        return target._get_commission_base()

    def _calculate_lost_commission(self):
        self.ensure_one()
        reference_rate = self._get_rate_for_performance(100.0)
        recovery = 0.0
        for target in self.monthly_targets.filtered(
            lambda item: item.performance_pct < 100.0
        ):
            actual_rate = self._get_rate_for_performance(target.performance_pct)
            lost_rate = max(0.0, reference_rate - actual_rate)
            if not lost_rate:
                continue
            commission_base = self._get_monthly_commission_base(target)
            recovery += commission_base * lost_rate / 100.0
        return recovery

    def _finalize_if_closed(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if not rec.date_to or today <= rec.date_to:
                continue
            targets = rec.monthly_targets
            target_months = {
                target.target_date.month for target in targets if target.target_date
            }
            total_target = sum(targets.mapped("target_amount"))
            total_achieved = sum(targets.mapped("achieved_amount"))
            rec.is_finalized = True
            if len(target_months) != 3:
                rec.state = "incomplete"
            elif total_target and total_achieved >= total_target:
                rec.state = (
                    "recovered" if rec._calculate_lost_commission() > 0 else "eligible"
                )
            else:
                rec.state = "lost"

    def action_finalize_quarter(self):
        self._finalize_if_closed()
        return True

    def _skip_settlement(self):
        """Evita faturar duas vezes a mesma recuperação de comissão.

        O assistente de fechamento só processa bônus com estado
        ``recovered`` e valor recuperado; este método ignora quem já tem
        linha de settlement ativa (não cancelada) e quem não tem regra de
        comissão no agente, já que ``commission.settlement.line`` exige
        a regra.
        """
        self.ensure_one()
        if self.state != "recovered" or self.lost_commission_recovered <= 0:
            return True
        if not self.agent_id.commission_id:
            return True
        return bool(
            self.env["commission.settlement.line"]
            .sudo()
            .search_count(
                [
                    ("quarterly_bonus_id", "=", self.id),
                    ("settlement_id.state", "!=", "cancel"),
                ]
            )
        )

    @api.model
    def _cron_sync_and_finalize_quarterly_bonuses(self):
        targets = self.env["crm.commission.target"]
        targets._sync_all_quarterly_bonuses()
        targets._sync_all_legacy_targets()
        today = fields.Date.context_today(self)
        bonuses = self.search([("date_to", "<", today)])
        bonuses.modified(["monthly_targets"])
        bonuses._finalize_if_closed()
        return True

    @api.constrains("quarter", "year")
    def _check_quarter(self):
        for rec in self:
            if rec.quarter not in {"Q1", "Q2", "Q3", "Q4"}:
                raise ValidationError(_("O trimestre deve ser Q1, Q2, Q3 ou Q4."))
            if not rec.year or rec.year < 2000:
                raise ValidationError(_("Informe um ano válido para o trimestre."))


class CommissionAgentRule(models.Model):
    _name = "commission.agent.rule"
    _description = "Commission rule per agent and product category"
    _order = "sequence, id"
    _rec_name = "agent_id"

    agent_id = fields.Many2one(
        "res.partner",
        string="Agent",
        domain=[("agent", "=", True)],
        required=True,
    )
    commission_id = fields.Many2one(
        "commission",
        string="Commission",
        required=True,
    )
    categ_ids = fields.Many2many(
        "product.category",
        string="Categories",
        required=True,
        help="Product categories that trigger this commission rule for this agent.",
    )
    sequence = fields.Integer(
        default=10,
        help="Lower sequence = higher priority when multiple rules match.",
    )
    deduct_proportional_discount = fields.Boolean(
        string="Desconto Proporcional",
        default=False,
        help=(
            "If enabled, when a sale order line has a discount, the same discount "
            "percentage will be applied to reduce the commission amount. "
            "Overrides the commission setting for this rule."
        ),
    )
    multiply_fixed_by_qty = fields.Boolean(
        string="Multiplicar Valor Fixo",
        default=True,
        help=(
            "When enabled, the fixed commission amount is multiplied by the "
            "quantity from the sale order line to calculate the commission. "
            "Overrides the commission setting for this rule."
        ),
    )

    ORIENTADORA_EXTRA_CATEGORY_NAMES = (
        "TAXA DE SALA",
        "MAT/MED",
        "COLA ORGANICA",
        "TAXA DE EQUIPAMENTO",
    )
    ORIENTADORA_EXTRAS_XMLID = "crm_commissions.commission_fixed_1pct_extras"

    @api.model
    def _get_orientadora_extras_commission(self):
        """Return the fixed 1% commission paid on the extras categories."""
        commission = self.env.ref(
            self.ORIENTADORA_EXTRAS_XMLID, raise_if_not_found=False
        )
        if commission:
            return commission
        # Fallback for databases where the xmlid was lost/renamed. The newest
        # record wins, so the version that also covers TAXA DE EQUIPAMENTO is
        # preferred over the old one without it.
        return self.env["commission"].search(
            [("name", "ilike", "Comissão Fixa 1%")],
            order="id desc",
            limit=1,
        )

    @api.model
    def _ensure_orientadora_extras_rules(self):
        """Make every orientadora earn the fixed 1% on the extras categories.

        The progressive commission is restricted to the LIO tree, so without
        an explicit per-category rule the extras lines would pay nothing at
        all. This method is idempotent and is used by the module upgrade and
        by the post-install hook, so a fresh database or a new orientadora
        gets the same treatment without a manual script.
        """
        extras = self._get_orientadora_extras_commission()
        if not extras:
            _logger.warning(
                "Orientadora extras: comissão fixa de 1%% não encontrada; "
                "as regras por categoria não foram criadas."
            )
            return {"created": 0, "updated": 0, "categories": 0}

        categories = self.env["product.category"].search(
            [("name", "in", list(self.ORIENTADORA_EXTRA_CATEGORY_NAMES))]
        )
        missing = set(self.ORIENTADORA_EXTRA_CATEGORY_NAMES) - set(
            categories.mapped("name")
        )
        if missing:
            _logger.warning(
                "Orientadora extras: categorias não encontradas: %s",
                sorted(missing),
            )
        if not categories:
            return {"created": 0, "updated": 0, "categories": 0}

        extra_ids = set(categories.ids)
        partners = self.env["res.partner"].search(
            [("type_partner", "=", "orientadora"), ("agent", "=", True)]
        )
        created = 0
        updated = 0
        for partner in partners:
            rules = self.search([("agent_id", "=", partner.id)])
            matching = rules.filtered(
                lambda rule, extra_ids=extra_ids: set(rule.categ_ids.ids) & extra_ids
            )
            if matching:
                rule = matching[0]
                current_ids = set(rule.categ_ids.ids)
                if rule.commission_id != extras or not extra_ids.issubset(current_ids):
                    rule.write(
                        {
                            "commission_id": extras.id,
                            "categ_ids": [
                                (6, 0, list(current_ids | extra_ids))
                            ],
                        }
                    )
                updated += 1
                continue
            self.create(
                {
                    "agent_id": partner.id,
                    "commission_id": extras.id,
                    "categ_ids": [(6, 0, list(extra_ids))],
                    "sequence": 10,
                }
            )
            created += 1
        _logger.info(
            "Orientadora extras: %s regra(s) criada(s), %s atualizada(s), "
            "%s categoria(s)",
            created,
            updated,
            len(categories),
        )
        return {
            "created": created,
            "updated": updated,
            "categories": len(categories),
        }
