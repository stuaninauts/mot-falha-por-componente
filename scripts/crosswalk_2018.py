#!/usr/bin/env python3
"""
Crosswalk da árvore de defeitos legada (até 19/05/2018) para os subsistemas da árvore da
Diretiva 2014/45/UE (ids >= 20000), por folha (rfr_id), classe 4.

Etapas (subcomandos):
  volume   conta itens por (ano de publicação, rfr_id, rfr_type_code) no universo de inspeções do balanceamento
           (tcc.balanceamento.sql_inspecoes), painel 2005-2025
           -> data/processed/crosswalk_2018/rfr_year_counts.parquet
  map      aplica a regra de src/tcc/crosswalk.py + a tabela curada src/tcc/crosswalk_2018_curado.csv a
           toda folha legada de classe 4 -> reports/crosswalk_2018/crosswalk_legado_para_subsistema.csv
  cover    cobertura por grau de confiança: % folhas e % ocorrências, por ano e por tipo de item ->
           reports/crosswalk_2018/cobertura_*.csv, ambiguas_top.csv, resumo.json

  continuity  verificação de continuidade na virada de 20/05/2018, exatamente como o critério
           congelado. Lógica em src/tcc/continuidade.py. Lê o universo gravado pelo
           `volume` e os itens de 2006-2019 -> reports/continuidade_2018/*.csv e resumo.json

Uso:  uv run python scripts/crosswalk_2018.py volume   (dezenas de minutos; lê 20 GB de Parquet)
      uv run python scripts/crosswalk_2018.py map
      uv run python scripts/crosswalk_2018.py cover
      uv run python scripts/crosswalk_2018.py continuity
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import resource
import sys
import time
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tcc import continuidade as ct  # noqa: E402
from tcc import crosswalk as cw  # noqa: E402
from tcc.balanceamento import INICIO_POR_AMOSTRA, sql_inspecoes  # noqa: E402
from tcc.proveniencia import metadados  # noqa: E402

INTERIM = ROOT / "data" / "interim" / "mot"
RAW = ROOT / "data" / "raw" / "mot"
PROC = ROOT / "data" / "processed" / "crosswalk_2018"
OUT = ROOT / "reports" / "crosswalk_2018"
COUNTS = PROC / "rfr_year_counts.parquet"
YEARS = range(2005, 2026)


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("SET memory_limit='10GB'; SET threads=6; SET preserve_insertion_order=false;")
    return con


def cmd_volume(_: argparse.Namespace) -> None:
    """Universo = o mesmo do balanceamento, reaproveitado de `tcc.balanceamento.sql_inspecoes` (não reescrito): classe 4,
    NT, P/F/PRS; um NT por (vehicle_id, test_date); filtros de idade sobre os
    atributos reconciliados no painel inteiro; início em 01/04/2006. Roda sobre o painel
    2005-2025 de uma vez, porque a reconciliação atravessa publicações."""
    PROC.mkdir(parents=True, exist_ok=True)
    uni = PROC / "universo_insp.parquet"
    con = connect()
    con.execute(f"SET temp_directory='{PROC / 'tmp'}';")
    fonte = f"read_parquet('{INTERIM / 'results'}/year=*/month=*/*.parquet')"
    inicio = INICIO_POR_AMOSTRA["completo"]
    con.execute(f"""COPY (SELECT test_id, test_date, year AS pub_year
                          FROM ({sql_inspecoes(fonte, inicio)}))
                    TO '{uni}' (FORMAT parquet)""")
    print(f"universo gravado em {uni}", flush=True)
    parts = []
    for y in YEARS:
        it = INTERIM / "items" / f"year={y}"
        # itens da publicação y cujo teste está no universo (item e teste saem na mesma publicação)
        con.execute(f"""
        CREATE OR REPLACE TABLE c{y} AS
        SELECT {y} AS year, i.rfr_id, i.rfr_type_code, count(*) AS n_items, count(DISTINCT i.test_id) AS n_tests
        FROM read_parquet('{it}/*/*.parquet') i
        SEMI JOIN (SELECT test_id FROM '{uni}' WHERE pub_year = {y}) u USING (test_id)
        GROUP BY ALL""")
        parts.append(f"c{y}")
        n = con.execute(f"SELECT coalesce(sum(n_items), 0) FROM c{y}").fetchone()[0]
        print(f"{y}: {n:,} itens", flush=True)
    con.execute(f"COPY ({' UNION ALL '.join(f'SELECT * FROM {p}' for p in parts)}) TO '{COUNTS}' (FORMAT parquet)")
    # denominador: inspeções do universo por ano de publicação (para taxas por teste mais tarde)
    con.execute(f"""COPY (SELECT pub_year AS year, count(*) AS n_tests_nt FROM '{uni}' GROUP BY 1 ORDER BY 1)
                    TO '{PROC / 'nt_tests_per_year.parquet'}' (FORMAT parquet)""")
    print(f"gravado {COUNTS}")


def lookups(con: duckdb.DuckDBPyConnection):
    """Árvore e folhas de classe 4 a partir das lookups do DVSA (as lookups oficiais de itens e grupos)."""
    grp = con.execute(f"""SELECT test_item_id, CASE WHEN test_item_id = 0 THEN NULL ELSE parent_id END, item_name
                          FROM read_csv('{RAW / 'item_group.csv'}') WHERE test_class_id = 4""").fetchall()
    det = con.execute(f"""SELECT rfr_id, test_item_id, rfr_desc, coalesce(rfr_insp_manual_desc, ''),
                                 coalesce(rfr_advisory_text, ''), rfr_deficiency_category
                          FROM read_csv('{RAW / 'item_detail.csv'}') WHERE test_class_id = 4""").fetchall()
    return cw.Tree.build(grp), det


def counts_by_rfr(con, years=None) -> dict[int, int]:
    w = f"WHERE year BETWEEN {years[0]} AND {years[1]}" if years else ""
    return dict(con.execute(f"SELECT rfr_id, sum(n_items) FROM '{COUNTS}' {w} GROUP BY 1").fetchall())


GAP_EXIT = 3


def exit_if_gaps(mapping: list[dict]) -> None:
    """Folha usada sem regra = tabela curada incompleta: sai com código GAP_EXIT (depois de gravar a saída)."""
    gaps = cw.used_gaps(mapping)
    if gaps:
        print(f"ERRO: {len(gaps)} folha(s) usada(s) sem regra na tabela curada: {gaps[:20]}", file=sys.stderr)
        sys.exit(GAP_EXIT)


def cmd_map(_: argparse.Namespace) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    con = connect()
    tree, det = lookups(con)
    desc = {r[0]: r[2] for r in det}
    rules = cw.load_rules()
    errs = cw.validate_rules(rules, tree, desc)
    if errs:
        sys.exit("tabela curada inconsistente:\n  " + "\n  ".join(errs))

    n_leg = counts_by_rfr(con, (2005, 2018))    # volume na era legada (2018 = só jan-19/mai, códigos legados)
    n_eu = counts_by_rfr(con, (2019, 2025))
    # folhas legadas: árvore legada inteira + grupo 10000 usado na era legada
    leaves, rows_eu = [], []
    for rfr, tid, *_ in det:
        sec = tree.section(tid)
        if sec is None:
            continue
        if sec < cw.EU_MIN_ID and (sec != cw.NON_COMPONENT or n_leg.get(rfr, 0) > 0):
            leaves.append(cw.Leaf(rfr, tid))
        elif sec >= cw.EU_MIN_ID:
            rows_eu.append((rfr, tid))
    mapping = cw.map_leaves(leaves, tree, rules)

    # checagem independente por texto (não altera o mapeamento)
    info = {r[0]: r for r in det}
    text = lambda rfr, tid: f"{tree.path(tid)} {info[rfr][2]} {info[rfr][3]} {info[rfr][4]}"
    j, s = cw.tfidf_top([text(l.rfr_id, l.test_item_id) for l in leaves], [text(r, t) for r, t in rows_eu])
    for m, jj, ss in zip(mapping, j, s):
        eu_rfr, eu_tid = rows_eu[jj]
        m["tfidf_eu_rfr_id"] = eu_rfr
        m["tfidf_eu_subsystem_id"] = tree.subsystem(eu_tid)
        m["tfidf_score"] = round(float(ss), 3)
        m["tfidf_agrees"] = (m["tfidf_eu_subsystem_id"] == m["eu_subsystem_id"]
                             or str(m["tfidf_eu_subsystem_id"]) in m["candidates"].split(";"))

    for m in mapping:
        r, t = m["rfr_id"], m["legacy_test_item_id"]
        m["legacy_path"] = tree.path(t)
        m["rfr_desc"] = info[r][2]
        m["eu_subsystem_name"] = tree.nodes[m["eu_subsystem_id"]].name if m["eu_subsystem_id"] else ""
        m["eu_section_name"] = (tree.nodes[tree.section(m["eu_subsystem_id"])].name
                                if m["eu_subsystem_id"] else "")
        m["n_items_legacy_era"] = int(n_leg.get(r, 0))
    cols = ["rfr_id", "legacy_section_id", "legacy_test_item_id", "legacy_path", "rfr_desc", "n_items_legacy_era",
            "eu_subsystem_id", "eu_section_name", "eu_subsystem_name", "grade", "candidates", "rule", "note",
            "tfidf_eu_subsystem_id", "tfidf_eu_rfr_id", "tfidf_score", "tfidf_agrees"]
    with open(OUT / "crosswalk_legado_para_subsistema.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(mapping, key=lambda m: (m["legacy_path"], m["rfr_id"])))

    # sentido inverso (estrutural): que subsistemas da UE recebem folha legada. O volume da era UE só é gravado
    # para os subsistemas SEM origem legada: pôr o volume das duas eras lado a lado para os demais já seria a
    # verificação de continuidade, feita em etapa separada.
    recv: dict[int, int] = {}
    recv_leaves: dict[int, int] = {}
    recv_tree: dict[int, int] = {}
    recv_cand: dict[int, int] = {}
    for m in mapping:
        e = m["eu_subsystem_id"]
        if e:
            recv[e] = recv.get(e, 0) + m["n_items_legacy_era"]
            recv_leaves[e] = recv_leaves.get(e, 0) + 1
            if m["legacy_section_id"] != cw.NON_COMPONENT:
                recv_tree[e] = recv_tree.get(e, 0) + 1
        for c in filter(None, m["candidates"].split(";")):
            recv_cand[int(c)] = recv_cand.get(int(c), 0) + 1
    eu_vol: dict[int, int] = {}
    for rfr, tid in rows_eu:
        sub = tree.subsystem(tid)
        eu_vol[sub] = eu_vol.get(sub, 0) + int(n_eu.get(rfr, 0))
    subs = sorted({tree.subsystem(t) for _, t in rows_eu} | {cw.NON_COMPONENT})
    with open(OUT / "subsistemas_ue_recebem.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["eu_subsystem_id", "eu_section_name", "eu_subsystem_name", "legacy_leaves_mapped",
                    "legacy_leaves_from_legacy_tree", "legacy_leaves_as_candidate", "n_items_legacy_era_mapped",
                    "no_legacy_source", "n_items_eu_era_2019_2025_if_no_source"])
        for sub in subs:
            none = recv_leaves.get(sub, 0) == 0
            w.writerow([sub, tree.nodes[tree.section(sub)].name, tree.nodes[sub].name, recv_leaves.get(sub, 0),
                        recv_tree.get(sub, 0), recv_cand.get(sub, 0), recv.get(sub, 0), none,
                        eu_vol.get(sub, 0) if none else ""])
    by_grade = {}
    for m in mapping:
        by_grade[m["grade"]] = by_grade.get(m["grade"], 0) + 1
    print("folhas por grau:", by_grade)
    exit_if_gaps(mapping)


def cmd_cover(_: argparse.Namespace) -> None:
    con = connect()
    tree, det = lookups(con)
    with open(OUT / "crosswalk_legado_para_subsistema.csv", encoding="utf-8") as fh:
        mapping = [{**m, "rfr_id": int(m["rfr_id"])} for m in csv.DictReader(fh)]
    exit_if_gaps(mapping)
    legacy_ids = {m["rfr_id"] for m in mapping}
    section = {r[0]: tree.section(r[1]) for r in det}
    # itens da era legada = códigos fora da árvore da UE; o grupo 10000 só entra se o código foi mapeado
    rows = con.execute(f"""SELECT year, rfr_id, rfr_type_code, sum(n_items) FROM '{COUNTS}'
                           WHERE year <= 2018 GROUP BY ALL""").fetchall()

    def legacy(rfr):
        s = section.get(rfr)
        return rfr in legacy_ids or s is None  # s None = órfão da lookup (conta como sem_lookup)

    tipos = {"todos": None, "falha_FP": {"F", "P"}, "advisory_A": {"A"}}
    # universo: 'todas' = árvore legada + órfãos + grupo 10000 usado na era legada; 'sem_grupo_10000' tira o grupo
    # 10000 (avisos não-componente, mesmo código nas duas eras), que infla o 'exato' de 2016-2018
    universos = {"todas": lambda r: True, "sem_grupo_10000": lambda r: section.get(r) != cw.NON_COMPONENT}
    out = []
    for uni, keep in universos.items():
        for nome, tset in tipos.items():
            agg: dict[tuple[int, int], int] = {}
            for y, r, t, n in rows:
                if legacy(r) and keep(r) and (tset is None or t in tset):
                    agg[(y, r)] = agg.get((y, r), 0) + n
            for c in cw.coverage(mapping, [(y, r, n) for (y, r), n in agg.items()]):
                out.append({"universe": uni, "item_type": nome, **c})
    # total do ano e itens com código da UE (2018: a partir de 20/05) para contexto
    ctx = con.execute(f"""SELECT year, sum(n_items) FROM '{COUNTS}' WHERE year <= 2018 GROUP BY 1""").fetchall()
    eu_2018 = sum(n for y, r, t, n in rows if y == 2018 and not legacy(r))
    with open(OUT / "cobertura_por_ano.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["universe", "item_type", "year", "grade", "leaves", "items", "pct_leaves",
                                           "pct_items"])
        w.writeheader()
        for o in out:
            w.writerow({**o, "pct_leaves": round(o["pct_leaves"], 3), "pct_items": round(o["pct_items"], 3)})

    # consolidado da era legada (01/04/2006-19/05/2018) por grau e tipo; e por grau x seção legada
    tot = {}
    for o in out:
        k = (f'{o["universe"]}/{o["item_type"]}', o["grade"])
        tot.setdefault(k, [0, 0])
        tot[k][1] += o["items"]
    used = {}
    for m in mapping:
        if int(m["n_items_legacy_era"]) > 0:
            used[m["grade"]] = used.get(m["grade"], 0) + 1
    resumo = {"universo": "tcc.balanceamento.sql_inspecoes, início " + INICIO_POR_AMOSTRA["completo"],
              "folhas_usadas_era_legada_por_grau": used,
              "folhas_na_tabela_por_grau": {g: sum(1 for m in mapping if m["grade"] == g)
                                            for g in sorted({m["grade"] for m in mapping})},
              "itens_era_legada_por_tipo_e_grau": {}, "itens_ue_em_2018": eu_2018,
              "itens_total_por_ano": dict(ctx),
              # checagem TF-IDF: % dos itens da era legada cuja folha UE de texto mais parecido cai fora do
              # alvo e dos candidatos (não decide nada; só aponta o que revisar)
              "pct_itens_tfidf_discorda": {
                  "todas": round(cw.weighted_share(mapping, cw.tfidf_disagrees), 3),
                  "sem_grupo_10000": round(cw.weighted_share(mapping, cw.tfidf_disagrees,
                                                             keep=cw.outside_non_component), 3)},
              "sha256_tabela_curada": hashlib.sha256(cw.CURADO.read_bytes()).hexdigest(),
              **metadados(__file__)}
    for (t, g), (_, n) in sorted(tot.items()):
        resumo["itens_era_legada_por_tipo_e_grau"].setdefault(t, {})[g] = n
    for t, d in resumo["itens_era_legada_por_tipo_e_grau"].items():
        s = sum(d.values())
        resumo.setdefault("pct_itens_era_legada", {})[t] = {g: round(100 * n / s, 3) for g, n in d.items()}
    (OUT / "resumo.json").write_text(json.dumps(resumo, indent=2, ensure_ascii=False), encoding="utf-8")

    # folhas ambíguas (e sem correspondente) mais volumosas
    amb = sorted((m for m in mapping if m["grade"] in ("ambiguo", "sem_correspondente")),
                 key=lambda m: -int(m["n_items_legacy_era"]))
    total_leg = sum(int(m["n_items_legacy_era"]) for m in mapping)
    with open(OUT / "ambiguas_top.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["rfr_id", "grade", "n_items_legacy_era", "pct_of_legacy_items", "legacy_path", "rfr_desc",
                    "eu_subsystem_name", "candidates", "note"])
        for m in amb:
            n = int(m["n_items_legacy_era"])
            if n == 0:
                continue
            w.writerow([m["rfr_id"], m["grade"], n, round(100 * n / total_leg, 3), m["legacy_path"], m["rfr_desc"],
                        m["eu_subsystem_name"], m["candidates"], m["note"]])

    # por seção legada x grau (itens da era legada, todos os tipos)
    sec: dict[tuple[str, str], list[int]] = {}
    for m in mapping:
        s = m["legacy_path"].split(" > ")[0]
        a = sec.setdefault((s, m["grade"]), [0, 0])
        a[0] += int(m["n_items_legacy_era"] != "0")
        a[1] += int(m["n_items_legacy_era"])
    tot_sec: dict[str, int] = {}
    for (s, _), (_, n) in sec.items():
        tot_sec[s] = tot_sec.get(s, 0) + n
    with open(OUT / "cobertura_por_secao_legada.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["legacy_section", "grade", "leaves_used", "items_legacy_era", "pct_items_in_section"])
        for (s, g), (lv, n) in sorted(sec.items()):
            w.writerow([s, g, lv, n, round(100 * n / tot_sec[s], 3) if tot_sec[s] else 0])
    print(json.dumps({k: v for k, v in resumo.items() if k.startswith(("pct", "folhas"))}, indent=1,
                     ensure_ascii=False))


CONT_OUT = ROOT / "reports" / "continuidade_2018"
CONT_PROC = ROOT / "data" / "processed" / "continuidade_2018"
UNIVERSO = PROC / "universo_insp.parquet"


def _fmt(x, nd=6):
    return "" if x is None else round(x, nd)


def cmd_continuity(_: argparse.Namespace) -> None:
    """Executa o critério congelado (ver src/tcc/continuidade.py). Não muda universo, mapeamento nem limiares."""
    t0 = time.time()
    # 1. mapeamento congelado: a tabela curada tem de ser a congelada (sha em reports/crosswalk_2018/resumo.json)
    sha = hashlib.sha256(cw.CURADO.read_bytes()).hexdigest()
    sha_crosswalk = json.loads((OUT / "resumo.json").read_text(encoding="utf-8"))["sha256_tabela_curada"]
    if not (sha == sha_crosswalk == ct.FROZEN_SHA256):
        sys.exit(f"tabela curada não é a congelada: atual {sha}, crosswalk_2018 {sha_crosswalk}, esperada {ct.FROZEN_SHA256}")
    CONT_OUT.mkdir(parents=True, exist_ok=True)
    (CONT_PROC / "tmp").mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute(f"SET threads=4; SET memory_limit='10GB'; SET preserve_insertion_order=false; "
                f"SET temp_directory='{CONT_PROC / 'tmp'}';")
    tree, det = lookups(con)
    rules = cw.load_rules()
    errs = cw.validate_rules(rules, tree, {r[0]: r[2] for r in det})
    if errs:
        sys.exit("tabela curada inconsistente:\n  " + "\n  ".join(errs))

    # 2. rfr -> subsistema: folha legada pelo primário da regra; folha da UE pelo nó de nível 2
    #    (ct.mapeamento_congelado: o mesmo código que o painel por componente usa)
    sub, classe, grupos = ct.mapeamento_congelado(tree, det, rules)
    origem = ct.subsistemas_com_origem_legada(sub, classe)
    grupo_de = {s: i for i, g in enumerate(grupos) for s in g}
    rfr_unidade = [(r, ct.unidade_sub(s)) for r, s in sub.items()]
    rfr_unidade += [(r, ct.unidade_grupo(grupo_de[s])) for r, s in sub.items() if s in grupo_de]
    con.execute("CREATE TABLE rfr_unidade (rfr_id BIGINT, unidade VARCHAR)")
    con.executemany("INSERT INTO rfr_unidade VALUES (?, ?)", rfr_unidade)
    con.execute("CREATE TABLE rfr_classe (rfr_id BIGINT, classe VARCHAR)")
    con.executemany("INSERT INTO rfr_classe VALUES (?, ?)", list(classe.items()))

    # 3. denominador e menções por publicação (item e teste saem na mesma publicação)
    n_insp = dict(con.execute(ct.sql_denominador(f"'{UNIVERSO}'")).fetchall())
    print("inspeções por janela:", n_insp, flush=True)
    men_rows, diag_rows = [], []
    for y in range(ct.PRIMEIRA_JANELA, ct.ULTIMA_JANELA + 2):
        itens = f"read_parquet('{INTERIM / 'items' / f'year={y}'}/*/*.parquet')"
        uni = f"(SELECT test_id, test_date FROM '{UNIVERSO}' WHERE pub_year = {y})"
        men_rows += con.execute(ct.sql_mencoes(itens, uni, "rfr_unidade")).fetchall()
        diag_rows += con.execute(ct.sql_diagnostico(itens, uni, "rfr_classe")).fetchall()
        print(f"publicação {y}: ok ({time.time() - t0:.0f} s)", flush=True)
    mencoes: dict[tuple[str, str], dict[int, int]] = {}
    for jan, u, n1, n2 in men_rows:
        for m, n in (("M1", n1), ("M2", n2)):
            d = mencoes.setdefault((u, m), {})
            d[jan] = d.get(jan, 0) + n

    # 4. avaliação
    subs_ids = sorted(set(sub.values()))
    subs = [ct.Subsistema(s, tree.nodes[s].name, tree.section(s), tree.nodes[tree.section(s)].name) for s in subs_ids]
    linhas, linhas_g = ct.avaliar(n_insp, mencoes, subs, grupos, origem)
    avaliados = [(l["unidade"], l["peso"], l["veredito"]) for l in linhas if l["status"] == "avaliado"]
    dec = ct.decidir(avaliados)
    rank = {u: i + 1 for i, (u, _, _) in enumerate(sorted(avaliados, key=lambda a: (-a[1], a[0])))}
    nome = {ct.unidade_sub(s.id): s.nome for s in subs}

    # 5. saídas
    janelas = sorted(n_insp)
    with open(CONT_OUT / "taxas_por_janela.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["unidade", "nome", "janela_inicio", "n_insp", "n_m1", "n_m2", "taxa_pct_m1", "taxa_pct_m2"])
        unidades = [(ct.unidade_sub(s.id), s.nome) for s in subs]
        unidades += [(g["unidade"], " + ".join(tree.nodes[s].name for s in g["membros"])) for g in linhas_g]
        for u, nm in unidades:
            for k in janelas:
                a = mencoes.get((u, "M1"), {}).get(k, 0)
                b = mencoes.get((u, "M2"), {}).get(k, 0)
                w.writerow([u, nm, f"{k}-05-20", n_insp[k], a, b, round(100 * a / n_insp[k], 5),
                            round(100 * b / n_insp[k], 5)])
    with open(CONT_OUT / "placebos.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["unidade", "metrica", "virada", "D", "real"])
        for l in linhas + linhas_g:
            for m, t in l["testes"].items():
                for v, d in t.placebos.items():
                    w.writerow([l["unidade"], m, v, _fmt(d), False])
                w.writerow([l["unidade"], m, ct.VIRADA, _fmt(t.d), True])
    g_by_u = {g["unidade"]: g for g in linhas_g}
    cols = ["unidade", "subsystem_id", "subsystem_name", "section_id", "section_name", "status", "julga",
            "peso_w1", "rank_peso", "taxa_pct_w_2", "taxa_pct_w_1", "taxa_pct_w1",
            "D_M1", "limiar_M1", "continuo_M1", "placebos_indef_M1", "D_M2", "limiar_M2", "continuo_M2",
            "placebos_indef_M2", "grupo", "D_grupo", "limiar_grupo", "grupo_continuo", "veredito", "leitura"]
    with open(CONT_OUT / "continuidade_por_subsistema.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for l in sorted(linhas, key=lambda l: ({"avaliado": 0, "abaixo_do_piso": 1}.get(l["status"], 2), -l["peso"])):
            s, t, u = l["sub"], l["testes"], l["unidade"]
            mj = mencoes.get((u, l["julga"]), {})
            row = {"unidade": u, "subsystem_id": s.id, "subsystem_name": s.nome, "section_id": s.secao,
                   "section_name": s.secao_nome, "status": l["status"], "julga": l["julga"], "peso_w1": l["peso"],
                   "rank_peso": rank.get(u, ""), "grupo": l["grupo"], "grupo_continuo": l["grupo_continuo"],
                   "veredito": l["veredito"], "leitura": l["leitura"]}
            for k, c in ((ct.VIRADA - 2, "taxa_pct_w_2"), (ct.VIRADA - 1, "taxa_pct_w_1"), (ct.VIRADA, "taxa_pct_w1")):
                row[c] = round(100 * mj.get(k, 0) / n_insp[k], 5)
            for m in ("M1", "M2"):
                row[f"D_{m}"], row[f"limiar_{m}"] = _fmt(t[m].d), _fmt(t[m].limiar)
                row[f"continuo_{m}"], row[f"placebos_indef_{m}"] = t[m].continuo, t[m].placebos_indefinidos
            if l["grupo"]:
                tg = g_by_u[l["grupo"]]["testes"][l["julga"]]
                row["D_grupo"], row["limiar_grupo"] = _fmt(tg.d), _fmt(tg.limiar)
            w.writerow(row)
    with open(CONT_OUT / "grupos_fundidos.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["unidade", "membros_id", "membros_nome", "julga", "mencoes_w1_M1", "mencoes_w1_M2",
                    "D_M1", "limiar_M1", "continuo_M1", "D_M2", "limiar_M2", "continuo_M2",
                    "membros_avaliados_descontinuos_sozinhos"])
        for g in linhas_g:
            t = g["testes"]
            resg = [l["unidade"] for l in linhas if l["grupo"] == g["unidade"] and l["status"] == "avaliado"
                    and not l["testes"][l["julga"]].continuo]
            w.writerow([g["unidade"], ";".join(map(str, g["membros"])),
                        " ; ".join(tree.nodes[s].name for s in g["membros"]), g["julga"],
                        g["mencoes_w1"]["M1"], g["mencoes_w1"]["M2"], _fmt(t["M1"].d), _fmt(t["M1"].limiar),
                        t["M1"].continuo, _fmt(t["M2"].d), _fmt(t["M2"].limiar), t["M2"].continuo, ";".join(resg)])
    with open(CONT_OUT / "diagnostico_itens.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["janela_inicio", "classe_do_codigo", "rfr_type_code", "n_itens"])
        agg: dict[tuple, int] = {}
        for jan, c, tp, n in diag_rows:
            agg[(jan, c, tp)] = agg.get((jan, c, tp), 0) + n
        for (jan, c, tp), n in sorted(agg.items(), key=lambda kv: (kv[0][0], kv[0][1], str(kv[0][2]))):
            w.writerow([f"{jan}-05-20", c, tp, n])

    por_status: dict[str, int] = {}
    for l in linhas:
        por_status[l["status"]] = por_status.get(l["status"], 0) + 1
    por_veredito: dict[str, dict] = {}
    for u, p, v in avaliados:
        d = por_veredito.setdefault(v, {"n": 0, "peso": 0})
        d["n"] += 1
        d["peso"] += p
    tipos_fora = sorted({str(tp) for _, _, tp, _ in diag_rows if tp not in ct.TIPOS["M1"]})
    peak_gib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024 ** 2
    resumo = {
        "sha256_tabela_curada": sha,
        "universo": {"arquivo": str(UNIVERSO.relative_to(ROOT)), "bytes": UNIVERSO.stat().st_size,
                     "fonte": "tcc.balanceamento.sql_inspecoes, início " + INICIO_POR_AMOSTRA["completo"]},
        "inspecoes_por_janela": {f"{k}-05-20": n for k, n in sorted(n_insp.items())},
        "grupos_fundidos": [{"unidade": g["unidade"], "membros": g["membros"],
                             "nomes": [tree.nodes[s].name for s in g["membros"]]} for g in linhas_g],
        "subsistemas_por_status": por_status,
        "avaliados_por_veredito": por_veredito,
        "decisao": {**dec, "top20": [f"{u} {nome[u]}" for u in dec["top20"]],
                    "top20_descontinuos": [f"{u} {nome[u]}" for u in dec["top20_descontinuos"]]},
        "descontinuos": [f"{l['unidade']} {l['sub'].nome} (peso {l['peso']})" for l in linhas
                         if l["veredito"] == ct.DESCONTINUO],
        "continuos_so_fundidos": [f"{l['unidade']} {l['sub'].nome} (peso {l['peso']})" for l in linhas
                                  if l["veredito"] == ct.CONTINUO_FUNDIDO],
        "novos_em_2018": [f"{l['unidade']} {l['sub'].nome}" for l in linhas if l["status"] == "novo_em_2018"],
        "avaliados_com_D_indefinido": [l["unidade"] for l in linhas
                                       if l["status"] == "avaliado" and l["testes"][l["julga"]].d is None],
        "avaliados_com_placebo_indefinido": [l["unidade"] for l in linhas if l["status"] == "avaliado"
                                             and l["testes"][l["julga"]].placebos_indefinidos],
        "tipos_de_item_fora_de_AMFP": tipos_fora,
        "tempo_s": round(time.time() - t0, 1), "pico_rss_gib": round(peak_gib, 2),
        "duckdb": {"threads": 4, "memory_limit": "10GB"},
        **metadados(__file__)}
    (CONT_OUT / "resumo.json").write_text(json.dumps(resumo, indent=2, ensure_ascii=False, default=str),
                                          encoding="utf-8")
    print(json.dumps({k: resumo[k] for k in ("subsistemas_por_status", "avaliados_por_veredito", "decisao",
                                             "tempo_s", "pico_rss_gib")}, indent=1, ensure_ascii=False))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("volume").set_defaults(fn=cmd_volume)
    sub.add_parser("map").set_defaults(fn=cmd_map)
    sub.add_parser("cover").set_defaults(fn=cmd_cover)
    sub.add_parser("continuity").set_defaults(fn=cmd_continuity)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
