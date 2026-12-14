#!/usr/bin/env python3
"""
Balanceamento do dado: as cinco leituras, em tabelas para o notebook.

Uso:   uv run python scripts/balanceamento.py --amostra janeiros   # month=01 de cada ano
       uv run python scripts/balanceamento.py --amostra completo   # todos os meses em Parquet
Saída: reports/balanceamento/<amostra>/*.csv e universo.json (contagens, meses por ano, proveniência).
Leitura: estas tabelas são a saída descritiva do dado.

Tabelas:
  classes.csv        (1) por subsistema, árvore da Diretiva, 2019+: inspeções desde que o subsistema
                         aparece no dado (coluna `desde`), falhas, prevalência, decisão
  classes_ano.csv    (1) o mesmo por ano, com zero nos anos sem falha, para ver se a decisão é estável
  modelos.csv        (2) inspeções por make × model, ranking, parcela acumulada, faixa de volume
  idades.csv         (3) por idade inteira: inspeções e reprovações, todos os anos
  idades_sub.csv     (3) por subsistema × idade inteira: inspeções e falhas, árvore da Diretiva
  veiculos.csv       (4) quantos veículos têm 1, 2, … inspeções na amostra
  tempo.csv          (5) por ano: inspeções, reprovação, idade média, regime anual
  tempo_fuel.csv     (5) por ano × combustível: parcela das inspeções
  tempo_mes.csv      (5) por ano × mês: reprovação (só faz sentido com --amostra completo)

Universo e atributos: ver o docstring de src/tcc/balanceamento.py.
Suposição declarada: modelo = strings brutas make × model, porque a normalização está
aberta. A concentração sai subestimada, porque o mesmo carro aparece fragmentado em variantes.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tcc.balanceamento import (  # noqa: E402
    INICIO_DIRETIVA,
    INICIO_POR_AMOSTRA,
    classificar_classes,
    faixa_de_volume,
    sql_inspecoes,
    sql_subsistemas,
)
from tcc.proveniencia import metadados  # noqa: E402

INTERIM = ROOT / "data" / "interim" / "mot"
RAW = ROOT / "data" / "raw" / "mot"


def particoes(kind: str, amostra: str) -> list[str]:
    padrao = "year=*/month=01/part-0.parquet" if amostra == "janeiros" else "year=*/month=*/part-0.parquet"
    return sorted(str(p) for p in (INTERIM / kind).glob(padrao))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--amostra", choices=["janeiros", "completo"], required=True)
    ap.add_argument("--threads", type=int, default=8)
    a = ap.parse_args()

    out = ROOT / "reports" / "balanceamento" / a.amostra
    out.mkdir(parents=True, exist_ok=True)
    res, itm = particoes("results", a.amostra), particoes("items", a.amostra)
    if not res:
        print(f"nenhuma partição em {INTERIM}/results para --amostra {a.amostra}", file=sys.stderr)
        return 1

    t0 = time.time()
    con = duckdb.connect()
    con.execute(f"SET threads={a.threads}; SET memory_limit='20GB'; SET preserve_insertion_order=false;")
    lista = lambda ps: "[" + ", ".join(f"'{p}'" for p in ps) + "]"  # noqa: E731
    fonte = f"read_parquet({lista(res)}, hive_partitioning=true)"
    con.execute(f"CREATE TABLE insp AS {sql_inspecoes(fonte, INICIO_POR_AMOSTRA[a.amostra])}")
    con.execute(f"""CREATE TABLE sub AS {sql_subsistemas(
        f"read_csv('{RAW / 'item_group.csv'}')", f"read_csv('{RAW / 'item_detail.csv'}')")}""")
    # itens do universo na era da Diretiva, mapeados ao subsistema (qualquer tipo: A, M, F, P)
    con.execute(f"CREATE TABLE insp_dir AS SELECT * FROM insp WHERE test_date >= DATE '{INICIO_DIRETIVA}'")
    con.execute(f"""
    CREATE TABLE itm_sub AS
    SELECT i.test_id, i.rfr_type_code, s.subsistema_id, n.test_date, n.year
    FROM read_parquet({lista(itm)}, hive_partitioning=true) i
    JOIN sub s USING (rfr_id)
    JOIN insp_dir n ON n.test_id = i.test_id
    """)
    # falha por (inspeção, subsistema); `desde` = primeira data em que algum código do subsistema aparece,
    # porque há subsistemas criados depois de 2019 (ex.: 22004/22005, só em 2025) e o denominador tem de
    # começar com eles
    con.execute("""
    CREATE TABLE falha_sub AS
    SELECT DISTINCT test_id, subsistema_id FROM itm_sub WHERE rfr_type_code IN ('F', 'P');
    CREATE TABLE desde AS SELECT subsistema_id, min(test_date) AS desde FROM itm_sub GROUP BY 1;
    CREATE TABLE por_dia AS SELECT test_date, year, count(*) AS n FROM insp_dir GROUP BY 1, 2;
    """)
    nomes = "(SELECT DISTINCT subsistema_id, subsistema, secao FROM sub)"

    # (1) classes
    classes = con.sql(f"""
        WITH den AS (SELECT d.subsistema_id, d.desde, sum(p.n) AS inspecoes
                     FROM desde d JOIN por_dia p ON p.test_date >= d.desde GROUP BY 1, 2),
             num AS (SELECT subsistema_id, count(*) AS falhas FROM falha_sub GROUP BY 1)
        SELECT n.subsistema_id, n.subsistema, n.secao, den.desde, den.inspecoes, coalesce(num.falhas, 0) AS falhas
        FROM {nomes} n JOIN den USING (subsistema_id) LEFT JOIN num USING (subsistema_id)""").df()
    classes = classificar_classes(classes[classes["falhas"] > 0]).sort_values("prevalencia", ascending=False)
    classes.to_csv(out / "classes.csv", index=False)
    con.sql("""
        WITH anos AS (SELECT year, sum(n) AS inspecoes, min(test_date) AS ini FROM por_dia GROUP BY 1),
             num AS (SELECT f.subsistema_id, n.year, count(*) AS falhas
                     FROM falha_sub f JOIN insp_dir n USING (test_id) GROUP BY 1, 2)
        SELECT a.year, d.subsistema_id, a.inspecoes, coalesce(num.falhas, 0) AS falhas
        FROM desde d JOIN anos a ON a.year >= year(d.desde)
        LEFT JOIN num ON num.subsistema_id = d.subsistema_id AND num.year = a.year
        ORDER BY 1, 2""").df().to_csv(out / "classes_ano.csv", index=False)

    # (2) modelos
    mod = con.sql("""
        SELECT make, model, count(*) AS inspecoes FROM insp GROUP BY ALL ORDER BY inspecoes DESC""").df()
    mod["posicao"] = range(1, len(mod) + 1)
    mod["parcela"] = mod["inspecoes"] / mod["inspecoes"].sum()
    mod["parcela_acumulada"] = mod["parcela"].cumsum()
    mod["faixa"] = mod["posicao"].map(faixa_de_volume)
    mod.to_csv(out / "modelos.csv", index=False)

    # (3) idades
    con.sql("""
        SELECT floor(idade)::INT AS idade, count(*) AS inspecoes, sum(reprovou::INT) AS reprovacoes
        FROM insp WHERE idade IS NOT NULL GROUP BY 1 ORDER BY 1""").df().to_csv(out / "idades.csv", index=False)
    con.sql("""
        WITH d AS (SELECT floor(idade)::INT AS idade, count(*) AS inspecoes
                   FROM insp_dir WHERE idade IS NOT NULL GROUP BY 1)
        SELECT f.subsistema_id, floor(n.idade)::INT AS idade, d.inspecoes, count(*) AS falhas
        FROM falha_sub f JOIN insp_dir n USING (test_id) JOIN d ON d.idade = floor(n.idade)::INT
        WHERE n.idade IS NOT NULL GROUP BY ALL ORDER BY 1, 2""").df().to_csv(out / "idades_sub.csv", index=False)

    # (4) veículos
    con.sql("""
        WITH v AS (SELECT vehicle_id, count(*) AS n FROM insp WHERE vehicle_id IS NOT NULL GROUP BY 1)
        SELECT n AS inspecoes_por_veiculo, count(*) AS veiculos, sum(n) AS inspecoes
        FROM v GROUP BY 1 ORDER BY 1""").df().to_csv(out / "veiculos.csv", index=False)

    # (5) tempo
    con.sql("""
        SELECT year AS ano, count(*) AS inspecoes, avg(reprovou::INT) AS reprovacao,
               avg(idade) AS idade_media, avg(regime_anual::INT) AS parcela_regime_anual
        FROM insp GROUP BY 1 ORDER BY 1""").df().to_csv(out / "tempo.csv", index=False)
    con.sql("""
        SELECT year AS ano, coalesce(fuel_type, '(nulo)') AS combustivel,
               count(*) / sum(count(*)) OVER (PARTITION BY year) AS parcela
        FROM insp GROUP BY 1, 2 ORDER BY 1, 3 DESC""").df().to_csv(out / "tempo_fuel.csv", index=False)
    con.sql("""
        SELECT year AS ano, month(test_date) AS mes, count(*) AS inspecoes, avg(reprovou::INT) AS reprovacao
        FROM insp GROUP BY 1, 2 ORDER BY 1, 2""").df().to_csv(out / "tempo_mes.csv", index=False)

    meses = {}
    for p in res:
        partes = dict(s.split("=") for s in Path(p).parent.parts[-2:])
        meses.setdefault(partes["year"], []).append(partes["month"])
    resumo = {
        "amostra": a.amostra,
        "inspecoes": con.sql("SELECT count(*) FROM insp").fetchone()[0],
        "inspecoes_era_diretiva": con.sql("SELECT count(*) FROM insp_dir").fetchone()[0],
        "sem_idade": con.sql("SELECT count(*) FROM insp WHERE idade IS NULL").fetchone()[0],
        "sem_idade_por_data_futura": con.sql("SELECT count(*) FROM insp WHERE data_futura").fetchone()[0],
        # taxa por ano, para comparar com os limiares de 0,05 % e 0,5 %
        "data_futura_por_ano": {a: {"inspecoes": n, "taxa": round(tx, 6)} for a, n, tx in con.sql(
            "SELECT year::VARCHAR, sum(data_futura::INT), avg(data_futura::INT) FROM insp GROUP BY 1 "
            "HAVING sum(data_futura::INT) > 0 ORDER BY 1").fetchall()},
        "veiculos_com_atributo_divergente": con.sql(
            "SELECT count(DISTINCT vehicle_id) FROM insp WHERE atributo_divergente").fetchone()[0],
        "inicio": INICIO_POR_AMOSTRA[a.amostra],
        "subsistemas_com_falha": int(len(classes)),
        "meses_por_ano": meses,
        "segundos": round(time.time() - t0, 1),
        **metadados(__file__),
    }
    (out / "universo.json").write_text(json.dumps(resumo, indent=2, ensure_ascii=False))
    print(json.dumps({k: v for k, v in resumo.items() if k != "meses_por_ano"}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
