#!/usr/bin/env python3
"""
QP3: as gerações de cada modelo, em tabela, e a plataforma-mãe de cada (modelo, ano do primeiro uso).

A unidade principal da QP3 é a geração do modelo. Este script só lê CSVs (nenhum dado do MOT, nenhuma falha):
  - dados_curados/plataformas/geracoes.csv: por modelo (make, model), `geracoes_na_janela` em texto livre
    ("nome: AAAA-AAAA: mãe; ...") e `T`, o conjunto de plataformas-mãe, com a fonte de cada uma.

Regras:
  - texto -> geração: duas formas por regra ("nome: AAAA-AAAA: mãe" e "nome (AAAA-AAAA): mãe"; fim vazio ou "presente" =
    aberto); as linhas fora delas, ou cuja mãe não casa com um só elemento de `T`, estão em EXCECOES, com o texto
    original. A mãe da geração é o elemento de `T` cujo nome normalizado está no texto da mãe.
  - (modelo, ano do primeiro uso) -> mãe: as gerações que cobrem o ano (início e fim inclusivos; o ano de troca cai nas duas).
    Uma só mãe entre elas: a mãe (gerações do mesmo modelo na mesma mãe são um membro só); só "sem nome": "sem nome" (não forma
    grupo); mães diferentes: "ambiguo" (sai); nenhuma: "fora" (sai). Anos 2003 a 2025, os da coorte desde o 1º MOT.
  - pertença do modelo inteiro (verificação de estabilidade): o conjunto de mães do modelo, com "sem nome" como uma base distinta.

Uso:   uv run python scripts/qp3_geracoes.py
Saída: reports/qp3/geracoes/geracoes.csv (uma linha por geração), por_ano.csv (modelo, ano, mãe ou motivo), pertenca.csv
       (modelo, mães do modelo inteiro) e resumo.json (contagens).
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from tcc.proveniencia import metadados  # noqa: E402

# Normalização do nome da plataforma.
ALIAS = {"general motors": "gm", "jaguar land rover": "jlr", "suzuki global c": "global c"}  # mesma plataforma, grafia diferente


def norm(nome: str) -> str:
    s = nome.lower().replace("–", "-").replace("\u2014", "-")
    s = re.sub(r"\bplatforms?\b", "", s)
    s = re.sub(r"\s+", " ", s).strip(" -")
    for a, b in ALIAS.items():
        if s.startswith(a):
            s = b + s[len(a):]
    return s



CURADOS = ROOT / "dados_curados" / "plataformas"
OUT = ROOT / "reports" / "qp3" / "geracoes"
SEM_NOME = "sem nome"
AMBIGUO, FORA = "ambiguo", "fora"
INTEIRO = "inteiro"  # célula do modelo inteiro (par sem geração), como os pares sem curadoria
ANOS = range(2003, 2026)  # primeiro uso >= 01/04/2003 (coorte desde o 1º MOT) até o fim do dado (2025)

FORMAS = [re.compile(r"^(?P<n>.+?):\s*(?P<a>\d{4})\s*[-–]\s*(?P<b>\d{4}|presente)?\s*:\s*(?P<m>.+)$"),
          re.compile(r"^(?P<n>.+?)\s*\((?P<a>\d{4})\s*[-–]\s*(?P<b>\d{4})?\)\s*:\s*(?P<m>.+)$")]

# (id, texto original da geração) -> (início, fim, mãe como em `T`); None = aberto. São as linhas cujo texto foge das
# duas formas. "no RU" com anos próprios: valem os do Reino Unido (o primeiro uso é o registro lá).
EXCECOES: dict[tuple[str, str], tuple[int | None, int | None, str]] = {
    ("9", "J70 (Land Cruiser II): ate meados dos anos 1990: sem nome"): (None, 1995, SEM_NOME),
    ("20", "DW (1996-2002, no RU 1998-2003): Mazda D platform"): (1998, 2003, "Mazda D platform"),
    ("23", "L550 facelift (2019-): PTA = rebrand do D8"): (2019, None, "Jaguar Land Rover D8 platform"),
    ("35", "L551 (2019-): PTA = rebrand do D8"): (2019, None, "Jaguar Land Rover D8 platform"),
    ("37", "SK3 (2019-, no RU só elétrico): Hyundai-Kia GB platform"): (2019, None, "Hyundai-Kia GB platform"),
    ("63", "Fox (5Z): 2006-2011 no RU: Volkswagen Group A0 platform (PQ24)"): (2006, 2011, "Volkswagen Group A0 platform"),
    ("64", "Colt (Mirage, 1991): até 1995: sem nome"): (None, 1995, SEM_NOME),
    ("67", "Kalos (T200): 2002-2008 (Daewoo até 2004, Chevrolet de 2005): Daewoo T200"): (2002, 2008, "Daewoo T200"),
    ("74", "Series III: até 1992: sem nome"): (None, 1992, SEM_NOME),
    ("101", "ASX 1a ger.: 2010–2021 (RU): Mitsubishi GS platform"): (2010, 2021, "Mitsubishi GS platform"),
    ("110", "Amica (Atos Prime MX): 1998/2000–2008: Hyundai-Kia FF platform"): (1998, 2008, "Hyundai-Kia FF platform"),
    ("114", "Spark M300: 2010–2015 (RU): General Motors Gamma platform (Gamma II)"): (2010, 2015,
                                                                                     "General Motors Gamma platform"),
    ("134", "Note E12: 2013–2017: Nissan V platform (2a geração da B)"): (2013, 2017, "Renault-Nissan B platform"),
    ("137", "A5 F5 (8W6): 2016–2024: MLB Evo"): (2016, 2024, "Volkswagen Group MLB platform"),
    ("146", "Kodiaq Mk2: 2024–: MQB Evo"): (2024, None, "Volkswagen Group MQB platform"),
    ("173", "NB (1ª): até ~2003: sem nome (base Mazda Bongo)"): (None, 2003, SEM_NOME),
    ("179", "E60: 2004–2010 (535d): sem nome"): (2004, 2010, SEM_NOME),
}

def ler(p: Path) -> list[dict]:
    with open(p, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def rel(p: Path) -> str:
    """Caminho relativo à raiz do repositório quando possível (o teste usa pastas temporárias)."""
    try:
        return str(Path(p).resolve().relative_to(ROOT))
    except ValueError:
        return str(p)


def separar(s: str) -> list[str]:
    return [x.strip() for x in (s or "").split("|") if x.strip()]


def chave(nome: str) -> str:
    """Nome da plataforma como chave de grupo; "sem nome" fica como está."""
    return SEM_NOME if norm(nome).startswith(SEM_NOME) else norm(nome)


def ler_geracao(id_: str, texto: str, T: list[str]) -> dict:
    """Uma geração do texto livre: início, fim, mãe (elemento de T) e a origem (regra ou excecao)."""
    if (id_, texto) in EXCECOES:
        a, b, m = EXCECOES[(id_, texto)]
        if m != SEM_NOME and m not in T:
            raise ValueError(f"EXCECOES {id_}: {m!r} não está em T {T}")
        return {"inicio": a, "fim": b, "mae": m, "origem": "excecao"}
    for f in FORMAS:
        mm = f.match(texto)
        if mm:
            break
    else:
        raise ValueError(f"id {id_}: geração fora das formas e sem linha em EXCECOES: {texto!r}")
    a = int(mm.group("a"))
    b = int(mm.group("b")) if mm.group("b") and mm.group("b").isdigit() else None
    mt = mm.group("m")
    if chave(mt) == SEM_NOME:
        m = SEM_NOME
    else:
        cand = [t for t in T if chave(t) != SEM_NOME and norm(t) == norm(mt)]  # o nome idêntico vale primeiro
        cand = cand or [t for t in T if chave(t) != SEM_NOME and norm(t) in norm(mt)]
        if len(cand) != 1:
            raise ValueError(f"id {id_}: a mãe {mt!r} casa com {len(cand)} elemento(s) de T {T}; escreva em EXCECOES")
        m = cand[0]
    if b is not None and b < a:
        raise ValueError(f"id {id_}: fim antes do início em {texto!r}")
    return {"inicio": a, "fim": b, "mae": m, "origem": "regra"}


def mae_no_ano(geracoes: list[dict], ano: int) -> str:
    """A mãe do carro com primeiro uso em `ano`."""
    cobre = {chave(g["mae"]) for g in geracoes
             if (g["inicio"] is None or g["inicio"] <= ano) and (g["fim"] is None or ano <= g["fim"])}
    if not cobre:
        return FORA
    if len(cobre) > 1:
        return AMBIGUO
    return cobre.pop()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--geracoes", type=Path, default=CURADOS / "geracoes.csv")
    ap.add_argument("--saida", type=Path, default=OUT)
    a = ap.parse_args(argv)

    entradas = [(r, r["make"].upper(), r["model"].upper()) for r in ler(a.geracoes)]

    geracoes, por_ano, pertenca, usadas = [], [], [], set()
    for r, make, model in entradas:
        i = r["id"]
        T = separar(r["T"])
        gs = []
        for texto in (g.strip() for g in r["geracoes_na_janela"].split(";")):
            if texto:
                g = ler_geracao(i, texto, T)
                usadas.add((i, texto)) if g["origem"] == "excecao" else None
                gs.append(g)
                geracoes.append({"id": i, "make": make, "model": model, "geracao": texto, "inicio": g["inicio"],
                                 "fim": g["fim"], "mae": g["mae"], "chave_mae": chave(g["mae"]), "origem": g["origem"]})
        if not gs:  # nenhuma geração levantada (par não identificável): célula do modelo inteiro, sem grupo
            chaves = []
            for ano in ANOS:
                por_ano.append({"make": make, "model": model, "ano_uso": ano, "membro": INTEIRO,
                                "motivo": "sem gerações levantadas"})
        else:
            chaves = sorted({chave(g["mae"]) for g in gs})
            for ano in ANOS:
                m = mae_no_ano(gs, ano)
                por_ano.append({"make": make, "model": model, "ano_uso": ano, "membro": m if m not in (AMBIGUO, FORA) else "",
                                "motivo": m if m in (AMBIGUO, FORA, SEM_NOME) else "geração"})
        pertenca.append({"id": i, "make": make, "model": model, "maes": " | ".join(chaves)})

    ids = {r["id"] for r, *_ in entradas}
    nao_usadas = sorted(k for k in set(EXCECOES) - usadas if k[0] in ids)
    if nao_usadas:
        sys.exit(f"linhas de EXCECOES que não aparecem no CSV de gerações: {nao_usadas}")

    a.saida.mkdir(parents=True, exist_ok=True)
    for nome, linhas in (("geracoes", geracoes), ("por_ano", por_ano), ("pertenca", pertenca)):
        with open(a.saida / f"{nome}.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, list(linhas[0]))
            w.writeheader()
            w.writerows(linhas)
    unica = [p for p in pertenca if len(separar(p["maes"])) == 1 and p["maes"] != SEM_NOME]
    resumo = {
        "pares": len(pertenca), "geracoes": len(geracoes),
        "geracoes_por_origem": dict(Counter(g["origem"] for g in geracoes)),
        "modelo_inteiro_pertenca_unica": len(unica),
        "par_ano_por_motivo": dict(Counter(x["motivo"] for x in por_ano)),
        "pares_com_alguma_mae_por_geracao": len({(x["make"], x["model"]) for x in por_ano if x["membro"] and
                                                 x["membro"] != SEM_NOME}),
        "anos": [ANOS[0], ANOS[-1]],
        "insumos": {"geracoes": rel(a.geracoes)},
        **metadados(__file__),
    }
    (a.saida / "resumo.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in resumo.items() if k != "insumos"}, ensure_ascii=False,
                     indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
