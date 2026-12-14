"""Balanceamento do dado: o SQL do universo e as regras que decidem.

A extração roda em scripts/balanceamento.py; aqui fica só a lógica reutilizável: o universo
de inspeções, o mapa rfr_id → subsistema e a regra de classes, a única leitura do balanceamento
que decide alguma coisa. As outras quatro leituras são descritivas e não têm regra.

Regras aplicadas:
  - universo: classe 4, NT, resultado P/F/PRS
  - falha = item F ou P; PRS conta como falha. Taxa = toda falha (QP1)
  - um NT por (vehicle_id, test_date): maior km não nulo, depois maior test_id
  - idade fracionária; 1971-01-01 sem idade; < 1950 e > 40 anos fora; < 2,5 anos sinalizado
  - first_use_date, make, model e fuel_type do veículo vêm da publicação mais recente;
    veículo cuja marca ou modelo muda entre testes é sinalizado, não descartado
  - ao lado, os mesmos atributos como registrados na própria inspeção (`*_momento`), para a
    QP1; as colunas reconciliadas e as saídas descritivas não mudam
  - 2005 fora de toda taxa; jan–mar/2006 com cobertura parcial (ver `inicio` abaixo)
  - componente = subsistema da árvore da Diretiva (test_item_id ≥ 20000)

Marcador provisório, não regra: veículo cuja data de primeiro uso, já
reconciliada, cai depois de algum dos seus testes fica sem idade em **todos** os testes (a data
está errada para o veículo, não só para a linha). É apenas o que o retrato descritivo usa enquanto o tratamento dessa
data não é decidido.
"""
from __future__ import annotations

import pandas as pd

# Leitura 1 do balanceamento.
LIMIAR_PREVALENCIA = 0.01  # abaixo: proibido reamostrar
LIMIAR_EVENTOS = 200  # abaixo: sai do modelo por caso (mínimo para medir calibração, Van Calster 2019)

# A leitura 1 é pré-registrada "em 2019+": o primeiro ano inteiro da árvore da Diretiva,
# que vale desde 20/05/2018.
INICIO_DIRETIVA = "2019-01-01"
PRIMEIRO_ID_DIRETIVA = 20000

# A informatização do MOT só terminou em 01/04/2006. Na amostra de janeiros, jan/2006
# entra com rótulo de cobertura parcial (~80 %); no ano inteiro, jan–mar/2006 ficam fora.
INICIO_POR_AMOSTRA = {"janeiros": "2006-01-01", "completo": "2006-04-01"}

# Faixas de volume do modelo (leitura 2): por posição no ranking de inspeções.
FAIXAS_DE_VOLUME = ((20, "1–20"), (100, "21–100"), (500, "101–500"))
FAIXA_RESTO = "501+"


def sql_inspecoes(results: str, inicio: str, primeiro_uso: str = "reconciliado") -> str:
    """Universo de inspeções: uma linha por NT válido, com atributos reconciliados e idade.

    `results` é qualquer expressão de tabela do DuckDB (ex.: read_parquet('...')); precisa da
    coluna `year`, que identifica a publicação. `inicio` é a primeira data de teste aceita.
    Veículo sem vehicle_id não colapsa com os outros nem é reconciliado.
    `make_momento`, `model_momento`, `fuel_type_momento` e `first_use_date_momento` são os valores da
    própria linha (a inspeção que sobrou do dedup), sem reconciliar.

    `primeiro_uso="momento"` (QP1): a data de primeiro uso (e daí a
    idade, `data_futura`, o regime anual e os filtros de 1950 e de 40 anos) é a da própria inspeção, não a da
    publicação mais recente; a coluna `first_use_date` passa a ser essa. `"reconciliado"` (padrão): publicação mais recente.
    """
    if primeiro_uso not in ("reconciliado", "momento"):
        raise ValueError(f"primeiro_uso: {primeiro_uso!r}")
    fud = "first_use_date" if primeiro_uso == "momento" else "first_value(first_use_date) OVER w"
    return f"""
    WITH base AS (
        SELECT test_id, vehicle_id, test_date, test_result, test_mileage, year,
               make, model, fuel_type, first_use_date
        FROM {results}
        WHERE test_class_id = '4' AND test_type = 'NT' AND test_result IN ('P', 'F', 'PRS')
          AND test_date >= DATE '{inicio}'
    ), dedup AS (
        SELECT * FROM base
        QUALIFY row_number() OVER (
            PARTITION BY coalesce(vehicle_id, -test_id), test_date
            ORDER BY test_mileage DESC NULLS LAST, test_id DESC) = 1
    ), rec AS (
        SELECT test_id, vehicle_id, test_date, test_result, test_mileage, year,
               make AS make_momento, model AS model_momento, fuel_type AS fuel_type_momento,
               first_use_date AS first_use_date_momento,
               first_value(make) OVER w AS make,
               first_value(model) OVER w AS model,
               first_value(fuel_type) OVER w AS fuel_type,
               {fud} AS first_use_date,
               count(DISTINCT make || '|' || model) OVER (PARTITION BY coalesce(vehicle_id, -test_id)) > 1
                   AS atributo_divergente,
               min(test_date) OVER (PARTITION BY coalesce(vehicle_id, -test_id)) AS primeiro_teste
        FROM dedup
        WINDOW w AS (PARTITION BY coalesce(vehicle_id, -test_id) ORDER BY year DESC, test_date DESC, test_id DESC
                     ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
    ), idade AS (
        SELECT * EXCLUDE (primeiro_teste),
               coalesce(first_use_date > primeiro_teste, false) AS data_futura,
               CASE WHEN first_use_date IS NULL OR first_use_date = DATE '1971-01-01'
                         OR first_use_date > primeiro_teste THEN NULL
                    ELSE date_diff('day', first_use_date, test_date) / 365.25 END AS idade
        FROM rec
        WHERE first_use_date IS NULL OR first_use_date >= DATE '1950-01-01'
    )
    SELECT *,
           test_result IN ('F', 'PRS') AS reprovou,
           idade IS NOT NULL AND idade < 2.5 AS regime_anual
    FROM idade
    WHERE idade IS NULL OR idade <= 40
    """


