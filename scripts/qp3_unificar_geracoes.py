#!/usr/bin/env python3
"""
QP3: unificação dos nomes de plataforma antes de formar os grupos.

A tabela de gerações tem a mesma plataforma gravada com dois nomes (grafias diferentes da mesma plataforma).
É erro do dado de entrada: a correção fica fixada antes de recalcular.

Regra (escolha própria, decidida só pelos nomes e pelos textos da tabela, sem abrir classe, razão nem grupo):
  duas chaves designam a mesma plataforma quando os próprios textos da tabela mostram o mesmo código escrito de dois jeitos
  (com e sem o nome da família, ou com o código entre parênteses), ou o mesmo carro com outro emblema. A geração vai para a
  chave que os outros pares com o mesmo código já usam. Não se unifica:
    - "sem nome" com um nome (seria uma classificação nova, e não a correção de um nome);
    - variantes que a tabela trata com códigos diferentes (Y4 e Y5, SA e BA, N1/N2 e N3, K2 e K3, D7a e D7u, HD e J);
    - plataformas diferentes com um código parecido (MQB A0 e a A0 do grupo VW; o C1 da Fiat e o da Ford).
A lista está em dados_curados/plataformas/unificacao_nomes.csv (escopo "chave": toda geração com a
chave antiga; "geracao": só a geração do id cujo texto contém `geracao_contem`). Os casos vistos e não unificados vão no resumo.

Entrada: a saída de scripts/qp3_geracoes.py (reports/qp3/geracoes). Saída, no mesmo formato, para o
scripts/qp3_peca_ou_carro.py ler com --geracoes: reports/qp3/geracoes_unificada/{geracoes,por_ano,pertenca}.csv e resumo.json
(com as linhas aplicadas e a conferência de que só os pares da lista mudam).

Uso: uv run python scripts/qp3_unificar_geracoes.py [--entrada reports/qp3/geracoes] [--saida reports/qp3/geracoes_unificada]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from qp3_geracoes import ANOS, AMBIGUO, FORA, INTEIRO, SEM_NOME  # noqa: E402
from tcc.proveniencia import metadados  # noqa: E402

LISTA = ROOT / "dados_curados" / "plataformas" / "unificacao_nomes.csv"
ENTRADA = ROOT / "reports" / "qp3" / "geracoes"
SAIDA = ROOT / "reports" / "qp3" / "geracoes_unificada"

NAO_UNIFICADOS = [
    {"chaves": ["hyundai-kia y", "hyundai-kia y4"], "motivo": "KIA SEDONA VQ é 'Y platform (Y5)' e HYUNDAI TRAJET é 'Y4': "
                                                           "variantes com códigos diferentes"},
    {"chaves": ["hyundai-kia sa", "hyundai-kia ba"], "motivo": "códigos diferentes nos textos e na mesma fonte"},
    {"chaves": ["hyundai-kia n1/n2", "hyundai-kia n3"], "motivo": "códigos diferentes; o texto do id 43 deixa a dúvida "
                                                                "registrada"},
    {"chaves": ["hyundai-kia k2", "hyundai-kia k3"], "motivo": "códigos diferentes"},
    {"chaves": ["hyundai-kia hd (j4/j5)", "hyundai-kia j"], "motivo": "HD tem nome próprio e outro código (J4/J5)"},
    {"chaves": ["jlr d7a", "jlr d7u"], "motivo": "variantes com códigos diferentes nos textos"},
    {"chaves": ["sem nome", "land rover t5"], "motivo": "RANGE ROVER SPORT L320 ficou 'sem nome (integrated bodyframe do "
                                                      "Discovery 3)': 'sem nome' não se unifica (seria classificação nova)"},
    {"chaves": ["volkswagen group mqb", "volkswagen group a0"], "motivo": "MQB A0 é variante da MQB, e a A0 é a PQ24/PQ25"},
    {"chaves": ["fiat c", "ford global c-car"], "motivo": "C1 da Fiat e C1 da Ford são plataformas diferentes"},
]


def ler(p: Path) -> list[dict]:
    with open(p, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def grava(p: Path, linhas: list[dict], campos: list[str]) -> None:
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, campos)
        w.writeheader()
        w.writerows(linhas)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def inteiro(x: str) -> int | None:
    return int(x) if str(x).strip() not in ("", "None") else None


def mae_no_ano(gs: list[dict], ano: int) -> str:
    """A mesma regra de scripts/qp3_geracoes.py (`mae_no_ano`), sobre a chave já unificada."""
    cobre = {g["chave_mae"] for g in gs
             if (inteiro(g["inicio"]) is None or inteiro(g["inicio"]) <= ano) and (inteiro(g["fim"]) is None or ano <= inteiro(g["fim"]))}
    if not cobre:
        return FORA
    if len(cobre) > 1:
        return AMBIGUO
    return cobre.pop()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--entrada", type=Path, default=ENTRADA)
    ap.add_argument("--saida", type=Path, default=SAIDA)
    ap.add_argument("--lista", type=Path, default=LISTA)
    a = ap.parse_args(argv)

    resumo_ent = json.loads((a.entrada / "resumo.json").read_text(encoding="utf-8"))
    lista = ler(a.lista)
    ger = ler(a.entrada / "geracoes.csv")
    por_ano = ler(a.entrada / "por_ano.csv")
    pert = ler(a.entrada / "pertenca.csv")
    chaves_antes = {g["chave_mae"] for g in ger}

    aplicadas = Counter()
    mudou = set()
    for g in ger:
        for i, u in enumerate(lista):
            if u["escopo"] == "chave" and g["chave_mae"] == u["chave_antiga"]:
                pass
            elif (u["escopo"] == "geracao" and g["id"] == u["id"] and u["geracao_contem"] in g["geracao"]
                  and g["chave_mae"] == u["chave_antiga"]):
                pass
            else:
                continue
            g["chave_mae"] = u["chave_nova"]
            aplicadas[i] += 1
            mudou.add((g["make"], g["model"]))
            break
    faltam = [lista[i] for i in range(len(lista)) if not aplicadas[i]]
    if faltam:
        sys.exit(f"linhas da lista que não casam com nenhuma geração: {faltam}")
    for u in lista:
        if u["chave_nova"] not in chaves_antes:
            sys.exit(f"chave nova {u['chave_nova']!r} não existe na tabela: a unificação só junta nomes que já existem")

    por_par = defaultdict(list)
    for g in ger:
        por_par[(g["make"], g["model"])].append(g)
    novo_ano = []
    for r in por_ano:
        p = (r["make"], r["model"])
        if p in mudou:
            m = mae_no_ano(por_par[p], int(r["ano_uso"]))
            r = {**r, "membro": m if m not in (AMBIGUO, FORA) else "",
                 "motivo": m if m in (AMBIGUO, FORA, SEM_NOME) else "geração"}
        novo_ano.append(r)
    novo_pert = []
    for r in pert:
        p = (r["make"], r["model"])
        if p in mudou:
            r = {**r, "maes": " | ".join(sorted({g["chave_mae"] for g in por_par[p]}))}
        novo_pert.append(r)

    # conferência: fora dos pares da lista, nada muda; a mesma regra refaz o por_ano original nos pares da lista
    antes = {(r["make"], r["model"], r["ano_uso"]): r for r in por_ano}
    difs = [k for k, r in zip(antes, novo_ano) if (k[0], k[1]) not in mudou and r != antes[k]]
    if difs:
        sys.exit(f"pares fora da lista mudaram: {difs[:5]}")
    if any(r["membro"] == INTEIRO for r in novo_ano if (r["make"], r["model"]) in mudou):
        sys.exit("par da lista sem gerações: a unificação não se aplica")

    a.saida.mkdir(parents=True, exist_ok=True)
    grava(a.saida / "geracoes.csv", ger, list(ger[0]))
    grava(a.saida / "por_ano.csv", novo_ano, list(por_ano[0]))
    grava(a.saida / "pertenca.csv", novo_pert, list(pert[0]))
    chaves_depois = {g["chave_mae"] for g in ger}
    mudancas_ano = Counter((r["membro"], antes[(r["make"], r["model"], r["ano_uso"])]["membro"]) for r in novo_ano
                           if r["membro"] != antes[(r["make"], r["model"], r["ano_uso"])]["membro"])
    resumo = {
        "unificacao": {"lista": str(a.lista.relative_to(ROOT)) if a.lista.is_relative_to(ROOT) else str(a.lista),
                       "lista_sha256": sha(a.lista), "linhas": len(lista),
                       "geracoes_alteradas": int(sum(aplicadas.values())),
                       "pares_alterados": sorted(f"{m}|{n}" for m, n in mudou),
                       "chaves_antes": len(chaves_antes - {SEM_NOME}), "chaves_depois": len(chaves_depois - {SEM_NOME}),
                       "chaves_que_somem": sorted(chaves_antes - chaves_depois),
                       "par_ano_que_mudam_de_membro": [{"novo": n, "antigo": o, "par_ano": int(k)}
                                                       for (n, o), k in sorted(mudancas_ano.items())],
                       "vistos_e_nao_unificados": NAO_UNIFICADOS},
        "entrada": {"pasta": str(a.entrada.relative_to(ROOT)) if a.entrada.is_relative_to(ROOT) else str(a.entrada),
                    "commit": resumo_ent.get("commit"),
                    "sha256": {n: sha(a.entrada / n) for n in ("geracoes.csv", "por_ano.csv", "pertenca.csv", "resumo.json")}},
        "pares": len(novo_pert), "geracoes": len(ger),
        **metadados(__file__),
    }
    (a.saida / "resumo.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(resumo["unificacao"], ensure_ascii=False, indent=1)[:2500])
    return 0


if __name__ == "__main__":
    sys.exit(main())
