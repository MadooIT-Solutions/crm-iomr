# Fluxo de Fechamento das Comissões e Regras Atuais (Com Análise da Taxa de Cartão)

## Visão Geral

Este documento descreve o fluxo de fechamento das comissões e as regras atuais para cada tipo de agente no sistema CRM: **Orientadoras, SDR, Coordenadora e Médicos**. As informações são baseadas na *Política de Comissionamento 2026, Sua Performance, Nosso Sucesso* e na implementação no modelo `crm_commission_models.py`.

**Destaque importante:** A taxa de cartão de crédito é deduzida da base de cálculo **apenas** quando `amount_base_type == "net_amount_deduction"`. Quando `amount_base_type == "gross_amount"`, a comissão incide sobre o valor bruto e taxes/taxa de cartão são adicionais (não descontam da base).

---

## 1. Fluxo de Fechamento (Close Flow)

O fechamento das comissões ocorre trimestralmente e é gerenciado pelo método `_finalize_if_closed()` (`models/crm_commission_models.py:1610`). O processo segue estes passos:

### 1.1. Quando o fechamento acontece
- O método roda sempre que há uma atualização de bônus trimestrais (cron diário às 00:05 ou manual via `action_finalize_quarter`).
- Ele verifica se `date_to < hoje` (data de fim do trimestre já passou).

### 1.2. Etapas do fechamento

| Etapa | Condição | Resultado |
|------|----------|-----------|
| **3 meses presentes + achieved ≥ target** | `len(target_months) == 3` e `total_achieved >= total_target` | `state = "eligible"` (se não houver comissão perdida recuperada) ou `state = "recovered"` (se houver recuperação de comissão perdida) |
| **Menos de 3 meses** | `len(target_months) != 3` | `state = "incomplete"` |
| **Abaixo do target** | `total_achieved < total_target` | `state = "lost"` |

### 1.3. Estados finais do bônus trimestral

- **`pending`** — bônus ainda não finalizado
- **`eligible`** — elegível para bônus (meta atingida, tudo em dia)
- **`recovered`** — meta atingida com recuperação de comissão perdida de meses anteriores
- **`lost`** — meta não atingida
- **`incomplete`** — meses faltantes no trimestre

### 1.4. Recuperação de comissão perdida

Se o vendedor não bater 100% em algum mês, mas ao final do quarter cobrir a meta total trimestral, os percentuais perdidos nos meses anteriores são devolvidos integralmente (PDF pág. 11).

Exemplo Q1: Jan 0,70% (−0,30%) → Fev 0,70% (−0,30%) → Mar meta coberta → **+0,60% devolvidos**

### 1.5. Participação da Coordenadora

Conforme política: *"A Coordenadora também participa do bônus se a equipe atingir a meta coletiva do trimestre."*

O método `_sync_coordinator_bonus()` (`models/crm_commission_models.py:1480`) verifica se **todas** as orientadoras da equipe atingiram a meta trimestral. Se sim, cria/atualiza o bônus da coordenadora.

### 1.6. Como a Taxa de Cartão Incide no Fechamento

O método `_get_deducted_base_amount()` (`commission_mixin.py:270-302`) segue a regra de repasse brasileira: `[preço - impostos - taxa cartão]`.

**A taxa de cartão incide sobre a base de cálculo apenas quando:**

```
amount_base_type == "net_amount_deduction"
```

Nesse caso, o fluxo é:
1. `base = price_total` (valor bruto da venda)
2. `base -= _get_line_tax_amount()` (impostos da linha)
3. `base -= _get_card_fee_amount()` (parte proporcional da taxa de cartão do pedido)
4. `base = max(0, base)` ← **base líquida** para cálculo da comissão
5. Comissão é calculada sobre essa base líquida

**Quando `amount_base_type == "gross_amount"`:**
- A comissão incide sobre o `price_total` (bruto)
- Impostos e taxa de cartão **não são automaticamente descontados** da base
- Eles são valores adicionais (incidem sobre o cliente, não sobre a comissão paga ao agente)

---

## 2. Regras Atuais por Tipo de Agente (Com Análise da Taxa de Cartão)

### 2.1. Orientadoras

