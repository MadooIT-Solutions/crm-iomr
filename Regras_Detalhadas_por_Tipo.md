# Regras Detalhadas de Comissão por Tipo de Agente

## 1. Política de Comissionamento 2026 (Comissão Base)

### 1.1 Dados Gerais da Política
| Campo | Valor | Descrição |
|------|-------|-----------|
| `crm_min_pct` | 95.0% | IS-CRM mínimo para elegibilidade de bônus |
| `crm_bonus_rate` | 0.25% | Adicional quando IS-CRM >= 95% |
| `crm_penalty_rate` | 0.25% | Dedução quando IS-CRM < 95% |
| `coordinator_rate` | 0.5% | Taxa fixa para coordenadora sobre vendas totais das orientadoras |
| `max_discount_pct` | 5.0% | Desconto máximo sem aprovação da gestão |
| `margin_min_pct` | 35.0% | Margem mínima para elegibilidade de comissão |

### 1.2 Faixas de Performance (commission.policy.line)
| Faixa de Performance | Taxa de Comissão | Regra |
|---------------------|------------------|-------|
| 0% a 50% | 0.25% | Menor performance |
| 51% a 80% | 0.45% | Performance intermediária |
| 81% a 100% | 0.75% | Meta atingida |
| 101% a 120% | 1.25% | Acima da meta |
| Acima de 120% | 1.75% | Performance excepcional |

**Fórmula da taxa final:**
```
taxa_final = taxa_base ± IS-CRM (bonus/penalty)
```
- Se IS-CRM >= 95%: `taxa_final = taxa_base + 0.25%`
- Se IS-CRM < 95%: `taxa_final = taxa_base - 0.25%`

---

## 2. Orientadoras (type_partner = "orientadora")

### 2.1 Meta e Performance
- **Escopo**: Meta individual por pessoa (`target_scope = "salesperson"`)
- **Meta trimestral**: Soma das 3 metas mensais da mesma pessoa (PDF pág. 10)
- **Performance (%)**: `(achieved_amount / target_amount) * 100`

### 2.2 Taxa de Comissão Base
A taxa vem da `commission.policy` com base na performance do mês:

| Performance | Taxa Base |
|------------|-----------|
| 0-50% | 0.25% |
| 51-80% | 0.45% |
| 81-100% | 0.75% |
| 101-120% | 1.25% |
| >120% | 1.75% |

### 2.3 Adição/Subtração IS-CRM
```
taxa_final = taxa_base + (IS-CRM >= 95% ? +0.25% : -0.25%)
```

### 2.4 Comissão Fixa 1% - Categorias de Extras
**Comissão**: "Comissão Fixa 1% (Taxa Sala / Mat-Med / Cola / Taxa Equipamento)"
- **XMLID**: `crm_commissions.commission_fixed_1pct_extras`
- **Tipo**: `commission_type = "fixed"`
- **fix_qty**: 1.0 (1%)
- **amount_base_type**: `gross_amount`
- **Categories atendidas**:
  - TAXA DE SALA
  - MAT/MED
  - COLA ORGANICA
  - TAXA DE EQUIPAMENTO

**Como funciona**: Cada orientadora tem uma regra em `commission.agent.rule` vinculando essas 4 categorias de produto à comissão fixa de 1%. Criada pelo script `set_orientadora_extra_commission.py`.

### 2.5 Comissão Progressiva LIO
- Apenas para categoria **LIO** e subcategorias
- As faixas da política 2026 se aplicam (0.25% a 1.75% conforme performance)
- Restrito exclusivamente à categoria LIO via `commission.agent.rule`

### 2.6 Deduções Padrão
- **Taxa de cartão**: Pode ser deduzida se `deduct_card_fee = True` na regra de comissão
- **Impostos**: Podem ser deduzidos via `tax_deduction_pct` ou `deduct_taxes = True`
- **Mínima margin**: 35% - se a margem de lucro estiver abaixo, a comissão não é elegível
- **Máximo desconto**: 5% - descontos acima exigem aprovação da gestão

---

## 3. SDR (type_partner = "sdr")

