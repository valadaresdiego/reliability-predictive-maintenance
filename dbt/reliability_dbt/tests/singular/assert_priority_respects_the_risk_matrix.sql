-- A prioridade nunca pode ser mais branda para um ativo mais critico com o
-- mesmo risco.
--
-- Nao e redundante com o accepted_values de priority_tier: aquele garante que
-- o valor esta no dominio, este garante que a MATRIZ e monotonica. Um erro de
-- digitacao em uma celula da macro (trocar P2 por P3 em `high`) passaria pelo
-- accepted_values sem reclamar e produziria uma fila que despriorriza
-- justamente os ativos mais caros de perder -- o oposto do proposito do mart.
--
-- Compara pares de ativos na mesma faixa de risco: o de criticidade maior
-- precisa ter tier igual ou mais urgente (P1 < P2 < P4, ordem lexicografica
-- coincide com a ordem de urgencia).

with ranked_criticality as (
    select
        asset_id,
        risk_band,
        priority_tier,
        case criticality when 'high' then 3 when 'medium' then 2 else 1 end as criticality_rank
    from {{ ref('mart_asset_health') }}
)

select
    mais_critico.asset_id as asset_id_mais_critico,
    menos_critico.asset_id as asset_id_menos_critico,
    mais_critico.risk_band,
    mais_critico.priority_tier as tier_mais_critico,
    menos_critico.priority_tier as tier_menos_critico
from ranked_criticality mais_critico
join ranked_criticality menos_critico
    on mais_critico.risk_band = menos_critico.risk_band
    and mais_critico.criticality_rank > menos_critico.criticality_rank
where mais_critico.priority_tier > menos_critico.priority_tier