| Aspecto | Regra | Cartão incide? |
|--------|-------|----------------|
| **Tipo no sistema** | `type_partner = "orientadora"` | — |
| **Escopo de meta** | Meta individual por pessoa (`target_scope = "salesperson"`) | — |
| **Meta trimestral** | Soma das 3 metas mensais da mesma pessoa (PDF pág. 10) | — |
| **Taxa de comissão base** | Política 2026 com faixas progressivas (0.25% a 1.75% conforme performance) | — |
| **Comissão 1% - Extras** | `amount_base_type = "gross_amount"` | **NÃO** — comissão sobre o bruto, taxes e cartão são adicionais |
| **Comissão Progressiva LIO** | `amount_base_type = "gross_amount"` | **NÃO** — comissão sobre o bruto, taxes e cartão são adicionais |
| **IS-CRM bonus/penalty** | +0.25% se IS-CRM ≥ 95%; −0.25% se IS-CRM < 95% | — |
| **Mínima margin** | 35% (campo `min_margin`) | — |
| **Máximo desconto** | 5% (campo `max_discount`) | — |
| **Fechamento** | Trimestral; estado depende de achieved vs target e IS-CRM do mês | — |
| **Exemplo de taxa** | PDF pág. 7: vendas compartilhadas rateiam igualmente entre participantes (ex.: comissão 1% dividida entre 4 pessoas = 0,25% cada) | — |

**Resumo da taxa de cartão para orientadoras:**
- Apenas as comissões configuradas com `amount_base_type = "net_amount_deduction"` terão a taxa de cartão descontada da base automaticamente.
- As comissões 1% (extras) e Progressiva LIO têm `amount_base_type = "gross_amount"`, então a taxa de cartão **não incide** sobre a base de cálculo da comissão (incide sobre o cliente/fatura).

---

### 2.2. SDR

| Aspecto | Regra | Cartão incide? |
|--------|-------|----------------|
| **Tipo no sistema** | `type_partner = "sdr"` | — |
| **Escopo de meta** | Meta individual por pessoa (`target_scope = "salesperson"`) | — |
| **Meta trimestral** | Igual às orientadoras: soma das 3 metas mensais | — |
| **Taxa de comissão** | "SDR 1% fixo"<br>`commission_type = "product"` | **Verificar configuração** — depende do `amount_base_type` definido na regra |
| **IS-CRM bonus/penalty** | +0.25% se IS-CRM ≥ 95%; −0.25% se IS-CRM < 95% (mesma regra das orientadoras) | — |
| **Mínima margin** | 35% | — |
| **Máximo desconto** | 5% | — |
| **Fechamento** | Mesmo fluxo das orientadoras — trimestral, estados `eligible`/`recovered`/`lost`/`incomplete` | — |
| **Observação** | SDRs vinculados a orientadoras podem ter suas vendas contabilizadas nas metas da orientadora (via `sdr_agent_ids`), mas também têm próprias metas e comissões | — |

**Resumo da taxa de cartão para SDR:**
- Depende da configuração do commission criado para as regras SDR.
- Se `amount_base_type = "net_amount_dedução"`, então a taxa de cartão incide sobre a base.
- Se `amount_base_type = "gross_amount"`, a taxa de cartão não incide sobre a base da comissão.

---

### 2.3. Coordenadora

| Aspecto | Regra | Cartão incide? |
|--------|-------|----------------|
| **Tipo no sistema** | `type_partner = "coordenadora"` | — |
| **Participação no bônus trimestral** | Participa do prêmio especial se a **equipe** bater a meta total trimestral (PDF pág. 11) | — |
| **Como é calculado** | Taxa fixa 0,5% sobre vendas totais da equipe | **SIM** — incide sobre base líquida |
| **Método** | `_sync_coordinator_bonus()` verifica se todas as orientadoras da equipe atingiram a meta; se sim, cria bônus para a coordenadora | — |
| **Meta própria** | A coordenadora também tem metas mensais individuais como vendedora (`agent_id`), mas o bônus extra é coletivo | — |
| **IS-CRM** | Igual às demais — afeta a taxa final da comissão individual | — |
| **Fechamento** | O bônus da coordenadora segue o mesmo fechamento do trimestre; estado depende do `team_total_achieved >= team_total_target` e dos 3 meses presentes | — |
| **Dependência** | O bônus da coordenadora **depende** da meta da equipe ser cumprida por todas as orientadoras; atualmente há uma divergência onde o sistema exige 4× o valor real da tabela da página 10 (ver análise trimestral.md) | — |
| **Taxa de cartão** | `amount_base_type = "net_amount_deduction"` e `deduct_card_fee = True` | **SIM** — incide sobre base líquida da equipe |

**Resumo da taxa de cartão para coordenadora:**
- A coordenadora de 0,5% tem `amount_base_type = "net_amount_deduction"` e `deduct_card_fee = True` (conforme `crm_commission_data.xml:70`).
- **A taxa de cartão INCIDE** sobre a base de cálculo.
- Fluxo: base = price_total - impostos - taxa_cartão(parte proporcional) → comissão 0,5% sobre esse valor líquido.

