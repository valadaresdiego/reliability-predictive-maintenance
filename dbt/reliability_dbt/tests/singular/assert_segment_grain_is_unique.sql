-- Falha se o grao declarado de mart_reliability_by_segment
-- (equipment_type, plant_code, criticality) tiver duplicatas.
--
-- Escrito a mao em vez de dbt_utils.unique_combination_of_columns: o projeto
-- nao instala pacotes dbt de proposito (ver dbt/README.md).
select
    equipment_type,
    plant_code,
    criticality,
    count(*) as n_rows
from {{ ref('mart_reliability_by_segment') }}
group by equipment_type, plant_code, criticality
having count(*) > 1
