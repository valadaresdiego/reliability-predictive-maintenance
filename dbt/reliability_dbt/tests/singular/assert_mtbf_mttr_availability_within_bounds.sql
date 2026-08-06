-- Falha se mtbf_days/mttr_hours forem negativos ou availability_pct estiver
-- fora de [0, 100], em qualquer um dos 3 marts de confiabilidade.
select 'mart_reliability_by_asset' as source_mart, asset_id::text as key, mtbf_days, mttr_hours, availability_pct
from {{ ref('mart_reliability_by_asset') }}
where mtbf_days < 0 or mttr_hours < 0 or availability_pct < 0 or availability_pct > 100

union all

select
    'mart_reliability_by_segment' as source_mart,
    equipment_type || '|' || plant_code || '|' || criticality as key,
    mtbf_days,
    mttr_hours,
    availability_pct
from {{ ref('mart_reliability_by_segment') }}
where mtbf_days < 0 or mttr_hours < 0 or availability_pct < 0 or availability_pct > 100

union all

select
    'mart_reliability_monthly' as source_mart,
    asset_id || '|' || year_month::text as key,
    null::numeric as mtbf_days,
    null::numeric as mttr_hours,
    availability_pct
from {{ ref('mart_reliability_monthly') }}
where availability_pct < 0 or availability_pct > 100