---

### 2.4. Médicos

| Aspecto | Regra | Cartão incide? |
|--------|-------|----------------|
| **Tipo no sistema** | Agentes do tipo `doctorint` / `doctorext` (não `orientadora`, `sdr` ou `coordenadora`) | — |
| **Regras de repasse** | Definidas no arquivo **`Regras de Repasse dos Médicos Sócios.xlsx`** — variam por categoria de produto: | — |
| | • **CONSULTA** → 60% sobre receita (taxa 16,33) | — |
| | • **EXAME** → 50% sobre receita (taxa 11,73) | — |
| | • **CIRURGIA** → 100% sobre honorário (taxa 11,73) | — |
| **Base de cálculo** | Sobre o valor líquido que o médico recebe da operadora (ex.: Unimed) — "Baseada no valor líquido que o médico recebe da Unimed" | — |
| **Não acumulam com comissão de vendeda** | As regras de médico são independentes; não participam do sistema de metas trimestrais de orientadoras/SDR | — |
| **Integração** | O repasse é aplicado nas linhas de settlement via script `set_doctor_repasse_commission.py`; as categorias de produto mapeiam para os respectivos repasses | — |
| **Fechamento** | Não segue o fluxo trimestre de CRM; cada venda de médico é fechada individualmente com base nas regras de categoria | — |

**Detalhamento por Categoria (com taxa de cartão):**

| Categoria | `amount_base_type` | `deduct_taxes` | `deduct_card_fee` | Como funciona |
|-----------|-------------------|----------------|-------------------|---------------|
| **CONSULTA** (60%) | `net_amount_deduction` | `eval=True` | `eval=True` | **Taxa de cartão INCIDE**<br>1. Base = price_total - impostos(16,33%) - taxa_cartão(parte proporcional)<br>2. Comissão = 60% da base líquida<br>3. Médico recebe: base líquida - comissão |
| **EXAME** (50%) | `net_amount_deduction` | `eval=True` | `eval=True` | **Taxa de cartão INCIDE**<br>1. Base = price_total - impostos(11,73%) - taxa_cartão(parte proporcional)<br>2. Comissão = 50% da base líquida<br>3. Médico recebe: base líquida - comissão |
| **CIRURGIA** (100%) | `net_amount_deduction` | `eval=True` | `eval=True` | **Taxa de cartão INCIDE**<br>1. Base = price_total - impostos(11,73%) - taxa_cartão(parte proporcional)<br>2. Comissão = 100% sobre honorário (médico recebe honorário líquido)<br>3. Base líquida = honorário - impostos - taxa_cartão |

**Resumo da taxa de cartão para médicos:**
- ✅ **SIM, a taxa de cartão incide sobre todas as comissões médicas** (consulta, exame, cirurgia).
- Todas têm `amount_base_type = "net_amount_deduction"` e `deduct_card_fee = eval=True` (conforme `crm_commission_data.xml:95,107,119`).
- A base de cálculo já vem descontada dos impostos e da taxa de cartão antes da porcentagem ser aplicada.

---

## 3. Resumo Comparativo: Quando a Taxa de Cartão Incide

| Tipo de Agente | Comissão | `amount_base_type` | `deduct_card_fee` | Cartão incide sobre a base? |
|---------------|----------|-------------------|-------------------|---------------------------|
| Médico - Consulta | 60% | `net_amount_deduction` | `True` | **SIM** ✅ |
| Médico - Exame | 50% | `net_amount_deduction` | `True` | **SIM** ✅ |
| Médico - Cirurgia | 100% | `net_amount_deduction` | `True` | **SIM** ✅ |
| Coordenadora | 0,5% | `net_amount_deduction` | `True` | **SIM** ✅ |
| Orientadora - 1% Extras | 1% | `gross_amount` | `False` (padrão) | **NÃO** ❌ (sobre bruto) |
| Orientadora - Progressiva LIO | Progressiva | `gross_amount` | `False` (padrão) | **NÃO** ❌ (sobre bruto) |
| Orientadora - Outras (se configurado) | Variável | *depende* | *depende* | *depende da configuração* |
| SDR - 1% fixo | 1% | *verificar* | *verificar* | *verificar* |

---

## 4. Pontos de Atenção

