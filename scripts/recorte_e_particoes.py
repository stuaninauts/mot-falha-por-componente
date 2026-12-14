#!/usr/bin/env python3
"""
O que o corte top-500 tira, e quantas falhas cada subsistema tem em cada partição da QP1.

Três leituras sobre o universo da QP1:

1. **Corte top-500**: quanto das inspeções e das falhas fica nos 500 maiores
   make × model - no total e por subsistema, para ver se algum subsistema raro perde os poucos positivos que tem.
2. **Positivos e negativos por partição** (verificação pós-sorteio do critério da QP1): falhas e
   inspeções sem falha de cada subsistema no treino (até 2020, baldes 0–79), na calibração (2021–2022, baldes 0–79) e no
   teste (2023–2025, baldes 80–99). Abaixo de 200 falhas no teste, o subsistema fica marcado "sem avaliação confiável".
3. **Faixas de volume** (as de tcc.balanceamento): inspeções e reprovações por faixa em cada partição.

Unidade: a **inspeção** do universo de inspeções (`sql_inspecoes`), não o intervalo do painel - cada intervalo termina numa
inspeção, e o NT de reteste que o painel absorve é ~0,5 % delas. Subsistema: só a árvore da Diretiva (itens ≥ 20000,
a partir de 20/05/2018); antes disso depende da continuidade da tradução de 2018. Nenhuma métrica de modelo: só contagens.

Uso:   uv run python scripts/recorte_e_particoes.py
Saída: reports/recorte_e_particoes/{subsistemas.csv, faixas.csv, resumo.json}
"""
from __future__ import annotations

import argparse
import json
import resource
import sys
import time
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tcc.balanceamento import (  # noqa: E402
    FAIXA_RESTO, FAIXAS_DE_VOLUME, INICIO_POR_AMOSTRA, LIMIAR_EVENTOS, sql_inspecoes, sql_subsistemas)
from tcc.proveniencia import metadados  # noqa: E402
from tcc.validacao import BALDES_TESTE, CALIBRACAO, TESTE, TREINO_ATE, sql_balde  # noqa: E402