### 3.1 Meta e Performance
- **Escopo**: Meta individual por pessoa (`target_scope = "salesperson"`)
- **Meta trimestral**: Igual às orientadoras - soma das 3 metas mensais
- **Performance (%)**: `(achieved_amount / target_amount) * 100`

### 3.2 Taxa de Comissão
- **Comissão**: "SDR 1% fixo"
- **XMLID**: `crm_commissions.commission_sdr_1pct_fixo` (criada via script)
- **Tipo**: `commission_type = "product"` (diferente da orientadora)
- **fix_qty**: 1.0 (1%)
- **Base de cálculo**: Sobre o valor da venda (receita)

**Observação**: A comissão SDR 1% fixa aplica-se quando a venda não went through o funil LIO restrictivo. Ela é mais geral que a progressiva LIO das orientadoras.

### 3.3 Adição/Subtração IS-CRM
Igual às orientadoras:
```
taxa_final = taxa_base + (IS-CRM >= 95% ? +0.25% : -0.25%)
```

### 3.4 Deduções Padrão
- **Taxa de cartão**: Igual às orientadoras (campo `deduct_card_fee`)
- **Impostos**: Igual às orientadoras (campo `tax_deduction_pct`)
- **Mínima margin**: 35%
- **Máximo desconto**: 5%

---

## 4. Coordenadora (type_partner = "coordenadora")

### 4.1 Participação no Bônus Trimestral
- **Condição**: A equipe (todas as orientadoras) deve bater a meta total trimestral
- **Método**: `_sync_coordinator_bonus()` verifica se todas as orientadoras da equipe atingiram a meta
- **Se elegível**: Cria bônus trimestral para a coordenadora

### 4.2 Taxa de Comissão Própria
- **Comissão**: "Comissão Coordenador(a) (via política)"
- **XMLID**: `crm_commissions.commission_coordinator_policy`
- **Tipo**: `commission_type = "coordinator"`
- **Taxa**: `coordinator_rate` da política ativa (padrão: **0.5%**)
- **Base**: `gross_amount` (faturamento bruto)

**Como é calculado**: A coordenadora recebe 0.5% sobre o faturamento bruto total das orientadoras da sua equipe. Isso é diferente da comissão individual das orientadoras - é um adicional sobre as vendas da equipe.

### 4.3 IS-CRM
- A coordenadora também segue a regra IS-CRM (+0.25% / -0.25%), mas isso se aplica à comissão individual das orientadoras, não à taxa fixa 0.5% da coordenadora.

### 4.4 Deduções
- Igual às orientadoras: taxa de cartão, impostos, mínima margin 35%, máximo desconto 5%

---

## 5. Médicos (type_partner = "doctorint" / "doctorext")

### 5.1 Regras de Repasse (do arquivo `Regras de Repasse dos Médicos Sócios.xlsx`)
Todas as regras são **independentes** do sistema de metas trimestrais de orientadoras/SDR. Não participam do `crm.commission.target` nem do `crm.commission.quarterly.bonus`.

| Categoria | Tipo de Repasse | Percentual | Base de Cálculo | Impostos | Taxa de Cartão |
|-----------|----------------|------------|-----------------|----------|----------------|
| **CONSULTA** | Repasse Médico(a) - Consulta | **60%** sobre receita | Subtotal da venda | 16,33% | Varia conforme forma pgto |
| **EXAME** | Repasse Médico(a) - Exame | **50%** sobre receita | Subtotal da venda | 11,73% | Varia conforme forma pgto |
| **CIRURGIA** | Repasse Médico(a) - Cirurgia (Honorário) | **100%** sobre honorário | Receita líquida (subtotal - impostos) | 11,73% | Varia conforme forma pgto |

### 5.2 Detalhes por Categoria

#### 5.2.1 CONSULTA (60%)
- **Comissão**: 60% sobre a receita da consulta
- **Base líquida**: `subtotal - impostos 16,33% - taxa de cartão`
- **Observação**: "Taxa cartão varia conforme forma de pgto. Impostos: 16,33%"
- **XMLID esperada**: `crm_commissions.commission_doctor_consulta`

