# Como a Taxa de Cartão de Crédito é Aplicada no Odoo Correndo

Baseado na análise do modelo `commission_mixin.py` e dos dados de configuração em `crm_commission_data.xml`.

## Resumo Importante

A taxa de cartão de crédito é deduzida **antes** do cálculo da comissão **apenas quando** `amount_base_type == "net_amount_deduction"`. Caso contrário, a comissão incide sobre o valor bruto (gross).

## Fluxo de Cálculo

O método `_get_deducted_base_amount()` (`commission_mixin.py:270-302`) segue a regra de repasse brasileira: `[preço - impostos - taxa cartão]`.

```
base = gross (price_total)
     - impostos da linha (_get_line_tax_amount())
     - parte da taxa de cartão (_get_card_fee_amount())
     = max(0, base)  ← base líquida para cálculo da comissão
```

## Quando a taxa de cartão incide

| Cenário | `amount_base_type` | Taxa de cartão incide? | O que acontece |
|--------|-------------------|------------------------|----------------|
| **Net deduction** | `net_amount_deduction` | **SIM** | Base líquida = price_total - impostos - taxa_cartão → comissão sobre esse valor |
| **Gross** | `gross_amount` | **NÃO** (por padrão) | Comissão sobre price_total, taxes e card fee são adicionais (não descontam da base) |
| **Mixed** | Outros valores | Depende da lógica | Ver código específico |

---

## Detalhamento por Tipo de Agente

### 1. Médicos (Consulta, Exame, Cirurgia)

**Configuração atual** (`crm_commission_data.xml:89-122`):

| Comissão | `amount_base_type` | `deduct_taxes` | `deduct_card_fee` | Como funciona |
|----------|-------------------|----------------|-------------------|---------------|
| Consulta (60%) | `net_amount_deduction` | `eval=True` | `eval=True` | **Taxa de cartão INCIDE**<br>1. Base = price_total - impostos(16,33%) - taxa_cartão<br>2. Comissão = 60% da base líquida<br>3. Médico recebe: base líquida - comissão |
| Exame (50%) | `net_amount_deduction` | `eval=True` | `eval=True` | **Taxa de cartão INCIDE**<br>1. Base = price_total - impostos(11,73%) - taxa_cartão<br>2. Comissão = 50% da base líquida<br>3. Médico recebe: base líquida - comissão |
| Cirurgia (100%) | `net_amount_deduction` | `eval=True` | `eval=True` | **Taxa de cartão INCIDE**<br>1. Base = price_total - impostos(11,73%) - taxa_cartão<br>2. Comissão = 100% sobre honorário<br>3. Médico recebe o honorário líquido |

**Impacto prático:**
- A comissão do médico é calculada SOBRE o valor líquido (já com taxes e cartão descontados)
- Exemplo Consulta: Venda de R$ 100,00
  - Impostos: R$ 16,33
  - Taxa cartão (ex: 3% sobre a fatura): R$ 2,91 (parte proporcional)
  - Base líquida: R$ 100,00 - R$ 16,33 - R$ 2,91 = R$ 80,76
  - Comissão 60%: R$ 48,46
  - Líquido ao médico: R$ 80,76 - R$ 48,46 = R$ 32,30

---

### 2. Coordenadora

**Configuração atual** (`crm_commission_data.xml:65-73`):

| Comissão | `amount_base_type` | `deduct_taxes` | `deduct_card_fee` | Como funciona |
|----------|-------------------|----------------|-------------------|---------------|
| Coordenadora (0,5%) | `net_amount_deduction` | `eval=True` | `eval=True` | **Taxa de cartão INCIDE**<br>1. Base = price_total - impostos da linha - taxa_cartão (parte proporcional)<br>2. Comissão = 0,5% da base líquida<br>3. Base líquida = faturamento líquido da equipe |

**Importante:** A coordenadora de 0,5% incide **sobre as vendas totais das orientadoras** da sua equipe, após o desconto dos impostos e da taxa de cartão de cada venda.

**Exemplo:**
- Equipe vende R$ 1.000,00 num mês
- Impostos totais: R$ 180,00
- Taxa cartão total (parte proporcional): R$ 50,00
- Base líquida da equipe: R$ 1.000,00 - R$ 180,00 - R$ 50,00 = R$ 770,00
- Comissão coordenadora 0,5%: R$ 3,85
- Esse valor é sobre o faturamento líquido da equipe

---

### 3. Orientadora - Comissão Fixa 1% (Extras)

**Configuração atual** (`crm_commission_data.xml:53-60`):

| Comissão | `amount_base_type` | `deduct_taxes` | `deduct_card_fee` | Como funciona |
|----------|-------------------|----------------|-------------------|---------------|
| 1% Extras (Taxa Sala, MAT/MED, COLA, TAXA EQUIP) | `gross_amount` | **Não definida** (padrão False) | **Não definida** (padrão False) | **Taxa de cartão NÃO incide automaticamente**<br>1. Comissão = 1% sobre price_total (bruto)<br>2. Impostos e taxa cartão são **adicionais**, não descontam da base<br>3. Esse desenho intencional: a comissão 1% é sobre o faturamento bruto |

