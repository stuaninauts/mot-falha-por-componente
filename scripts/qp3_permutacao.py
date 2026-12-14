#!/usr/bin/env python3
"""
QP3: referência de acaso para a tabela de classes, por permutação. Descritivo, feito depois da conta principal;
não muda a resposta.

Pergunta: quantos grupos "peça" e "carro" a tabela da QP3 daria se a plataforma não tivesse relação com o excesso? Mantém as
decisões de cada célula (acima, não acima, incerto, gravadas pela conta) e o tamanho de cada grupo, e sorteia de novo qual membro
vai a qual plataforma:
  - nulo "global": embaralha os rótulos de plataforma entre todos os membros (célula = par × mãe da geração);
  - nulo "dentro da marca": embaralha só entre membros da mesma marca (a plataforma agrega algo além da marca?).
Duas chaves do mesmo par (gerações do mesmo modelo) nunca caem na mesma plataforma no sorteio, como no observado
(`sortear`). O nulo por permutação de rótulos com blocos é **escolha própria** (referência de acaso para uma regra de contagem sem
distribuição conhecida); só descritivo. Para cada nulo, 1.000 sorteios (semente 20261006, a da QP1): média e faixa de 95 % das contagens por classe, entre
todos os grupos formados (antes da robustez), no total, por lista do controle negativo e só nos grupos de 2+
marcas; e a razão observado / média do nulo. Mais a partição da variância (`particao_variancia` da conta) agrupando por marca e
por marca × plataforma, sobre as mesmas células com mãe. Leitura: a principal.

Uso:   uv run --extra boost python scripts/qp3_permutacao.py [--leitura NOME=PASTA ...] [--saida ARQUIVO.json]
Saída: reports/qp3/permutacao.json (padrão: a leitura principal). Com --leitura, só as leituras dadas;
       a da unificação dos nomes: --leitura principal=reports/qp3/peca_ou_carro_unificada
       --saida reports/qp3/unificacao/permutacao.json
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from tcc.proveniencia import metadados  # noqa: E402

LEITURAS = {"principal": ROOT / "reports" / "qp3" / "peca_ou_carro"}
OUT = ROOT / "reports" / "qp3" / "permutacao.json"
SORTEIOS = 1000
SEMENTE = 20261006
CLASSES = ["peça", "carro", "misto", "indeterminado"]


def conta():
    spec = importlib.util.spec_from_file_location("qp3_peca_ou_carro", ROOT / "scripts" / "qp3_peca_ou_carro.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["qp3_peca_ou_carro"] = mod
    spec.loader.exec_module(mod)
    return mod


def contar(grupos: list[dict], listas: dict[str, set]) -> dict:
    """Contagem das classes com excesso: total, por lista do controle e só nos grupos de 2+ marcas."""
    def c(gs):
        x = Counter(g["classe_base"] for g in gs)
        return {k: int(x.get(k, 0)) for k in CLASSES}
    out = {"total": c(grupos), "dois_ou_mais_marcas": c([g for g in grupos if g["n_marcas"] >= 2])}
    for nome, us in listas.items():
        out[nome] = c([g for g in grupos if g["unidade"] in us])
    return out


def sortear(chaves: list[tuple], rotulos: list[str], blocos: list[list[int]], rng, passes: int = 200) -> tuple[dict, int]:
    """Nova pertença: os rótulos embaralhados dentro de cada bloco de índices (um bloco = nulo global), sem pôr duas chaves do
    mesmo par (gerações do mesmo modelo) na mesma plataforma, como nunca ocorre no observado: depois do embaralhamento, cada
    conflito se desfaz por trocas com outra posição do bloco que não criem conflito novo (escolha própria; aproxima o sorteio
    uniforme entre as permutações sem conflito). Devolve a pertença e quantos conflitos sobraram."""
    novo = list(rotulos)
    par = [k[:2] for k in chaves]
    for b in blocos:
        perm = rng.permutation(len(b))
        for i, j in zip(b, perm):
            novo[i] = rotulos[b[j]]
    uso = Counter((par[i], novo[i]) for i in range(len(chaves)))
    for b in blocos:
        for _ in range(passes):
            ruins = [i for i in b if uso[(par[i], novo[i])] > 1]
            if not ruins:
                break
            for i in ruins:
                if uso[(par[i], novo[i])] <= 1:
                    continue
                for j in rng.permutation(b)[:50]:
                    if j == i or novo[j] == novo[i] or par[j] == par[i]:
                        continue
                    if uso[(par[i], novo[j])] == 0 and uso[(par[j], novo[i])] == 0:
                        uso[(par[i], novo[i])] -= 1
                        uso[(par[j], novo[j])] -= 1
                        novo[i], novo[j] = novo[j], novo[i]
                        uso[(par[i], novo[i])] += 1
                        uso[(par[j], novo[j])] += 1
                        break
    sobra = sum(v - 1 for v in uso.values() if v > 1)
    return {k: {r} for k, r in zip(chaves, novo)}, sobra


def diferenca(c: dict, media: dict) -> float:
    """Razão observado / acaso de "peça" nas ligadas menos a das sem ligação (a comparação do controle, nesta escala)."""
    return c["ligadas"]["peça"] / media["ligadas"] - c["sem_ligacao"]["peça"] / media["sem_ligacao"]


def resumo_nulo(obs: dict, amostras: list[dict]) -> dict:
    out = {}
    for parte in obs:
        out[parte] = {}
        for k in CLASSES:
            v = np.array([a[parte][k] for a in amostras], dtype=float)
            m = float(v.mean())
            out[parte][k] = {"observado": obs[parte][k], "media_nulo": round(m, 2),
                             "faixa_95": [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))],
                             "razao_obs_nulo": round(obs[parte][k] / m, 3) if m > 0 else None}
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--leitura", action="append", default=None, metavar="NOME=PASTA",
                    help="leitura a sortear (pasta de saída de scripts/qp3_peca_ou_carro.py); padrão: a principal")
    ap.add_argument("--saida", type=Path, default=OUT)
    a = ap.parse_args(argv)
    leituras = (dict((x.split("=", 1)[0], ROOT / x.split("=", 1)[1]) for x in a.leitura) if a.leitura else LEITURAS)
    mod = conta()
    out: dict = {"nota": "descritivo, feito depois da conta principal; não muda a resposta da QP3",
                 "sorteios": SORTEIOS, "semente": SEMENTE}
    if a.leitura:
        out["leituras"] = {k: str(v.relative_to(ROOT)) if v.is_relative_to(ROOT) else str(v) for k, v in leituras.items()}
    for nome, pasta in leituras.items():
        cel = pd.read_csv(pasta / "celulas_geracao.csv", dtype={"model": str, "membro": str}, keep_default_na=False)
        cel["medida"] = cel["medida"].astype(str).eq("True")
        cel["X"] = pd.to_numeric(cel["X"], errors="coerce")
        unidades = sorted(cel["unidade"].unique())
        med = cel[cel["medida"]]
        dec = {((r.make, r.model, r.membro), r.unidade): r.decisao for r in med.itertuples()}
        pert = mod.pertenca_geracao(cel)
        chaves = sorted(pert)
        rotulos = [next(iter(pert[k])) for k in chaves]
        listas = {"sem_ligacao": set(mod.SEM_LIGACAO), "ligadas": set(mod.LIGADAS)}
        listas["ambiguas"] = set(unidades) - listas["sem_ligacao"] - listas["ligadas"]
        obs_g = mod.classificar(mod.membros(pert, "unica"), dec, unidades, {})
        obs = contar(obs_g, listas)
        por_marca = defaultdict(list)
        for i, k in enumerate(chaves):
            por_marca[k[0]].append(i)
        x: dict = {"membros_com_mae": len(chaves), "grupos_formados": len(obs_g)}
        x["pares_com_2_ou_mais_chaves"] = sum(1 for v in Counter(k[:2] for k in chaves).values() if v > 1)
        for nulo, blocos in (("global", [list(range(len(chaves)))]), ("dentro_da_marca", list(por_marca.values()))):
            rng = np.random.default_rng(SEMENTE)
            amostras, sobras = [], []
            for _ in range(SORTEIOS):
                pert_n, sobra = sortear(chaves, rotulos, blocos, rng)
                amostras.append(contar(mod.classificar(mod.membros(pert_n, "unica"), dec, unidades, {}), listas))
                sobras.append(sobra)
            res = resumo_nulo(obs, amostras)
            media = {k: res[k]["peça"]["media_nulo"] for k in ("ligadas", "sem_ligacao")}
            dif_obs = diferenca(obs, media)
            dif_nulo = np.array([diferenca(a, media) for a in amostras])
            res["diferenca_ligadas_menos_sem_ligacao"] = {
                "observada": round(dif_obs, 3), "faixa_95_nulo": [round(float(np.percentile(dif_nulo, q)), 3) for q in (2.5, 97.5)],
                "p_empirico_maior_ou_igual": round(float((dif_nulo >= dif_obs).mean()), 3),
                "nota": "razão obs/acaso de 'peça' nas ligadas menos nas sem ligação; distribuição sob o mesmo nulo"}
            res["conflitos_que_sobraram"] = {"sorteios_com_conflito": int(sum(1 for v in sobras if v)), "maximo": int(max(sobras))}
            x[f"nulo_{nulo}"] = res
        com_mae = cel[[k in pert for k in zip(cel["make"], cel["model"], cel["membro"])]]
        x["particao_da_variancia"] = {
            "plataforma": mod.particao_variancia(com_mae, pert),
            "marca": mod.particao_variancia(com_mae, {k: {k[0]} for k in chaves}),
            "marca_x_plataforma": mod.particao_variancia(com_mae, {k: {f"{k[0]}|{next(iter(pert[k]))}"} for k in chaves}),
            "nota": "partem das mesmas células (membros com mãe), mas cada agrupamento só usa os grupos com 2+ células medidas: "
                    "as bases diferem (ver 'celulas' de cada um) e as frações não se comparam diretamente"}
        out[nome] = x
    a.saida.parent.mkdir(parents=True, exist_ok=True)
    a.saida.write_text(json.dumps({**out, **metadados(__file__)}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for nome in leituras:
        t = out[nome]["nulo_global"]["total"]
        print(nome, {k: (t[k]["observado"], t[k]["media_nulo"]) for k in CLASSES})
    return 0


if __name__ == "__main__":
    sys.exit(main())