#### 5.2.2 EXAME (50%)
- **Comissão**: 50% sobre a receita do exame
- **Base líquida**: `subtotal - impostos 11,73% - taxa de cartão`
- **Observação**: "Impostos: 27,5% | Taxas: 2,50%" (note: a taxa de 11,73% parece ser a comissão, e há impostos adicionais de 27,5% sobre a base líquida ou sobre o total - a documentação do portal mostra ambas as interpretações)
- **XMLID esperada**: `crm_commissions.commission_doctor_exame`

#### 5.2.3 CIRURGIA (100%)
- **Comissão**: 100% sobre o honorário (médico recebe o total)
- **Base líquida**: `subtotal - impostos 11,73% - taxa de cartão`
- **Observação**: "Impostos: 27,5% | Taxas: 2,50%" - a comissão é 100% mas ainda há deduções de impostos e taxas
- **XMLID esperada**: `crm_commissions.commission_doctor_cirurgia`

### 5.3 Como são aplicadas
1. **Criação de comissões**: Script `set_doctor_repasse_commission.py` cria/atualiza registros de `commission` do tipo `fixed` com `fix_qty` variando (60, 50, 100) e `tax_deduction_pct` correspondente (16.33, 11.73)
2. **Regras por categoria**: Cada médico tem regras em `commission.agent.rule` vinculando as categorias de produto CONSULTA, EXAME, CIRURGIA ao respectivo commission
3. **Integração com sale.order**: As regras são aplicadas automaticamente ao computar agent_ids nas linhas de venda (`sale.order.line._compute_agent_ids()`)
4. **Não cumulativo**: As regras de médico são separadas das de orientadora/SDR - uma mesma venda não pode ter ambas as comissões aplicadas

### 5.4 Deduções Específicas
- **Impostos**: 16,33% (consulta), 11,73% (exame/cirurgia) - retidos na fonte
- **Taxa de cartão**: Variável, calculada sobre o valor da transação
- **Líquido ao médico**: `receita - impostos - taxa cartão - comissao_já_deduzida`
- **Nota**: A comissão do médico (60%, 50%, 100%) é sobre a receita **antes** dos impostos, ou a base líquida depende da configuração `amount_base_type` e `tax_deduction_pct` do commission criado

---

## 6. Resumo Comparativo

| Aspecto | Orientadora | SDR | Coordenadora | Médico |
|--------|-------------|-----|--------------|--------|
| **Tipo de agente** | `type_partner = "orientadora"` | `type_partner = "sdr"` | `type_partner = "coordenadora"` | `type_partner = "doctorint"/"doctorext"` |
| **Meta trimestral** | Individual (3 meses) | Individual (3 meses) | Coletiva (equipe deve bater meta) | Não aplica (regras próprias) |
| **Taxa base** | Política 2026 (0.25% a 1.75% conforme performance) | 1% fixo | 0.5% fixo sobre vendas da equipe | 60% / 50% / 100% por categoria |
| **IS-CRM** | +0.25% / -0.25% sobre taxa base | +0.25% / -0.25% sobre taxa base | Não se aplica à taxa 0.5% | Não se aplica (regras próprias) |
| **Comissão extras** | 1% fixo em 4 categorias (TAXA SALA, MAT/MED, COLA, TAXA EQUIP) | Incluso no 1% fixo | Não aplica | Não aplica |
| **Fechamento** | Trimestral via `_finalize_if_closed()` | Trimestral via mesmo fluxo | Depende do team_total_target | Individual por venda (Excel) |
| **Base de cálculo** | Faturamento bruto (pode deduzir taxa imposto) | Sobre receita da venda | Sobre faturamento da equipe | Varia por consulta/exame/cirurgia |
| **Arquivo de regras** | Política 2026 + agent rules | `SDR 1% fixo` | Política + agent rules | `Regras de Repasse dos Médicos Sócios.xlsx` |

---
*Documento gerado baseado na implementação no código Odoo e na Política de Comissionamento 2026.*