INTERIM = ROOT / "data" / "interim" / "mot"
RAW = ROOT / "data" / "raw" / "mot"
OUT = ROOT / "reports" / "recorte_e_particoes"
TMP = ROOT / "data" / "processed" / "recorte_e_particoes"
TOP = 500


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--memoria", default="10GB")
    ap.add_argument("--anos", type=int, nargs="*", help="só para depurar: partições year=<ano> a ler (padrão: todas)")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    TMP.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    anos = a.anos or ["*"]
    lista = lambda k: "[" + ", ".join(f"'{p}'" for ano in anos  # noqa: E731
                                      for p in sorted((INTERIM / k).glob(f"year={ano}/month=*/part-0.parquet"))) + "]"
    con = duckdb.connect()
    con.execute(f"SET threads={a.threads}; SET memory_limit='{a.memoria}'; SET preserve_insertion_order=false; "
                f"SET temp_directory='{TMP / 'duckdb_tmp'}';")
    con.execute(f"CREATE TABLE insp0 AS {sql_inspecoes(f'read_parquet({lista('results')}, hive_partitioning=true)', INICIO_POR_AMOSTRA['completo'])}")

    # ranking make × model como o de scripts/balanceamento.py, com desempate por nome para ser determinístico
    faixa_sql = " ".join(f"WHEN posicao <= {lim} THEN '{nome}'" for lim, nome in FAIXAS_DE_VOLUME)
    con.execute(f"""
    CREATE TABLE ranking AS
    SELECT make, model, inspecoes, posicao, CASE {faixa_sql} ELSE '{FAIXA_RESTO}' END AS faixa
    FROM (SELECT *, row_number() OVER (ORDER BY inspecoes DESC, make, model) AS posicao
          FROM (SELECT make, model, count(*) AS inspecoes FROM insp0 GROUP BY make, model))""")

    teste = ", ".join(map(str, BALDES_TESTE))
    con.execute(f"""
    CREATE TABLE insp AS
    SELECT i.test_id, i.test_date, i.reprovou, r.faixa, r.posicao <= {TOP} AS top500,
           CASE WHEN year(i.test_date) <= {TREINO_ATE} AND NOT i.teste THEN 'treino'
                WHEN year(i.test_date) BETWEEN {CALIBRACAO[0]} AND {CALIBRACAO[1]} AND NOT i.teste THEN 'calibracao'
                WHEN year(i.test_date) BETWEEN {TESTE[0]} AND {TESTE[1]} AND i.teste THEN 'teste'
                ELSE 'fora' END AS particao
    FROM (SELECT *, {sql_balde('vehicle_id')} IN ({teste}) AS teste FROM insp0 WHERE vehicle_id IS NOT NULL) i
    JOIN ranking r USING (make, model)""")
    con.execute("DROP TABLE insp0")

    con.execute(f"""CREATE TABLE sub AS {sql_subsistemas(
        f"read_csv('{RAW / 'item_group.csv'}')", f"read_csv('{RAW / 'item_detail.csv'}')")}""")
    con.execute(f"""
    CREATE TABLE falha_sub AS
    SELECT DISTINCT i.test_id, s.subsistema_id
    FROM read_parquet({lista('items')}, hive_partitioning=true) i
    JOIN sub s USING (rfr_id)
    WHERE i.rfr_type_code IN ('F', 'P')""")
    # o denominador de cada subsistema começa quando a árvore da Diretiva começa (20/05/2018)
    con.execute("""
    CREATE TABLE insp_dir AS SELECT * FROM insp WHERE test_date >= DATE '2018-05-20';
    CREATE TABLE f AS SELECT f.subsistema_id, n.particao, n.top500, n.faixa
                      FROM falha_sub f JOIN insp_dir n USING (test_id);
    """)
    den = {r[0]: r[1] for r in con.sql("SELECT particao, count(*) FROM insp_dir GROUP BY 1").fetchall()}
    den_top = {r[0]: r[1] for r in con.sql("SELECT particao, count(*) FROM insp_dir WHERE top500 GROUP BY 1").fetchall()}

    cols = []
    for p in ["treino", "calibracao", "teste"]:
        cols += [f"count(*) FILTER (particao = '{p}') AS pos_{p}",
                 f"{den.get(p, 0)} - count(*) FILTER (particao = '{p}') AS neg_{p}",
                 f"count(*) FILTER (particao = '{p}' AND top500) AS pos_{p}_top500"]
    sub = con.sql(f"""
    SELECT s.subsistema_id, s.subsistema, s.secao, count(*) AS falhas, count(*) FILTER (top500) AS falhas_top500,
           {', '.join(cols)}
    FROM f JOIN (SELECT DISTINCT subsistema_id, subsistema, secao FROM sub) s USING (subsistema_id)
    GROUP BY ALL ORDER BY falhas DESC""").df()
    sub["parcela_mantida_top500"] = sub["falhas_top500"] / sub["falhas"]
    sub["sem_avaliacao_confiavel"] = sub["pos_teste"] < LIMIAR_EVENTOS
    sub["sem_avaliacao_confiavel_top500"] = sub["pos_teste_top500"] < LIMIAR_EVENTOS
    sub["parcela_acumulada_falhas"] = sub["falhas"].cumsum() / sub["falhas"].sum()
    sub.to_csv(OUT / "subsistemas.csv", index=False)
    rotulo = lambda m: (sub.loc[m, "subsistema_id"].astype(str) + " " + sub.loc[m, "subsistema"]).tolist()  # noqa: E731

    faixas = con.sql("""
    SELECT faixa, particao, count(*) AS inspecoes, count(*) FILTER (reprovou) AS reprovacoes,
           avg(reprovou::INT) AS taxa
    FROM insp GROUP BY ALL ORDER BY faixa, particao""").df()
    faixas.to_csv(OUT / "faixas.csv", index=False)

    tot = con.sql(f"""SELECT count(*), count(*) FILTER (top500), count(*) FILTER (reprovou),
                             count(*) FILTER (reprovou AND top500) FROM insp""").fetchone()
    resumo = {
        "inspecoes": tot[0], "parcela_inspecoes_top500": round(tot[1] / tot[0], 4),
        "reprovacoes": tot[2], "parcela_reprovacoes_top500": round(tot[3] / tot[2], 4),
        "modelos_make_x_model": con.sql("SELECT count(*) FROM ranking").fetchone()[0],
        "subsistemas": len(sub),
        "parcela_falhas_20_maiores_subsistemas": round(float(sub["parcela_acumulada_falhas"].iloc[19]), 4),
        "subsistemas_sem_avaliacao_confiavel": rotulo(sub["sem_avaliacao_confiavel"]),
        "subsistemas_sem_avaliacao_confiavel_top500": rotulo(sub["sem_avaliacao_confiavel_top500"]),
        "subsistemas_sem_falha_no_treino": rotulo(sub["pos_treino"] == 0),
        "inspecoes_era_diretiva_por_particao": den, "inspecoes_era_diretiva_por_particao_top500": den_top,
        "limiar_falhas_no_teste": LIMIAR_EVENTOS, "anos_lidos": a.anos or "todos",
        "segundos": round(time.time() - t0, 1),
        "pico_rss_gib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20, 2),
        **metadados(__file__),
    }
    (OUT / "resumo.json").write_text(json.dumps(resumo, indent=2, ensure_ascii=False, default=str))
    print(json.dumps(resumo, indent=2, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
