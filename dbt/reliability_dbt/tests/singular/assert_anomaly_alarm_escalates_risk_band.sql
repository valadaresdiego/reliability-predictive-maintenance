-- Um alarme de anomalia ativo nunca pode deixar o ativo na faixa 'baixo'.
--
-- Esta e a regra que faz os dois modelos da Fase 3 valerem mais juntos do que
-- separados, e e a mais facil de perder em uma refatoracao da macro
-- `rul_risk_band`: o RUL previsto continuaria correto, a faixa continuaria
-- dentro do dominio valido, e nada quebraria -- so que o ativo em que o
-- detector e o regressor DISCORDAM, exatamente o que merece inspecao, voltaria
-- a ser classificado como saudavel e sumiria do topo da fila.

select
    asset_id,
    predicted_rul,
    anomaly_alarm,
    risk_band
from {{ ref('mart_asset_health') }}
where anomaly_alarm
  and risk_band = 'baixo'