**Observação importante:** Esse desenho pode ter sido intencional para as categorias de "extras" (taxas de equipamento, etc.), onde a comissão sobre o valor bruto é o esperado. Porém, se a intenção fosse que a taxa de cartão também incidesse, seria necessário mudar para `amount_base_type = "net_amount_deduction"` e ativar `deduct_taxes` e `deduct_card_fee`.

**Exemplo:**
- Venda com categoria extra: R$ 100,00 (price_total)
- Comissão 1%: R$ 1,00 (sobre o bruto)
- Impostos: R$ 16,33 (se houver, incidem sobre o cliente, não sobre a comissão automaticamente)
- Taxa cartão: R$ 2,91 (parte proporcional, também incidente sobre o cliente)
- O orientadora recebe R$ 1,00 sobre os R$ 100,00 brutos

---

### 4. Orientadora - Comissão Progressiva LIO

**Configuração atual** (`crm_commission_data.xml:1-51`):

| Comissão | `amount_base_type` | `deduct_taxes` | `deduct_card_fee` | Como funciona |
|----------|-------------------|----------------|-------------------|---------------|
| Progressiva LIO | `gross_amount` | **Não definida** (padrão False) | **Não definida** (padrão False) | **Taxa de cartão NÃO incide automaticamente**<br>A comissão progressiva (0,25% a 1,75%) incide sobre o `price_total` bruto. O desconto de taxes e taxa de cartão não é aplicado automaticamente na base de cálculo. |

**Como o sistema lida com isso** (`commission_mixin.py:327-331`):
```python
if commission and commission.amount_base_type == "net_amount_deduction":
    subtotal = self._get_deducted_base_amount(commission, subtotal)
```
Como o LIO tem `amount_base_type == "gross_amount"`, o `_get_deducted_base_amount` **não é chamado** automaticamente. A comissão é calculada diretamente sobre o subtotal bruto.

**Se fosse necessário incidir o cartão:**
Would need to change to `net_amount_deduction` and enable the flags.

---

### 4. SDR - 1% Fixo

**Configuração:** Verificar nos dados reais. Provavelmente similar à orientadora 1% (gross_amount) ou definido conforme regras específicas.

---

## Tabela Resumo: Quando o Cartão Incide

| Tipo de Agente | Comissão | `amount_base_type` | `deduct_card_fee` | Cartão incide? |
|---------------|----------|-------------------|-------------------|----------------|
| Médico - Consulta | 60% | `net_amount_deduction` | `True` | **SIM** |
| Médico - Exame | 50% | `net_amount_deduction` | `True` | **SIM** |
| Médico - Cirurgia | 100% | `net_amount_deduction` | `True` | **SIM** |
| Coordenadora | 0,5% | `net_amount_deduction` | `True` | **SIM** (sobre equipe) |
| Orientadora - 1% Extras | 1% | `gross_amount` | `False` (padrão) | **NÃO** (sobre bruto) |
| Orientadora - Progressiva LIO | Progressiva | `gross_amount` | `False` (padrão) | **NÃO** (sobre bruto) |
| SDR - 1% fixo | 1% | *verificar* | *verificar* | *pendente* |

---

## Como Mudar o Comportamento

Se a intenção for que a taxa de cartão incida sobre todas as comissões (como acontece com médicos e coordenadora), basta alterar os registros de comissão:

### Para Orientadora 1% Extras:
```xml
<record id="commission_fixed_1pct_extras" model="commission">
    <field name="name">Comissão Fixa 1% (Taxa Sala / Mat-Med / Cola / Taxa Equipamento)</field>
    <field name="commission_type">fixed</field>
    <field name="fix_qty">1.0</field>
    <field name="amount_base_type">net_amount_deduction</field>  <!-- Mudança aqui -->
    <field name="deduct_taxes" eval="True"/>  <!-- Ativar -->
    <field name="deduct_card_fee" eval="True"/>  <!-- Ativar -->
    <field name="settlement_type">sale_invoice</field>
</record>
```

### Para Progressiva LIO:
```xml
<record id="commission_progressive_lios" model="commission">
    <field name="name">Comissão Progressiva LIOs</field>
    <field name="commission_type">progressive</field>
    <field name="amount_base_type">net_amount_deduction</field>  <!-- Mudança aqui -->
    <!-- Os demais campos permanecem ou são ajustados -->
</record>
```

**Cuidado:** Mudar de `gross_amount` para `net_amount_deduction` afetará o valor final pago às orientadoras, pois a base de cálculo passará a ser menor (price_total - impostos - taxa_cartão em vez de APENAS price_total).

---

## Observação sobre o Campo `tax_deduction_pct`

Existe também o campo legado `tax_deduction_pct` (em `%`) que é usado quando `deduct_taxes` é False. Ele incide sobre o subtotal (não sobre o price_total individual). Porém, quando `deduct_taxes = eval=True`, o sistema usa `_get_line_tax_amount()` que considera a taxa real da linha.

## Referências de Código

- `_get_deducted_base_amount()` (`commission_mixin.py:270-302`): Deduz taxes e card fee da base
- `_get_single_commission_amount()` (`commission_mixin.py:304-331`): Aplica a dedução antes do cálculo quando `amount_base_type == "net_amount_deduction"`
- `_get_card_fee_amount()` (`commission_mixin.py:158-192`): Calcula a parte proporcional da taxa de cartão por linha
- `_get_line_tax_amount()` (`commission_mixin.py:207-248`): Calcula os impostos da linha (seja em cima do preço ou incluído)