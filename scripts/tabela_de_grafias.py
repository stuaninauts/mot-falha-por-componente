#!/usr/bin/env python3
"""
Tabela fixa de grafias de make × model da QP1.

A regra e as leituras de execução estão no docstring de `tcc.grafias`; este script só a executa sobre o dado. Universo:
`tcc.balanceamento.sql_inspecoes`, ano inteiro desde 01/04/2006, com os atributos **do momento**
(`make_momento`, `model_momento`). Os veículos são lidos em grupos de baldes do carro (o md5 de
`tcc.validacao`), para caber na memória; como um carro está num balde só, as contagens somam exatas entre os grupos.

Etapas:
  1. agregar: por grupo de baldes: o nome de cada veículo em cada ano (o da última inspeção do ano), as transições entre
               anos consecutivos (veículos presentes nos dois) e as inspeções por nome × ano × (balde de teste ou não).
               Também conta os veículos cuja `first_use_date` muda entre inspeções (só medida:
               a data de primeiro uso não entra na chave). Grava em <cache>/grafias/ (Parquet + meta.json).
  2. regras:  make × model e make, pela regra de unificação (≥ 50 %, ≥ 100 veículos, fecho, ciclo); lista os nomes que
               se dividem com o volume no teste e os que só a leitura frouxa do piso de 100 transformaria em regra.

`--so-agregar`: só a etapa 1, sem tocar nas tabelas da configuração base; os agregados servem ao ranking das outras
origens (`scripts/ranking_modelos.py --origem`), que confere se eles refazem os dois top-500 da configuração base.

Uso:   uv run python scripts/tabela_de_grafias.py [--dados /caminho/data/interim/mot] [--cache /caminho/cache]
       uv run python scripts/tabela_de_grafias.py --so-agregar --cache data/processed/qp1_origens
Saída: reports/qp1_base/grafias/: make_model.csv e make.csv (as tabelas fechadas, que `qp1_comparacao.py` aplica),
       regras_make_model.csv, regras_make.csv, divididos.csv, abaixo_do_piso.csv, conflitos.csv, resumo.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import resource
import sys
import time
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tcc import grafias as gf  # noqa: E402
from tcc.balanceamento import INICIO_POR_AMOSTRA, sql_inspecoes  # noqa: E402
from tcc.proveniencia import metadados  # noqa: E402
from tcc.validacao import BALDES, BALDES_TESTE, TESTE, TREINO_ATE, sql_balde  # noqa: E402

SAIDA = ROOT / "reports" / "qp1_base" / "grafias"


def pico_rss_gib() -> float:
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20, 2)


def impressao_da_agregacao() -> str:
    """sha256 do código que produz os agregados (esta etapa e o SQL que ela usa): os agregados só se reaproveitam se ele
    não mudou, mesmo que outro código do commit tenha mudado."""
    import inspect
    from tcc import balanceamento, validacao
    fontes = [inspect.getsource(f) for f in (agregar, balanceamento.sql_inspecoes, gf.sql_nome_por_ano,
                                              gf.sql_transicoes, validacao.sql_balde)]
    return hashlib.sha256("\n".join(fontes).encode()).hexdigest()


def agregar(dados: Path, destino: Path, grupo: int, threads: int, memoria: str) -> dict:
    """Etapa 1: transicoes.parquet, contagens.parquet e meta.json em `destino`."""
    partes = sorted(str(p) for a in range(gf.ANOS[0], gf.ANOS[1] + 1)
                    for p in (dados / "results" / f"year={a}").glob("month=*/*.parquet"))
    if not partes:
        sys.exit(f"nenhuma partição em {dados / 'results'}")
    lista = "[" + ", ".join(repr(p) for p in partes) + "]"
    destino.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute(f"SET threads={threads}; SET memory_limit='{memoria}'; SET preserve_insertion_order=false; "
                f"SET temp_directory='{destino / 'duckdb_tmp'}';")
    con.execute("""CREATE TABLE trans (ano INTEGER, make_de VARCHAR, model_de VARCHAR, make_para VARCHAR,
                                       model_para VARCHAR, veiculos BIGINT)""")
    con.execute("""CREATE TABLE cont (make VARCHAR, model VARCHAR, ano INTEGER, balde_teste BOOLEAN, inspecoes BIGINT,
                                      veiculos BIGINT)""")
    con.execute("CREATE TABLE fud (veiculos BIGINT, veiculos_first_use_divergente BIGINT, "
                "inspecoes_de_veiculos_divergentes BIGINT)")
    teste0 = BALDES_TESTE.start
    grupos = [list(range(i, min(i + grupo, BALDES))) for i in range(0, BALDES, grupo)] + [None]
    log = []
    for g in grupos:
        t0 = time.time()
        filtro = "vehicle_id IS NULL" if g is None else f"{sql_balde('vehicle_id')} IN ({', '.join(map(str, g))})"
        fonte = f"(SELECT * FROM read_parquet({lista}, hive_partitioning=true) WHERE {filtro})"
        con.execute(f"CREATE OR REPLACE TABLE insp AS {sql_inspecoes(fonte, INICIO_POR_AMOSTRA['completo'], primeiro_uso='momento')}")
        if g is not None:
            con.execute(f"CREATE OR REPLACE TABLE npa AS {gf.sql_nome_por_ano('insp')}")
            con.execute(f"INSERT INTO trans {gf.sql_transicoes('npa')}")
            con.execute("DROP TABLE npa")
            con.execute("""INSERT INTO fud
                SELECT count(*), count(*) FILTER (k > 1), coalesce(sum(n) FILTER (k > 1), 0)
                FROM (SELECT vehicle_id, count(DISTINCT first_use_date_momento) AS k, count(*) AS n
                      FROM insp GROUP BY 1)""")
        con.execute(f"""INSERT INTO cont
            SELECT make_momento, model_momento, year(test_date)::INT,
                   coalesce({sql_balde('vehicle_id')} >= {teste0}, false), count(*), count(DISTINCT vehicle_id)
            FROM insp GROUP BY ALL""")
        n = con.sql("SELECT count(*) FROM insp").fetchone()[0]
        con.execute("DROP TABLE insp")
        r = {"baldes": "sem vehicle_id" if g is None else [g[0], g[-1]], "inspecoes": n,
             "segundos": round(time.time() - t0, 1), "pico_rss_gib": pico_rss_gib()}
        log.append(r)
        print(f"agregar {r}", flush=True)
    destino.mkdir(parents=True, exist_ok=True)
    con.execute(f"COPY (SELECT ano, make_de, model_de, make_para, model_para, sum(veiculos)::BIGINT AS veiculos "
                f"FROM trans GROUP BY ALL) TO '{destino / 'transicoes.parquet'}' (FORMAT parquet)")
    con.execute(f"COPY (SELECT make, model, ano, balde_teste, sum(inspecoes)::BIGINT AS inspecoes, "
                f"sum(veiculos)::BIGINT AS veiculos FROM cont GROUP BY ALL) TO '{destino / 'contagens.parquet'}' "
                "(FORMAT parquet)")
    fud = con.sql("SELECT sum(veiculos), sum(veiculos_first_use_divergente), sum(inspecoes_de_veiculos_divergentes) "
                  "FROM fud").fetchone()
    meta = {"partes": len(partes), "inspecoes": sum(r["inspecoes"] for r in log), "passadas": log,
            "first_use_date_do_momento": {"veiculos": int(fud[0]), "veiculos_com_mais_de_uma": int(fud[1]),
                                          "inspecoes_desses_veiculos": int(fud[2])},
            "threads": threads, "memoria": memoria, "impressao_da_agregacao": impressao_da_agregacao(),
            **metadados(__file__)}
    (destino / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    con.close()
    return meta


def volume(cont: pd.DataFrame) -> pd.DataFrame:
    """Inspeções por nome do momento em 2006–2020, em 2023–2025 (todos os baldes) e no teste (baldes 80–99, 2023–2025)."""
    c = cont[cont["ano"].between(*TESTE)]
    a = cont[cont["ano"] <= TREINO_ATE].groupby(["make", "model"], dropna=False)["inspecoes"].sum().rename(
        "inspecoes_2006_2020")
    v = c.groupby(["make", "model"], dropna=False)["inspecoes"].sum().rename("inspecoes_2023_2025")
    t = c[c["balde_teste"]].groupby(["make", "model"], dropna=False)["inspecoes"].sum().rename("inspecoes_teste")
    return pd.concat([a, v, t], axis=1).fillna(0).astype(int).reset_index()


def tabela_de_conflitos(nivel: str, conflitos: list[dict], vol: pd.DataFrame) -> pd.DataFrame:
    """Nomes com regras para grafias finais diferentes em anos diferentes, que ficam como registrados:
    cada regra do nome, o destino, a grafia final pelo fecho e o volume do nome."""
    linhas = pd.DataFrame(conflitos, columns=["de", "ano", "para", "final", "veiculos_nos_dois_anos", "veiculos_passam"])
    if nivel == "make_model" and len(linhas):
        linhas["make"], linhas["model"] = [d[0] for d in linhas["de"]], [d[1] for d in linhas["de"]]
        linhas = linhas.merge(vol, on=["make", "model"], how="left").drop(columns=["make", "model"])
    for c in ("de", "para", "final"):
        linhas[c] = linhas[c].map(lambda x: "|".join(map(str, x)) if isinstance(x, tuple) else x)
    linhas.insert(0, "nivel", nivel)
    return linhas


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--dados", type=Path, default=ROOT / "data" / "interim" / "mot",
                    help="raiz do MOT em Parquet (results/year=*/month=*), só leitura")
    ap.add_argument("--cache", type=Path, default=ROOT / "data" / "processed" / "qp1_base")
    ap.add_argument("--reusar-agregados", action="store_true",
                    help="pula a etapa 1 se <cache>/grafias/meta.json saiu de código commitado e o código da "
                         "agregação não mudou (impressao_da_agregacao)")
    ap.add_argument("--grupo", type=int, default=10, help="baldes do carro por passada")
    ap.add_argument("--threads", type=int, default=12)
    ap.add_argument("--memoria", default="20GB")
    ap.add_argument("--so-agregar", action="store_true",
                    help="só a etapa 1 (os agregados em <cache>/grafias/), sem gravar as tabelas")
    a = ap.parse_args()
    t0 = time.time()
    prov = metadados(__file__)
    destino = a.cache / "grafias"
    meta = None
    if a.reusar_agregados and (destino / "meta.json").exists():
        m = json.loads((destino / "meta.json").read_text())
        if m.get("codigo_nao_commitado") is False and m.get("impressao_da_agregacao") == impressao_da_agregacao():
            meta = m
    if meta is None:
        if prov["codigo_nao_commitado"] is not False:
            sys.exit("há código não commitado em src/ ou scripts/; commite antes de agregar")
        meta = agregar(a.dados, destino, a.grupo, a.threads, a.memoria)
    if a.so_agregar:
        print(f"agregados em {destino} (commit {str(meta['commit'])[:7]}, {meta['inspecoes']} inspeções, "
              f"{time.time() - t0:.0f} s); tabelas não gravadas (--so-agregar)", flush=True)
        return 0
    trans = pd.read_parquet(destino / "transicoes.parquet")
    trans = trans[trans["ano"].between(gf.ANOS[0], gf.ANOS[1] - 1)]  # pares 2006→2007 … 2024→2025
    cont = pd.read_parquet(destino / "contagens.parquet")
    vol = volume(cont)
    SAIDA.mkdir(parents=True, exist_ok=True)

    resumo: dict = {"agregados": {k: meta[k] for k in ("commit", "codigo_nao_commitado", "gerado_em", "inspecoes",
                                                       "first_use_date_do_momento")},
                    "limiares": {"fracao": gf.LIMIAR_FRACAO, "veiculos_que_passam": gf.LIMIAR_VEICULOS},
                    "pares_de_anos": [gf.ANOS[0], gf.ANOS[1] - 1]}
    tabelas = {}
    for nivel in ("make_model", "make"):
        c = gf.classifica(gf.transicoes_por_nivel(trans, nivel))
        mapa, conflitos = gf.regras(c)  # conflito: fica como registrado
        conf = tabela_de_conflitos(nivel, conflitos, vol)
        tabelas[f"conf_{nivel}"] = conf
        fechado = gf.fecho(mapa)  # CicloDeGrafia para o script
        tabelas[nivel] = fechado
        def cols(x, pref):
            return ({f"make_{pref}": x[0], f"model_{pref}": x[1]} if nivel == "make_model" else {f"make_{pref}": x})
        reg = c[c["situacao"] == gf.REGRA]
        pd.DataFrame([{"ano": r.ano, **cols(r.de, "de"), **cols(r.maior_destino, "para"),
                       "veiculos_nos_dois_anos": r.veiculos_nos_dois_anos, "veiculos_passam": r.veiculos_maior_destino,
                       "fracao": round(r.fracao_maior_destino, 4)} for r in reg.itertuples()]
                     ).to_csv(SAIDA / f"regras_{nivel}.csv", index=False)
        if nivel == "make_model":
            tab = pd.DataFrame([{"make": a_[0], "model": a_[1], "make_final": b[0], "model_final": b[1]}
                                for a_, b in sorted(fechado.items())], columns=["make", "model", "make_final", "model_final"])
        else:
            tab = pd.DataFrame([{"make": a_, "make_final": b} for a_, b in sorted(fechado.items())],
                               columns=["make", "make_final"])
        tab.to_csv(SAIDA / f"{nivel}.csv", index=False)
        # nomes que se dividem, com o volume no teste (pelo nome do momento; no nível make, somado sobre os modelos)
        div = c[c["situacao"] == gf.DIVIDIDO].copy()
        if nivel == "make_model":
            div["make"], div["model"] = [d[0] for d in div["de"]], [d[1] for d in div["de"]]
            div = div.merge(vol, on=["make", "model"], how="left")
        else:
            div["make"] = div["de"]
            div = div.merge(vol.groupby("make", as_index=False)[["inspecoes_2023_2025", "inspecoes_teste"]].sum(),
                            on="make", how="left")
        div["tem_regra"] = [d in mapa for d in div["de"]]
        div["maior_destino"] = div["maior_destino"].map(lambda x: "|".join(map(str, x)) if isinstance(x, tuple) else x)
        div = div.fillna({"inspecoes_2023_2025": 0, "inspecoes_teste": 0})
        campos = ["ano", "make"] + (["model"] if nivel == "make_model" else []) + [
            "veiculos_nos_dois_anos", "fracao_fica", "maior_destino", "fracao_maior_destino", "tem_regra",
            "inspecoes_2023_2025", "inspecoes_teste"]
        div = div[campos].sort_values(["inspecoes_teste", "veiculos_nos_dois_anos"], ascending=False)
        div.insert(0, "nivel", nivel)
        tabelas[f"div_{nivel}"] = div
        # leitura frouxa do piso (≥ 100 veículos com A nos dois anos, em vez de ≥ 100 que passam): o que somaria
        ab = c[(c["situacao"] == gf.ABAIXO_DO_PISO) & (c["veiculos_nos_dois_anos"] >= gf.LIMIAR_VEICULOS)].copy()
        ab["de"] = ab["de"].map(lambda x: "|".join(map(str, x)) if isinstance(x, tuple) else x)
        ab["maior_destino"] = ab["maior_destino"].map(lambda x: "|".join(map(str, x)) if isinstance(x, tuple) else x)
        ab.insert(0, "nivel", nivel)
        tabelas[f"ab_{nivel}"] = ab[["nivel", "ano", "de", "maior_destino", "veiculos_nos_dois_anos",
                                     "veiculos_maior_destino", "fracao_maior_destino"]]
        cadeias = sum(1 for k, v in fechado.items() if mapa[k] != v)
        resumo[nivel] = {"nomes_avaliados": int(c[["ano", "de"]].shape[0]), "regras": len(mapa),
                         "regras_com_fecho_transitivo_alterado": cadeias, "ciclos": 0,
                         "conflitos_ficam_como_registrados": int(conf["de"].nunique()),
                         "conflitos_inspecoes_2006_2020": int(conf.drop_duplicates("de").get(
                             "inspecoes_2006_2020", pd.Series(dtype=float)).fillna(0).sum()),
                         "conflitos_inspecoes_teste": int(conf.drop_duplicates("de").get(
                             "inspecoes_teste", pd.Series(dtype=float)).fillna(0).sum()),
                         "situacoes": {k: int(v) for k, v in c["situacao"].value_counts().items()},
                         "divididos": int(len(div)), "divididos_com_volume_no_teste": int((div["inspecoes_teste"] > 0).sum()),
                         "inspecoes_teste_dos_divididos_sem_regra": int(div.loc[~div["tem_regra"], "inspecoes_teste"].sum()),
                         "leitura_frouxa_do_piso_somaria_regras": int(len(ab))}
    pd.concat([tabelas["div_make_model"], tabelas["div_make"]]).to_csv(SAIDA / "divididos.csv", index=False)
    pd.concat([tabelas["ab_make_model"], tabelas["ab_make"]]).to_csv(SAIDA / "abaixo_do_piso.csv", index=False)
    pd.concat([tabelas["conf_make_model"], tabelas["conf_make"]]).to_csv(SAIDA / "conflitos.csv", index=False)
    resumo["tamanho_da_tabela"] = {"make_model": len(tabelas["make_model"]), "make": len(tabelas["make"])}
    # quanto a tabela mexe: inspeções (2006–2025) cujo nome do momento muda pela tabela
    mm, mk = tabelas["make_model"], tabelas["make"]
    muda = [gf.aplica(r.make, r.model, mm, mk) != (r.make, r.model) for r in cont.itertuples()]
    resumo["inspecoes_com_nome_trocado_pela_tabela"] = int(cont.loc[muda, "inspecoes"].sum())
    resumo["inspecoes_total"] = int(cont["inspecoes"].sum())
    resumo.update({"segundos": round(time.time() - t0, 1), "pico_rss_gib": pico_rss_gib(), **prov})
    (SAIDA / "resumo.json").write_text(json.dumps(resumo, indent=2, ensure_ascii=False, default=str))
    print(json.dumps({k: resumo[k] for k in ("make_model", "make", "inspecoes_com_nome_trocado_pela_tabela")},
                     indent=1, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
