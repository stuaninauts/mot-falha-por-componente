#!/usr/bin/env python3
"""
Rankings de make × model da QP1 sobre a chave unificada.

Chave: make × model **do momento** depois da tabela fixa de grafias (`scripts/tabela_de_grafias.py`,
item 2). Ranking por inspeções do universo `sql_inspecoes`, como o do balanceamento, mas num caminho
próprio: a saída descritiva de `scripts/balanceamento.py` não muda.

- **top-500 de 2006–2020** (testes até 31/12/2020): o universo, as faixas de volume e o vocabulário de make × model da
  QP1 (item 3);
- **top-500 de 2006–2025**: só para definir o estrato descritivo **"modelos novos"** do teste (os pares dele que não estão
  no de 2006–2020), com as marcas novas (fora das marcas do top-500 de 2006–2020) à parte. Não altera o vencedor.
- **sobreposição** dos dois top-500 e a **parcela das inspeções de teste que muda de lado** (está em um só dos dois):
  contagem de inspeções, não métrica de modelo. "Teste" = baldes 80–99 do carro, testes de 2023–2025 (QP1); o
  período inteiro (todos os baldes, 2023–2025) vai ao lado.

Nome com marca ou modelo nulo ou vazio não entra no ranking (não casa no painel: o read_csv lê vazio como nulo). Empate de inspeções: ordem por make e model.

Origem temporal: com `--origem A` ou `B`, os anos acima
são os da origem (`tcc.validacao.ORIGENS`): o top-500 sai só dos anos de treino dela (até 2017 na origem A, até 2018 na origem B), o de
"modelos novos" vai até o último ano do teste dela, e "teste" são os baldes 80–99 nos anos de teste dela. Os nomes dos
arquivos e das chaves levam os anos (na principal, os de sempre). A saída vai para reports/qp1_origens/<origem>/ranking_modelos/.
Agregados que não são os da tabela de grafias (outro commit), por exemplo regerados com
`scripts/tabela_de_grafias.py --so-agregar` noutro cache, só servem a uma outra origem, e só se refazem exatamente os dois
top-500 da configuração base (make, model, inspeções, posição); a conferência vai na saída.

Uso:   uv run python scripts/ranking_modelos.py [--cache /caminho/cache]   (depois de tabela_de_grafias.py)
       uv run python scripts/ranking_modelos.py --origem A --agregados data/processed/qp1_origens/grafias
Saída: reports/qp1_base/ranking_modelos/: top500_2006_2020.csv, top500_2006_2025.csv, modelos_novos.csv, sobreposicao.json
       (com --origem A: reports/qp1_origens/A/ranking_modelos/top500_2006_2017.csv, top500_2006_2022.csv, ...)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tcc import grafias as gf  # noqa: E402
from tcc.balanceamento import faixa_de_volume  # noqa: E402
from tcc.proveniencia import metadados  # noqa: E402
from tcc.validacao import ORIGENS, PRINCIPAL, Origem  # noqa: E402

GRAFIAS = ROOT / "reports" / "qp1_base" / "grafias"
SAIDA = ROOT / "reports" / "qp1_base" / "ranking_modelos"
SAIDA_ORIGENS = ROOT / "reports" / "qp1_origens"  # <origem>/ranking_modelos/
TOP = 500


def sha256(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def ranking(con, ate: int) -> pd.DataFrame:
    r = con.sql(f"""
        SELECT make, model, sum(inspecoes)::BIGINT AS inspecoes FROM canon
        WHERE ano <= {ate} AND coalesce(make, '') <> '' AND coalesce(model, '') <> ''
        GROUP BY ALL ORDER BY inspecoes DESC, make, model""").df()
    r["posicao"] = range(1, len(r) + 1)
    r["faixa"] = r["posicao"].map(faixa_de_volume)
    return r


def mudam_de_lado(con, t20: pd.DataFrame, t25: pd.DataFrame, o: Origem) -> dict:
    """Inspeções do teste da origem (baldes 80–99 e o período inteiro) no top-500 do treino, no de até o fim do teste e
    nas que mudam de lado (estão em um só dos dois). Contagem de inspeções, não métrica de modelo."""
    tr, fim, (t0, t1) = o.treino_ate, o.teste[1], o.teste
    k20, k25 = set(zip(t20["make"], t20["model"])), set(zip(t25["make"], t25["model"]))
    con.register("m20", pd.DataFrame(sorted(set(t20["make"])), columns=["make"]))
    con.register("u", pd.DataFrame([(m, o_, (m, o_) in k20, (m, o_) in k25) for m, o_ in k20 | k25],
                                   columns=["make", "model", "em_2020", "em_2025"]))
    lado = {}
    for nome, cond in (("teste_baldes_80_99", "balde_teste"), (f"periodo_{t0}_{t1}_todos_os_baldes", "true")):
        tot, e20, e25, so20, so25, so25_marca_nova = con.sql(f"""
            SELECT sum(c.inspecoes),
                   coalesce(sum(c.inspecoes) FILTER (u.em_2020), 0), coalesce(sum(c.inspecoes) FILTER (u.em_2025), 0),
                   coalesce(sum(c.inspecoes) FILTER (u.em_2020 AND NOT u.em_2025), 0),
                   coalesce(sum(c.inspecoes) FILTER (u.em_2025 AND NOT u.em_2020), 0),
                   coalesce(sum(c.inspecoes) FILTER (u.em_2025 AND NOT u.em_2020
                                                    AND c.make NOT IN (SELECT make FROM m20)), 0)
            FROM canon c LEFT JOIN u USING (make, model)
            WHERE c.ano BETWEEN {t0} AND {t1} AND {cond}""").fetchone()
        uniao = e20 + so25
        lado[nome] = {"inspecoes": int(tot), f"no_top500_2006_{tr}": int(e20), f"no_top500_2006_{fim}": int(e25),
                      "na_uniao": int(uniao), f"so_no_2006_{tr}_saem": int(so20), f"so_no_2006_{fim}_entram": int(so25),
                      "entram_com_marca_nova": int(so25_marca_nova), "mudam_de_lado": int(so20 + so25),
                      "parcela_que_muda_de_lado_sobre_a_uniao": (so20 + so25) / uniao if uniao else None,
                      "parcela_que_muda_de_lado_sobre_todas": (so20 + so25) / tot if tot else None}
    con.unregister("m20")
    con.unregister("u")
    return lado


def ler_top(arq: Path) -> list[tuple]:
    """(make, model, inspecoes, posicao) de um top-500 gravado, com make e model como texto (sem virar faltante)."""
    t = pd.read_csv(arq, dtype={"make": str, "model": str}, keep_default_na=False)
    return [(m, o, int(i), int(p)) for m, o, i, p in zip(t["make"], t["model"], t["inspecoes"], t["posicao"])]


def confere_agregados(con, meta: dict, resumo_g: dict, o: Origem, ref: Path | None = None) -> dict:
    """Os agregados servem se são os da tabela de grafias (mesmo commit). Se não são (regerados noutro cache), só numa
    outra origem, e só se refazem o que a configuração base gravou (em `ref`, padrão SAIDA): o total de inspeções e o
    de veículos com primeiro uso divergente (resumo da tabela de grafias), os dois top-500 (make, model, inspeções,
    posição) e as inspeções que mudam de lado no teste de 2023–2025 (por ano e por balde de teste)."""
    ref = ref or SAIDA
    if resumo_g["agregados"]["commit"] == meta["commit"]:
        return {"conferencia": "agregados da tabela de grafias (mesmo commit)"}
    if o == PRINCIPAL:
        sys.exit("a tabela de grafias não saiu destes agregados: rode scripts/tabela_de_grafias.py")
    if meta.get("codigo_nao_commitado") is not False:
        sys.exit("agregados gerados com código não commitado")
    c = str(meta["commit"])[:7]
    for k in ("inspecoes", "first_use_date_do_momento"):
        if meta.get(k) != resumo_g["agregados"].get(k):
            sys.exit(f"os agregados de {c} não refazem {k} da tabela de grafias: não servem")
    out, tops = {}, []
    for ate in (PRINCIPAL.treino_ate, PRINCIPAL.teste[1]):
        arq = ref / f"top500_2006_{ate}.csv"
        r = ranking(con, ate)
        r = r[r["posicao"] <= TOP]
        tops.append(r)
        refeito = [(m, o_, int(i), int(p)) for m, o_, i, p in zip(r["make"], r["model"], r["inspecoes"], r["posicao"])]
        if refeito != ler_top(arq):
            sys.exit(f"os agregados de {c} não refazem {arq.name} da configuração base: não servem")
        out[arq.name] = {"sha256": sha256(arq), "refeito_igual": True}
    s = ref / "sobreposicao.json"
    if mudam_de_lado(con, *tops, PRINCIPAL) != json.loads(s.read_text())["inspecoes_que_mudam_de_lado"]:
        sys.exit(f"os agregados de {c} não refazem as inspeções que mudam de lado da configuração base: não servem")
    out[s.name] = {"sha256": sha256(s), "inspecoes_que_mudam_de_lado_refeitas_iguais": True}
    return {"conferencia": "agregados regerados (outro commit) refazem o total de inspeções, os dois top-500 e as "
                           "inspeções que mudam de lado da configuração base", "inspecoes": meta.get("inspecoes"),
            "da_1a_rodada": out}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--cache", type=Path, default=ROOT / "data" / "processed" / "qp1_base")
    ap.add_argument("--agregados", type=Path, help="pasta dos agregados da tabela de grafias (padrão: <cache>/grafias)")
    ap.add_argument("--origem", choices=list(ORIGENS), default=PRINCIPAL.nome,
                    help="corte no tempo (padrão: a principal, a da configuração base)")
    ap.add_argument("--saida", type=Path, help="padrão: reports/qp1_base/ranking_modelos (principal) ou "
                                               "reports/qp1_origens/<origem>/ranking_modelos")
    a = ap.parse_args()
    o = ORIGENS[a.origem]
    saida = a.saida or (SAIDA if o == PRINCIPAL else SAIDA_ORIGENS / o.nome / "ranking_modelos")
    if o != PRINCIPAL and saida.resolve() == SAIDA.resolve():
        sys.exit("outra origem não grava no ranking da configuração base")
    tr, fim, (t0, t1) = o.treino_ate, o.teste[1], o.teste  # na principal: 2020, 2025, (2023, 2025)
    agreg = a.agregados or a.cache / "grafias"
    meta = json.loads((agreg / "meta.json").read_text())
    resumo_g = json.loads((GRAFIAS / "resumo.json").read_text())
    con = duckdb.connect()
    con.execute(f"CREATE TABLE cont AS SELECT * FROM read_parquet('{agreg / 'contagens.parquet'}')")
    con.execute(f"CREATE TABLE mm AS SELECT * FROM read_csv('{GRAFIAS / 'make_model.csv'}', all_varchar=true)")
    con.execute(f"CREATE TABLE mk AS SELECT * FROM read_csv('{GRAFIAS / 'make.csv'}', all_varchar=true)")
    con.execute(f"CREATE TABLE canon AS {gf.sql_aplica('cont', 'mm', 'mk')}")
    conferencia = confere_agregados(con, meta, resumo_g, o)
    # o top-500 do universo usa só os anos de treino da origem; o de "modelos novos" vai até o fim do teste dela
    r20, r25 = ranking(con, tr), ranking(con, fim)
    t20, t25 = r20[r20["posicao"] <= TOP], r25[r25["posicao"] <= TOP]
    saida.mkdir(parents=True, exist_ok=True)
    t20.to_csv(saida / f"top500_2006_{tr}.csv", index=False)
    t25.to_csv(saida / f"top500_2006_{fim}.csv", index=False)
    k20, k25 = set(zip(t20["make"], t20["model"])), set(zip(t25["make"], t25["model"]))
    marcas20 = set(t20["make"])
    lado = mudam_de_lado(con, t20, t25, o)
    novos = t25[[k not in k20 for k in zip(t25["make"], t25["model"])]].copy()
    novos["marca_nova"] = ~novos["make"].isin(marcas20)
    vol = con.sql(f"""SELECT make, model, sum(inspecoes) FILTER (balde_teste)::BIGINT AS inspecoes_teste,
                             sum(inspecoes)::BIGINT AS inspecoes_{t0}_{t1}
                      FROM canon WHERE ano BETWEEN {t0} AND {t1} GROUP BY ALL""").df()
    novos = novos.merge(vol, on=["make", "model"], how="left").fillna({"inspecoes_teste": 0, f"inspecoes_{t0}_{t1}": 0})
    novos = novos.merge(r20[["make", "model", "posicao"]].rename(columns={"posicao": f"posicao_2006_{tr}"}),
                        on=["make", "model"], how="left")
    novos.rename(columns={"posicao": f"posicao_2006_{fim}", "inspecoes": f"inspecoes_2006_{fim}"}).to_csv(
        saida / "modelos_novos.csv", index=False)
    resumo = {
        "top500": {"em_ambos": len(k20 & k25), f"so_2006_{tr}": len(k20 - k25),
                   f"so_2006_{fim}_modelos_novos": len(k25 - k20),
                   "modelos_novos_com_marca_nova": int(novos["marca_nova"].sum()),
                   "marcas_novas": sorted(set(novos.loc[novos["marca_nova"], "make"]))},
        "inspecoes_que_mudam_de_lado": lado,
        f"parcela_das_inspecoes_2006_{tr}_no_top500": float(t20["inspecoes"].sum() / r20["inspecoes"].sum()),
        "nota": "contagem de inspeções (universo sql_inspecoes, nome do momento com a tabela de grafias); "
                "não é métrica de modelo",
        "insumos": {"make_model.csv": sha256(GRAFIAS / "make_model.csv"), "make.csv": sha256(GRAFIAS / "make.csv"),
                    "agregados_commit": meta["commit"], "grafias_commit": resumo_g["commit"]},
        **metadados(__file__)}
    if o != PRINCIPAL:  # só nas outras origens: na principal, o resumo é o de antes
        resumo["origem"] = o.descreve()
        resumo["agregados"] = {"caminho": str(agreg), "commit": meta["commit"], **conferencia}
    (saida / "sobreposicao.json").write_text(json.dumps(resumo, indent=2, ensure_ascii=False))
    print(json.dumps({k: resumo[k] for k in ("top500", "inspecoes_que_mudam_de_lado")}, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
