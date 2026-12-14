"""Tabela fixa de grafias de make × model para a QP1, como código.

Este módulo troca a reconciliação pela publicação mais recente, que vazava sobrevivência, pelos atributos do
momento mais uma tabela fixa que unifica grafias. A regra, sobre make × model e, à parte, sobre make:

- em cada par de anos consecutivos (2006→2007, …, 2024→2025), entre os veículos **presentes nos dois anos** com o
  nome A no primeiro, se ≥ 50 % passam a B no segundo e há ≥ 100 desses veículos, **A → B** (vale a grafia nova);
- fecho transitivo (A → B e B → C dão A → C) e checagem de ciclo (A → B e B → A param o script: não há regra para
  escolher a grafia);
- nome que se divide, sem nenhum destino com ≥ 50 % (o próprio A conta como destino), fica como está e é listado
  com o seu volume no teste; mudanças dispersas (a maioria fica com A) ficam como registradas;
- aplicação: a tabela de make × model primeiro; o par sem regra própria cai na tabela de make (troca só a marca e
  mantém o modelo).

Leituras de execução:
- "o nome do veículo no ano" = o da **última** inspeção dele naquele ano (ano da data do teste);
- "há ≥ 100 desses veículos" = ≥ 100 veículos **que passam a B** (a leitura mais estrita, que implica a outra, ≥ 100
  veículos com A nos dois anos); o script conta quantas regras a leitura frouxa somaria (`abaixo_do_piso`);
- um nome com regra para destinos diferentes em anos diferentes vai à grafia final comum se as cadeias convergem pelo
  fecho; se não convergem, fica como registrado e é listado. Dois destinos do
  mesmo ano que seriam regra (50 % e ≥ 100 cada) a regra não cobre: o script para (`ConflitoDeGrafia`).

Os limiares (50 %, 100 veículos) e o corte por pares de anos são **escolhas próprias**.
"""
from __future__ import annotations

from typing import Hashable

import pandas as pd

LIMIAR_FRACAO = 0.5
LIMIAR_VEICULOS = 100
ANOS = (2006, 2025)

REGRA, ABAIXO_DO_PISO, DIVIDIDO, ESTAVEL = "regra", "abaixo_do_piso", "dividido", "estavel_ou_disperso"


class CicloDeGrafia(ValueError):
    """A → … → A: a tabela não diz qual grafia vale."""


class ConflitoDeGrafia(ValueError):
    """O mesmo nome com regra para destinos diferentes (em anos diferentes)."""


def sql_nome_por_ano(inspecoes: str) -> str:
    """Por veículo e ano da data do teste: make e model **do momento** da última inspeção do ano.

    `inspecoes` = saída de `tcc.balanceamento.sql_inspecoes` (precisa de `make_momento` e `model_momento`). Uma
    inspeção por veículo-dia, então a última do ano é única.
    """
    return f"""
    SELECT vehicle_id, year(test_date) AS ano,
           arg_max({{'make': make_momento, 'model': model_momento}}, test_date) AS nome
    FROM {inspecoes}
    WHERE vehicle_id IS NOT NULL
    GROUP BY 1, 2"""


def sql_transicoes(nome_por_ano: str) -> str:
    """(ano, make_de, model_de, make_para, model_para, veiculos): veículos presentes em `ano` e `ano + 1`, pelo nome
    em cada um (inclusive quem não mudou: é o denominador). Nome com marca ou modelo nulo fica fora."""
    return f"""
    SELECT a.ano, a.nome.make AS make_de, a.nome.model AS model_de, b.nome.make AS make_para,
           b.nome.model AS model_para, count(*) AS veiculos
    FROM {nome_por_ano} a JOIN {nome_por_ano} b ON b.vehicle_id = a.vehicle_id AND b.ano = a.ano + 1
    WHERE a.nome.make IS NOT NULL AND a.nome.model IS NOT NULL
      AND b.nome.make IS NOT NULL AND b.nome.model IS NOT NULL
    GROUP BY ALL"""


def transicoes_por_nivel(trans: pd.DataFrame, nivel: str) -> pd.DataFrame:
    """Colunas (ano, de, para, veiculos) no nível "make_model" (nome = (make, model)) ou "make" (soma sobre os modelos)."""
    if nivel == "make_model":
        de = list(zip(trans["make_de"], trans["model_de"]))
        para = list(zip(trans["make_para"], trans["model_para"]))
        t = pd.DataFrame({"ano": trans["ano"].to_numpy(), "de": de, "para": para, "veiculos": trans["veiculos"]})
    elif nivel == "make":
        t = trans.groupby(["ano", "make_de", "make_para"], as_index=False)["veiculos"].sum()
        t = t.rename(columns={"make_de": "de", "make_para": "para"})
    else:
        raise ValueError(nivel)
    return t.groupby(["ano", "de", "para"], as_index=False, sort=False)["veiculos"].sum()


