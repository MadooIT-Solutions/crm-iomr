# Fluxo de Fechamento das Comissões e Regras Atuais

## Visão Geral

Este documento descreve o fluxo de fechamento das comissões e as regras atuais para cada tipo de agente no sistema CRM: **Orientadoras, SDR, Coordenadora e Médicos**. As informações são baseadas na *Política de Comissionamento 2026, Sua Performance, Nosso Sucesso* e na implementação no modelo `crm_commission_models.py`.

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

---

## 2. Regras Atuais por Tipo de Agente

### 2.1. Orientadoras

| Aspecto | Regra |
|--------|-------|
| **Tipo no sistema** | `type_partner = "orientadora"` |
| **Escopo de meta** | Meta individual por pessoa (`target_scope = "salesperson"`) |
| **Meta trimestral** | Soma das 3 metas mensais da mesma pessoa (PDF pág. 10) |
| **Taxa de comissão** | Política 2026 com faixas progressivas (definidas em `commission.policy`) |
| **Comissão sobre extras** | 1% fixo sobre categorias definidas (TAXA DE SALA, MAT/MED, COLA ORGANICA, TAXA DE EQUIPAMENTO) — regras criadas via `commission.agent.rule` |
| **IS-CRM bonus/penalty** | +0,25% se IS-CRM ≥ 95%; −0,25% se IS-CRM < 95% |
| **Mínima margin** | 35% (campo `min_margin`) |
| **Máximo desconto** | 5% (campo `max_discount`) |
| **Fechamento** | Trimestral; estado depende de achieved vs target e IS-CRM do mês |
| **Exemplo de taxa** | PDF pág. 7: vendas compartilhadas rateiam igualmente entre participantes (ex.: comissão 1% dividida entre 4 pessoas = 0,25% cada) |

### 2.2. SDR

| Aspecto | Regra |
|--------|-------|
| **Tipo no sistema** | `type_partner = "sdr"` |
| **Escopo de meta** | Meta individual por pessoa (`target_scope = "salesperson"`) |
| **Meta trimestral** | Igual às orientadoras: soma das 3 metas mensais |
| **Taxa de comissão** | "SDR 1% fixo" — comissão fixa de 1% sobre vendas (regra em `commission.agent.rule`, categorias gerais, não restrita a LIO) |
| **IS-CRM bonus/penalty** | +0,25% se IS-CRM ≥ 95%; −0,25% se IS-CRM < 95% (mesma regra das orientadoras) |
| **Mínima margin** | 35% |
| **Máximo desconto** | 5% |
| **Fechamento** | Mesmo fluxo das orientadoras — trimestral, estados `eligible`/`recovered`/`lost`/`incomplete` |
| **Observação** | SDRs vinculados a orientadoras podem ter suas vendas contabilizadas nas metas da orientadora (via `sdr_agent_ids`), mas também têm próprias metas e comissões |

### 2.3. Coordenadora

| Aspecto | Regra |
|--------|-------|
| **Tipo no sistema** | `type_partner = "coordenadora"` |
| **Participação no bônus trimestral** | Participa do prêmio especial se a **equipe** bater a meta total trimestral (PDF pág. 11) |
| **Como é calculado** | Método `_sync_coordinator_bonus()` verifica se todas as orientadoras da equipe atingiram a meta; se sim, cria bônus para a coordenadora |
| **Meta própria** | A coordenadora também tem metas mensais individuais como vendedora (`agent_id`), mas o bônus extra é coletivo |
| **IS-CRM** | Igual às demais — afeta a taxa final da comissão individual |
| **Fechamento** | O bônus da coordenadora segue o mesmo fechamento do trimestre; estado depende do `team_total_achieved >= team_total_target` e dos 3 meses presentes |
| **Dependência** | O bônus da coordenadora **depende** da meta da equipe ser cumprida por todas as orientadoras; atualmente há uma divergência onde o sistema exige 4× o valor real da tabela da página 10 (ver análise trimestral.md) |

### 2.4. Médicos

| Aspecto | Regra |
|--------|-------|
| **Tipo no sistema** | Agentes do tipo `doctorint` / `doctorext` (não `orientadora`, `sdr` ou `coordenadora`) |
| **Regras de repasse** | Definidas no arquivo **`Regras de Repasse dos Médicos Sócios.xlsx`** — variam por categoria de produto: |
| | • **CONSULTA** → 60% sobre receita (taxa 16,33) |
| | • **EXAME** → 50% sobre receita (taxa 11,73) |
| | • **CIRURGIA** → 100% sobre honorário (taxa 11,73) |
| **Base de cálculo** | Sobre o valor líquido que o médico recebe da operadora (ex.: Unimed) — "Baseada no valor líquido que o médico recebe da Unimed" |
| **Não acumulam com comissão de vendeda** | As regras de médico são independentes; não participam do sistema de metas trimestrais de orientadoras/SDR |
| **Integração** | O repasse é aplicado nas linhas de settlement via script `set_doctor_repasse_commission.py`; as categorias de produto mapeiam para os respectivos repasses |
| **Fechamento** | Não segue o fluxo trimestre de CRM; cada venda de médico é fechada individualmente com base nas regras de categoria |

---

## 3. Resumo do Fluxo Completo (Orientadora Exemplo)

```text
1. Meta mensal cadastrada (target_amount) por orientadora
2. Vendas do mês são sincronizadas (commission.sale)
3. Fim do trimestre: _sync_all_quarterly_bonuses() roda automaticamente
4. Cada meta mensal vira um registro em crm.commission.target
5. _finalize_if_closed() fecha o trimestre:
   - Se 3 meses presentes + achieved ≥ target → eligible/recovered
   - Se meses faltantes → incomplete
   - Se abaixo target → lost
6. Se elegível: coordenadora recebe bônus se equipe atingir meta coletiva
7. Fechamento final → settlement lines geradas para pagamento
```

---

## 4. Pontos de Atenção

| # | Problema | Impacto | Observação |
|---|----------|---------|------------|
| 1 | `is_team_eligible` compara contra meta errada (4× o valor real) | Coordenadora quase nunca fica elegível | Documentado na seção 3.1 da análise trimestral.md |
| 2 | Divisão de meta (`split_team_target`) gera metas diferentes da tabela PDF | Pode causar divergência de expectativas | Decisão de negócio — manter metas individuais cadastradas diretamente |
| 3 | Meta trimestral não digitada — é sempre soma das mensais | Requer cuidado ao cadastrar 3 metas mensais iguais ao trimestre desejado |
| 4 | Médicos têm regras próprias (Excel) — não se misturam com orientadora/SDR | Separação completa de fluxos | Regras no arquivo `Regras de Repasse dos Médicos Sócios.xlsx` |
| 5 | Fechamento é irreversível (`is_finalized = True`) | Cuidado ao fechar trimestres ainda em andamento | Não há como reabrir um trimestre já finalizado |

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
| Regras de médico (repasse) | `scripts/set_doctor_repasse_commission.py` |
| Comissão fixa 1% orientadora | `scripts/setup_orientadora_members.py` |