| # | Problema | Impacto | Observação |
|---|----------|---------|------------|
| 1 | `is_team_eligible` compara contra meta errada (4× o valor real) | Coordenadora quase nunca fica elegível | Documentado na seção 3.1 da análise trimestral.md |
| 2 | Divisão de meta (`split_team_target`) gera metas diferentes da tabela PDF | Pode causar divergência de expectativas | Decisão de negócio — manter metas individuais cadastradas diretamente |
| 3 | Meta trimestral não digitada — é sempre soma das mensais | Requer cuidado ao cadastrar 3 metas mensais iguais ao trimestre desejado |
| 4 | Médicos têm regras próprias (Excel) — não se misturam com orientadora/SDR | Separação completa de fluxos | Regras no arquivo `Regras de Repasse dos Médicos Sócios.xlsx` |
| 5 | Fechamento é irreversível (`is_finalized = True`) | Cuidado ao fechar trimestres ainda em andamento | Não há como reabrir um trimestre já finalizado |
| **6** | **Orientadoras 1% extras e Progressiva LIO têm `amount_base_type = "gross_amount"`** | **Taxa de cartão NÃO incide sobre a base da comissão** | Comissão é paga sobre o bruto; taxes e cartão são valores adicionais ao cliente. Se a intenção fosse incidir o cartão, seria necessário mudar para `net_amount_deduction`. |
| **7** | **Coordenadora e Médicos têm `amount_base_type = "net_amount_deduction"`** | **Taxa de cartão INCIDE sobre a base** | Essa é a configuração atual que garante que a repasse rule `[preço - impostos - taxa cartão]` seja aplicada automaticamente. |

---

## 5. Referências de Código

| Funcionalidade | Local |
|---------------|-------|
| Registro do bônus | `models/crm_commission_models.py:1131` `_sync_for_keys()` |
| Chaves por pessoa/trimestre | `models/crm_commission_models.py:345` `_get_quarterly_bonus_keys()` |
| Cron diário | `data/crm_quarterly_bonus_cron.xml` |
| Totais individuais | `models/crm_commission_models.py:995` `_compute_totals()` |
| Totais da equipe | `models/crm_commission_models.py:1049` `_compute_team_totals()` |
| Fechamento do trimestre | `models/crm_commission_models.py:1288` `_finalize_if_closed()` |
| Recuperação de comissão | `models/crm_commission_models.py:1273` `_calculate_lost_commission()` |
| Divisão de meta | `models/crm_commission_models.py:656` `_split_team_target_amount()` |
| Membros da equipe | `models/crm_commission_models.py:598` `_get_team_member_partners()` |
| **Dedução de taxa de cartão** | `models/commission_mixin.py:270-302` `_get_deducted_base_amount()` |
| **Cálculo único de comissão** | `models/commission_mixin.py:304-331` `_get_single_commission_amount()` |
| **Valor do cartão por linha** | `models/commission_mixin.py:158-192` `_get_card_fee_amount()` |
| **Impostos da linha** | `models/commission_mixin.py:207-248` `_get_line_tax_amount()` |
| Regras de médico (repasse) | `scripts/set_doctor_repasse_commission.py` |
| Comissão fixa 1% orientadora | `scripts/setup_orientadora_members.py` |
| Dados de política | `data/commission_policy_data.xml` |
| Dados de comissão | `data/crm_commission_data.xml` |

---

## 6. Como Verificar/Alterar a Configuração

Para verificar se a taxa de cartão incide sobre uma comissão específica:

```python
# No Odoo shell ou Python
commission = env['commission'].browse(id)
print(f"amount_base_type: {commission.amount_base_type}")
print(f"deduct_card_fee: {commission.deduct_card_fee}")
print(f"deduct_taxes: {commission.deduct_taxes}")

# Se amount_base_type for "net_amount_deduction" e deduct_card_fee for True:
# → A taxa de cartão INCIDIRÁ sobre a base de cálculo automaticamente
# Se amount_base_type for "gross_amount":
# → A taxa de cartão NÃO incide automaticamente; comissão é sobre o bruto
```

**Para mudar o comportamento** (ex.: fazer a taxa de cartão incidir sobre a orientadora 1% extras):

```xml
<record id="commission_fixed_1pct_extras" model="commission">
    <field name="amount_base_type">net_amount_deduction</field>  <!-- Mudança -->
    <field name="deduct_taxes" eval="True"/>
    <field name="deduct_card_fee" eval="True"/>
</record>
```

**Cuidado:** Isso alterará o valor líquido pago às orientadoras, pois a base passará a ser `price_total - impostos - taxa_cartão` em vez de APENAS `price_total`.

---
*Documento gerado baseado na análise do código Odoo em execução e na configuração atual do banco de dados.*