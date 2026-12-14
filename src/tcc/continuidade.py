"""Verificação de continuidade da tradução da árvore de 2018 (critério definido antes da conta).

Executa o critério de decisão da continuidade, fixado antes deste código. Cada constante abaixo cita o item do
critério de onde vem. O que o critério não fixou está marcado **interpretação** no comentário.

Unidade: o **subsistema** da Diretiva (nível 2 da árvore `item_group`). O item legado vai para o subsistema
primário da sua folha pela tabela congelada (`crosswalk_2018_curado.csv`, sha256 em FROZEN_SHA256); o item da
UE vai para o subsistema do seu nó. A era do item é a da árvore do código, não a data.

Métricas por subsistema s e janela (denominador = inspeções do universo na janela; 1 menção por inspeção e s):
  M1 = % com >= 1 item A, M, F ou P de s;  M2 = idem com F, P, M.
Estatística: D_s = ln(taxa_W+1 / taxa_W-1) - ln(taxa_W-1 / taxa_W-2); placebo com viradas falsas em 20/05/2008..2017.
Contínuo se |D_s| <= max(ln 1,20; max |D| dos placebos de s).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

from tcc import crosswalk as cw

# --- mapeamento congelado: o sha256 da tabela que a verificação de continuidade aceita ---------------------
FROZEN_SHA256 = "6498b44b3daa12fd168a0880c39f148c1df5165303c7998046de60d4db93453f"

# --- janelas ("Janelas"): ano móvel que começa em 20/05 --------------------------------------------------------------
VIRADA = 2018                 # troca de árvore em 20/05/2018
INICIO_ANO_MOVEL = "05-20"    # W_k = 20/05/k .. 19/05/(k+1)
PLACEBOS = tuple(range(2008, 2018))  # 10 viradas falsas, todas dentro da era legada
PRIMEIRA_JANELA = min(PLACEBOS) - 2  # 2006: W-2 do placebo de 2008
ULTIMA_JANELA = VIRADA               # W+1 da virada real

# --- métricas ("Métricas") -----------------------------------------------------------------------------------------
TIPOS = {"M1": ("A", "M", "F", "P"), "M2": ("F", "P", "M")}
SECOES_JULGADAS_POR_M2 = {20147: "Visibility", 20385: "Noise, emissions and leaks"}

# --- limiares ("Unidade avaliada", "Limiar") -------------------------------------------------------------------------
PISO_MENCOES_W1 = 10_000
LIMIAR_MINIMO = math.log(1.20)

# --- exclusões nas duas eras ("Universo") ----------------------------------------------------------------------------
SECAO_NAO_TESTADO_LEGADA = 5800
NAO_TESTADO = re.compile(r"not tested|unable to be tested|unable to be completed", re.IGNORECASE)

CONTINUO, CONTINUO_FUNDIDO, DESCONTINUO = "continuo", "continuo_so_fundido", "descontinuo"
APROVADO, APROVADO_EM_PARTE, NAO_CONFIAVEL = "aprovado", "aprovado_em_parte", "nao_confiavel"


# ------------------------------------------------------------------------------------------------------------------
# Classificação dos códigos
# ------------------------------------------------------------------------------------------------------------------
def nao_testado(tree: cw.Tree, test_item_id: int, rfr_desc: str | None) -> bool:
    """Item "not tested": nó do caminho ou descrição casa NAO_TESTADO, ou (legado) seção 5800."""
    if tree.section(test_item_id) == SECAO_NAO_TESTADO_LEGADA:
        return True
    if rfr_desc and NAO_TESTADO.search(rfr_desc):
        return True
    return any(NAO_TESTADO.search(tree.nodes[a].name) for a in tree.ancestors(test_item_id) if a != 0)


def classe_do_codigo(tree: cw.Tree, test_item_id: int, rfr_desc: str | None) -> str:
    """'legado', 'ue', 'grupo_10000', 'nao_testado' ou 'sem_arvore'. Só 'legado' e 'ue' entram nas taxas."""
    sec = tree.section(test_item_id)
    if sec is None:
        return "sem_arvore"
    if sec == cw.NON_COMPONENT:
        return "grupo_10000"
    if nao_testado(tree, test_item_id, rfr_desc):
        return "nao_testado"
    return "ue" if sec >= cw.EU_MIN_ID else "legado"


def subsistema_por_rfr(tree: cw.Tree, det, primario_legado: dict[int, int | None]) -> tuple[dict, dict]:
    """(rfr_id -> subsistema, rfr_id -> classe). `det` = (rfr_id, test_item_id, rfr_desc, ...);
    `primario_legado` = rfr_id -> subsistema primário da folha legada (saída de `crosswalk.map_leaves`)."""
    sub, classe = {}, {}
    for r in det:
        rfr, tid, desc = r[0], r[1], r[2]
        c = classe_do_codigo(tree, tid, desc)
        classe[rfr] = c
        if c == "ue":
            sub[rfr] = tree.subsystem(tid)
        elif c == "legado":
            p = primario_legado.get(rfr, cw.SEM_REGRA)
            if p == cw.SEM_REGRA:   # folha fora do mapeamento (lacuna da tabela): separada no diagnóstico
                classe[rfr] = "legado_sem_regra"
            elif p is None:         # sem_correspondente (ou regra sem alvo): sem subsistema
                classe[rfr] = "legado_sem_alvo"
            else:
                sub[rfr] = p
    return sub, classe


def mapeamento_congelado(tree: cw.Tree, det, rules: dict) -> tuple[dict, dict, list[frozenset[int]]]:
    """(rfr_id -> subsistema, rfr_id -> classe, grupos fundidos) do mapeamento congelado, o mesmo da verificação de continuidade.

    Folha legada (fora do grupo 10000) pelo primário da regra da tabela; folha da UE pelo nó de nível 2.
    Folha sem regra (lacuna da tabela) fica marcada como tal, para não se confundir com sem_correspondente.
    `det` = linhas de item_detail (rfr_id, test_item_id, rfr_desc, ...). Usado pela verificação de continuidade e pelo painel."""
    leaves = [cw.Leaf(r[0], r[1]) for r in det
              if (s := tree.section(r[1])) is not None and s < cw.EU_MIN_ID and s != cw.NON_COMPONENT]
    mapping = cw.map_leaves(leaves, tree, rules)
    primario = {m["rfr_id"]: (cw.SEM_REGRA if m["grade"] == cw.SEM_REGRA else m["eu_subsystem_id"]) for m in mapping}
    sub, classe = subsistema_por_rfr(tree, det, primario)
    return sub, classe, grupos_fundidos(rules)


def subsistemas_com_origem_legada(sub: dict[int, int], classe: dict[int, str]) -> set[int]:
    """Subsistemas que recebem >= 1 folha da árvore legada como primário. O grupo 10000 não conta ("Unidade
    avaliada"); **interpretação:** folha "not tested" também não, porque seus itens não entram na taxa (sem efeito
    no veredito: um subsistema só com essa origem tem 0 menção legada em W-1 e fica abaixo do piso)."""
    return {sub[r] for r, c in classe.items() if c == "legado"}


def grupos_fundidos(rules: dict) -> list[frozenset[int]]:
    """Componentes conexos do grafo {primário ∪ candidatos} das regras `ambiguo` da tabela ("Fusão pré-declarada").
    **Interpretação:** todas as regras `ambiguo` da tabela, literalmente, inclusive as que não resolvem nenhuma folha."""
    par: dict[int, int] = {}

    def raiz(x: int) -> int:
        par.setdefault(x, x)
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    for r in rules.values():
        if r.grade != "ambiguo":
            continue
        raiz(r.eu_subsystem_id)
        for c in r.candidates:
            par[raiz(c)] = raiz(r.eu_subsystem_id)
    comps: dict[int, set[int]] = {}
    for x in list(par):
        comps.setdefault(raiz(x), set()).add(x)
    return sorted((frozenset(v) for v in comps.values()), key=lambda g: min(g))


def metrica_que_julga(secao_ue: int | None) -> str:
    return "M2" if secao_ue in SECOES_JULGADAS_POR_M2 else "M1"


# ------------------------------------------------------------------------------------------------------------------
# SQL (DuckDB)
# ------------------------------------------------------------------------------------------------------------------
def sql_janela(col: str) -> str:
    """Ano k da janela W_k = 20/05/k .. 19/05/(k+1)."""
    return f"(CASE WHEN strftime({col}, '%m-%d') >= '{INICIO_ANO_MOVEL}' THEN year({col}) ELSE year({col}) - 1 END)"


def limites_de_data() -> tuple[str, str]:
    return f"{PRIMEIRA_JANELA}-{INICIO_ANO_MOVEL}", f"{ULTIMA_JANELA + 1}-05-19"


def sql_universo_em_janelas(universo: str) -> str:
    ini, fim = limites_de_data()
    return (f"SELECT test_id, {sql_janela('test_date')} AS janela FROM {universo} "
            f"WHERE test_date BETWEEN DATE '{ini}' AND DATE '{fim}'")


def sql_denominador(universo: str) -> str:
    return f"SELECT janela, count(*) AS n_insp FROM ({sql_universo_em_janelas(universo)}) GROUP BY 1"


def sql_mencoes(itens: str, universo: str, rfr_unidade: str) -> str:
    """Inspeções com menção por (janela, unidade) nas duas métricas. `rfr_unidade` = (rfr_id, unidade): um rfr pode
    ir a várias unidades (o subsistema e o grupo fundido que o contém). Contagem distinta de test_id = 1 menção."""
    m1 = ", ".join(f"'{t}'" for t in TIPOS["M1"])
    m2 = ", ".join(f"'{t}'" for t in TIPOS["M2"])
    return f"""
    SELECT u.janela, m.unidade,
           count(DISTINCT i.test_id) FILTER (WHERE i.rfr_type_code IN ({m1})) AS n_m1,
           count(DISTINCT i.test_id) FILTER (WHERE i.rfr_type_code IN ({m2})) AS n_m2
    FROM {itens} i
    JOIN {rfr_unidade} m USING (rfr_id)
    JOIN ({sql_universo_em_janelas(universo)}) u USING (test_id)
    GROUP BY ALL"""


def sql_diagnostico(itens: str, universo: str, rfr_classe: str) -> str:
    """Itens por (janela, classe do código, tipo): quanto sai por grupo 10000, not tested, código sem lookup."""
    return f"""
    SELECT u.janela, coalesce(c.classe, 'sem_lookup') AS classe, i.rfr_type_code, count(*) AS n_itens
    FROM {itens} i
    LEFT JOIN {rfr_classe} c USING (rfr_id)
    JOIN ({sql_universo_em_janelas(universo)}) u USING (test_id)
    GROUP BY ALL"""


# ------------------------------------------------------------------------------------------------------------------
# Estatística e veredito
# ------------------------------------------------------------------------------------------------------------------
def salto(taxas: dict[int, float], virada: int) -> float | None:
    """D = ln(t_{v} / t_{v-1}) - ln(t_{v-1} / t_{v-2}), com t_k a taxa da janela W_k. None se alguma taxa falta ou é 0."""
    try:
        a, b, c = taxas[virada - 2], taxas[virada - 1], taxas[virada]
    except KeyError:
        return None
    if min(a, b, c) <= 0:
        return None
    return math.log(c / b) - math.log(b / a)


def limiar(placebos: list[float | None]) -> float:
    """max(ln 1,20; max |D| dos placebos definidos).
    **Interpretação:** placebo indefinido (taxa 0 numa janela) é ignorado (conservador, só baixa o limiar; a contagem
    sai em `placebos_indef_*` e em `avaliados_com_placebo_indefinido` do resumo)."""
    return max([LIMIAR_MINIMO] + [abs(p) for p in placebos if p is not None])


@dataclass
class Teste:
    """Resultado de uma unidade (subsistema ou grupo) numa métrica."""
    d: float | None
    placebos: dict[int, float | None]
    limiar: float
    continuo: bool | None   # None se D indefinido

    @property
    def placebos_indefinidos(self) -> int:
        return sum(p is None for p in self.placebos.values())


def testar(taxas: dict[int, float]) -> Teste:
    d = salto(taxas, VIRADA)
    pl = {v: salto(taxas, v) for v in PLACEBOS}
    lim = limiar(list(pl.values()))
    return Teste(d, pl, lim, None if d is None else abs(d) <= lim)


def veredito(sub_continuo: bool | None, grupo_continuo: bool | None) -> str:
    """**Interpretação:** D indefinido (taxa 0 em W-2 ou W+1) não é contínuo; o subsistema ainda pode passar pelo
    grupo fundido. Com o piso de 10 mil menções em W-1, só W+1 = 0 é plausível, e aí é ruptura."""
    if sub_continuo:
        return CONTINUO
    if grupo_continuo:
        return CONTINUO_FUNDIDO
    return DESCONTINUO


def leitura(julga: str, m1_continuo: bool | None, m2_continuo: bool | None) -> str:
    """"Leitura da métrica que não julga": só descreve, não entra no veredito."""
    if julga == "M1":
        if m1_continuo and m2_continuo is False:
            return "componente certo, regime de severidade mudou: presença cruza 2018; falha exige efeito de era"
        return ""
    if m1_continuo is False:
        return "M1 descontínua é o esperado nesta seção; não conta contra o crosswalk"
    return ""


def decidir(avaliados: list[tuple[str, int, str]]) -> dict:
    """"O que cada resultado decide". `avaliados` = (unidade, peso W-1 pela métrica que julga, veredito).

    **Interpretação:** peso >= 90 % mas algum dos 20 maiores descontínuo não cabe na 1ª linha da tabela e cai na 2ª
    (a faixa 70–90 % só é dita para o caso sem essa condição); o resultado grava `caso_fora_da_tabela` = True.
    """
    tot = sum(p for _, p, _ in avaliados)
    ok = sum(p for _, p, v in avaliados if v in (CONTINUO, CONTINUO_FUNDIDO))
    share = ok / tot if tot else float("nan")
    top = sorted(avaliados, key=lambda a: (-a[1], a[0]))[:20]
    desc_top = [u for u, _, v in top if v == DESCONTINUO]
    fora = False
    if share >= 0.90 and not desc_top:
        dec = APROVADO
    elif share >= 0.70:
        dec = APROVADO_EM_PARTE
        fora = share >= 0.90
    else:
        dec = NAO_CONFIAVEL
    return {"peso_total": tot, "peso_continuo_ou_fundido": ok, "fracao_peso_continuo": share,
            "top20": [u for u, _, _ in top], "top20_descontinuos": desc_top, "decisao": dec,
            "caso_fora_da_tabela": fora}


# ------------------------------------------------------------------------------------------------------------------
# Avaliação de todas as unidades
# ------------------------------------------------------------------------------------------------------------------
def unidade_sub(s: int) -> str:
    return f"s{s}"


def unidade_grupo(i: int) -> str:
    return f"g{i}"


def taxas(n_insp: dict[int, int], mencoes: dict[int, int]) -> dict[int, float]:
    """Taxa por janela (fração); janela sem menção tem taxa 0."""
    return {k: mencoes.get(k, 0) / n for k, n in n_insp.items() if n}


@dataclass
class Subsistema:
    id: int
    nome: str
    secao: int | None
    secao_nome: str


def avaliar(n_insp: dict[int, int], mencoes: dict[tuple[str, str], dict[int, int]],
            subsistemas: list[Subsistema], grupos: list[frozenset[int]], origem: set[int]) -> tuple[list, list]:
    """(linhas por subsistema, linhas por grupo). `mencoes[(unidade, 'M1'|'M2')][janela]` = inspeções com menção."""
    w1 = VIRADA - 1
    grupo_de = {s: i for i, g in enumerate(grupos) for s in g}
    secao_de = {s.id: s.secao for s in subsistemas}
    tg = {}
    linhas_g = []
    for i, g in enumerate(grupos):
        julgas = {metrica_que_julga(secao_de.get(s)) for s in g}
        if len(julgas) != 1:  # não acontece no mapeamento congelado; se acontecer, o critério não diz o que fazer
            raise ValueError(f"grupo {sorted(g)} mistura subsistemas julgados por M1 e por M2")
        u = unidade_grupo(i)
        tg[i] = {m: testar(taxas(n_insp, mencoes.get((u, m), {}))) for m in ("M1", "M2")}
        linhas_g.append({"unidade": u, "membros": sorted(g), "julga": julgas.pop(), "testes": tg[i],
                         "mencoes_w1": {m: mencoes.get((u, m), {}).get(w1, 0) for m in ("M1", "M2")}})
    linhas = []
    for s in subsistemas:
        u = unidade_sub(s.id)
        julga = metrica_que_julga(s.secao)
        t = {m: testar(taxas(n_insp, mencoes.get((u, m), {}))) for m in ("M1", "M2")}
        peso = mencoes.get((u, julga), {}).get(w1, 0)
        if s.id not in origem:
            status = "novo_em_2018"
        elif peso < PISO_MENCOES_W1:
            status = "abaixo_do_piso"
        else:
            status = "avaliado"
        gi = grupo_de.get(s.id)
        g_cont = tg[gi][julga].continuo if gi is not None else None
        v = veredito(t[julga].continuo, g_cont) if status == "avaliado" else ""
        linhas.append({"sub": s, "unidade": u, "julga": julga, "status": status, "peso": peso, "testes": t,
                       "grupo": unidade_grupo(gi) if gi is not None else "", "grupo_continuo": g_cont,
                       "veredito": v, "leitura": leitura(julga, t["M1"].continuo, t["M2"].continuo)
                       if status == "avaliado" else ""})
    return linhas, linhas_g