def sql_subsistemas(item_group: str, item_detail: str) -> str:
    """rfr_id → subsistema (segundo nível da árvore), só na árvore da Diretiva.

    Defeito pendurado direto numa seção fica com a própria seção, como em
    scripts/component_transitions.py (nível n2 = coalesce(n2, n1)).
    """
    return f"""
    WITH RECURSIVE tr AS (
        SELECT test_item_id, parent_id, item_name, 0 AS lvl,
               test_item_id AS n1_id, item_name AS n1, NULL::BIGINT AS n2_id, NULL::VARCHAR AS n2
        FROM {item_group} WHERE test_class_id = 4 AND test_item_id = 0
        UNION ALL
        SELECT g.test_item_id, g.parent_id, g.item_name, tr.lvl + 1,
               CASE WHEN tr.lvl = 0 THEN g.test_item_id ELSE tr.n1_id END,
               CASE WHEN tr.lvl = 0 THEN g.item_name    ELSE tr.n1    END,
               CASE WHEN tr.lvl = 1 THEN g.test_item_id ELSE tr.n2_id END,
               CASE WHEN tr.lvl = 1 THEN g.item_name    ELSE tr.n2    END
        FROM {item_group} g JOIN tr ON g.parent_id = tr.test_item_id
        WHERE g.test_class_id = 4 AND g.test_item_id <> 0)
    SELECT d.rfr_id,
           coalesce(tr.n2_id, tr.n1_id) AS subsistema_id,
           coalesce(tr.n2, tr.n1) AS subsistema,
           tr.n1 AS secao
    FROM {item_detail} d JOIN tr ON d.test_item_id = tr.test_item_id
    WHERE d.test_class_id = 4 AND d.test_item_id >= {PRIMEIRO_ID_DIRETIVA} AND tr.lvl >= 1
    """


def classificar_classes(df: pd.DataFrame) -> pd.DataFrame:
    """Aplica o critério da leitura 1 do balanceamento a uma tabela por subsistema.

    Espera as colunas `inspecoes` (as do período em que o subsistema existe) e `falhas`;
    devolve com `prevalencia`, as duas marcas e a decisão em palavras.
    """
    out = df.copy()
    out["prevalencia"] = out["falhas"] / out["inspecoes"]
    out["reamostragem_proibida"] = out["prevalencia"] < LIMIAR_PREVALENCIA
    out["fora_do_modelo_por_caso"] = out["falhas"] < LIMIAR_EVENTOS

    def decisao(r) -> str:
        if r.fora_do_modelo_por_caso:
            return "só na tabela, com encolhimento"
        if r.reamostragem_proibida:
            return "no modelo, sem reamostrar"
        return "no modelo, sem tratamento"

    out["decisao"] = out.apply(decisao, axis=1)
    return out


def faixa_de_volume(posicao: int) -> str:
    """Faixa do modelo pela posição (1 = o de maior volume) no ranking de inspeções."""
    for limite, nome in FAIXAS_DE_VOLUME:
        if posicao <= limite:
            return nome
    return FAIXA_RESTO