def classifica(t: pd.DataFrame) -> pd.DataFrame:
    """Uma linha por (ano, de): denominador, maior destino diferente de A, frações e a situação pela regra.

    `t` = (ano, de, para, veiculos), com a linha de quem ficou com A (para == de) inclusive.
    """
    t = t.copy()
    t["fica"] = [d == p for d, p in zip(t["de"], t["para"])]
    den = t.groupby(["ano", "de"], sort=False)["veiculos"].sum().rename("veiculos_nos_dois_anos")
    fica = t[t["fica"]].groupby(["ano", "de"], sort=False)["veiculos"].sum().rename("veiculos_ficam")
    muda = t[~t["fica"]].sort_values("veiculos", ascending=False, kind="stable")
    seg = muda.groupby(["ano", "de"], sort=False).nth(1)  # o 2º maior destino de cada (ano, de)
    if len(seg):
        d = [den[(a, x)] for a, x in zip(seg["ano"], seg["de"])]
        empate = seg[(seg["veiculos"].to_numpy() >= LIMIAR_FRACAO * pd.Series(d).to_numpy())
                     & (seg["veiculos"].to_numpy() >= LIMIAR_VEICULOS)]
        if len(empate):  # dois destinos que seriam regra (50 % e ≥ 100 cada): a regra não diz qual vale
            raise ConflitoDeGrafia(f"dois destinos com ≥ 50 %: {empate[['ano', 'de']].to_dict('records')}")
    top = muda.groupby(["ano", "de"], sort=False).head(1).set_index(["ano", "de"])
    top = top.rename(columns={"para": "maior_destino", "veiculos": "veiculos_maior_destino"})[
        ["maior_destino", "veiculos_maior_destino"]]
    out = pd.concat([den, fica, top], axis=1).reset_index()
    out["veiculos_ficam"] = out["veiculos_ficam"].fillna(0).astype(int)
    out["veiculos_maior_destino"] = out["veiculos_maior_destino"].fillna(0).astype(int)
    out["fracao_fica"] = out["veiculos_ficam"] / out["veiculos_nos_dois_anos"]
    out["fracao_maior_destino"] = out["veiculos_maior_destino"] / out["veiculos_nos_dois_anos"]

    def situacao(r) -> str:
        if r.fracao_maior_destino >= LIMIAR_FRACAO:
            return REGRA if r.veiculos_maior_destino >= LIMIAR_VEICULOS else ABAIXO_DO_PISO
        if r.fracao_fica < LIMIAR_FRACAO:
            return DIVIDIDO  # nenhum destino, nem o próprio A, com ≥ 50 %
        return ESTAVEL

    out["situacao"] = out.apply(situacao, axis=1) if len(out) else pd.Series(dtype=object)
    return out


def regras(classif: pd.DataFrame) -> tuple[dict[Hashable, Hashable], list[dict]]:
    """(A → B, das linhas em situação "regra", conflitos).

    O mesmo A com regra para destinos diferentes em anos diferentes: se as cadeias dos destinos (fecho transitivo pelas
    regras de destino único) terminam na mesma grafia, A vai a ela (não há o que escolher); se terminam em grafias
    diferentes, A **fica como registrado** (sem regra) e entra na lista de conflitos.
    """
    dest: dict = {}
    for r in classif[classif["situacao"] == REGRA].sort_values("ano").itertuples():
        dest.setdefault(r.de, []).append((int(r.ano), r.maior_destino, int(r.veiculos_nos_dois_anos),
                                          int(r.veiculos_maior_destino)))
    mapa = {a: v[0][1] for a, v in dest.items() if len({d for _, d, _, _ in v}) == 1}
    fechado = fecho(mapa)
    conflitos = []
    for a, v in dest.items():
        if a in mapa:
            continue
        finais = {fechado.get(d, d) for _, d, _, _ in v}
        if len(finais) == 1:
            mapa[a] = finais.pop()
        else:
            conflitos += [{"de": a, "ano": ano, "para": d, "final": fechado.get(d, d), "veiculos_nos_dois_anos": n,
                           "veiculos_passam": k} for ano, d, n, k in v]
    return mapa, conflitos


def fecho(mapa: dict[Hashable, Hashable]) -> dict[Hashable, Hashable]:
    """Fecho transitivo: cada nome vai à grafia final da cadeia. Ciclo levanta `CicloDeGrafia`."""
    out = {}
    for a in mapa:
        cadeia, x = [a], mapa[a]
        while x in mapa:
            if x in cadeia:
                raise CicloDeGrafia(" → ".join(map(repr, cadeia + [x])))
            cadeia.append(x)
            x = mapa[x]
        out[a] = x
    return out


def aplica(make, model, tabela_make_model: dict, tabela_make: dict) -> tuple:
    """(make, model) na grafia unificada: a tabela de make × model primeiro; a marca que resulta (a do destino da regra,
    ou a própria, sem regra) passa pela tabela de make, com o modelo mantido.

    Passar também o destino de uma regra de make × model pela tabela de make é leitura de execução: sem
    isso, (MERCEDES, X) → (MERCEDES, Y) ficaria com uma chave e o (MERCEDES, Y) original, que cai na tabela de make, com
    outra: o mesmo modelo em duas chaves.
    """
    make, model = tabela_make_model.get((make, model), (make, model))
    return tabela_make.get(make, make), model


def sql_aplica(tabela: str, make_model: str, make: str) -> str:
    """O mesmo que `aplica`, em SQL: troca `make` e `model` de `tabela` pelas grafias unificadas.

    `make_model` = (make, model, make_final, model_final); `make` = (make, make_final): as tabelas fechadas que
    `scripts/tabela_de_grafias.py` grava em reports/qp1_base/grafias/.
    """
    return f"""
    WITH g1 AS (
        SELECT t.*, coalesce(gm.make_final, t.make) AS __make_1, coalesce(gm.model_final, t.model) AS __model_1
        FROM {tabela} t
        LEFT JOIN {make_model} gm ON gm.make = t.make AND gm.model = t.model)
    SELECT g1.* EXCLUDE (__make_1, __model_1) REPLACE (coalesce(gk.make_final, g1.__make_1) AS make,
                                                       g1.__model_1 AS model)
    FROM g1 LEFT JOIN {make} gk ON gk.make = g1.__make_1"""
