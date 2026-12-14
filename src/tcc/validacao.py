"""Partição e seleção de amostra da comparação de técnicas da QP1 (critério da QP1).

Sorteio de carros (QP1): o balde 0–99 do carro sai do md5 do vehicle_id, e não do `hash()` do DuckDB,
que não promete estabilidade entre versões. Um carro nunca cruza os lados.

A que período pertence um intervalo: ao do **ano da inspeção que o fecha** (`test_date_fim`),
quando o rótulo passa a existir. As variáveis continuam medidas na inspeção que abre. Assim nenhum exemplo de
treino traz rótulo posterior ao corte.

Conjuntos, por balde do carro × ano que fecha:

    conjunto              baldes   ano que fecha   uso
    subcoorte (base)      0–9      até 2020        ajuste da base; curva de aprendizado com 1, 2, 5 e 10 baldes (0..k−1)
    ajuste (variante)     0–69     até 2020        a variante soma à subcoorte os positivos do alvo dos baldes 0–69 fora dela
    validação interna     70–79    até 2020        nunca entra em ajuste: hiperparâmetros e escolha da subcoorte do boosting
    calibração            0–79     2021–2022       recalibração; não escolhe nada
    teste                 80–99    2023–2025       nunca reamostrado

Os baldes 0–79 em 2023–2025 e os 80–99 antes de 2023 não pertencem a conjunto nenhum ("fora").

Origem temporal: os anos acima são os da origem principal
(a configuração base). A sensibilidade roda a mesma partição de carros com outros anos, as origens A e B de `ORIGENS`; `conjunto`
e `sql_conjunto` recebem a origem e, sem ela, usam a principal (`TREINO_ATE`, `CALIBRACAO`, `TESTE`), como antes.

Variante com *undersampling* (só nos alvos por subsistema): a subcoorte de k baldes (0..k−1) mais
**todos os positivos do alvo** nos baldes 0–69 fora dela. Um negativo de fora da subcoorte é selecionado com
probabilidade conhecida `w = k / 70`; o positivo, com probabilidade 1. Logo as chances na amostra são as da população
divididas por `w`, e a correção é somar `log w` ao log-odds (logística) ou, o mesmo em probabilidade,
`q = p / (p + (1 − p) / w)` (*boosting*; He et al. 2014). Aplica-se **antes** da calibração. Fithian & Hastie (2014)
para a correção com probabilidade de seleção conhecida; Elkan (2001, Teorema 2) e Dal Pozzolo et al. (2015) para a
mesma fórmula escrita com a fração de negativos mantida.

Unidade-alvo: uma unidade só entra nos intervalos em que **existe nas duas pontas**: cruza
2018, ou as duas inspeções são da árvore da Diretiva (a partir de 20/05/2018). Para quem cruza, todo intervalo serve.

"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

BALDES = 100
TREINO_ATE = 2020
CALIBRACAO = (2021, 2022)
TESTE = (2023, 2025)

BALDES_TESTE = range(80, 100)  # 20 % dos carros, só no teste
BALDES_VALIDACAO_INTERNA = range(70, 80)  # só nos anos de treino; nunca em ajuste
BALDES_AJUSTE = range(0, 70)  # de onde saem a subcoorte e os positivos da variante
BALDES_CALIBRACAO = range(0, 80)  # a calibração é inteira, baldes 0–79
SUBCOORTES = (1, 2, 5, 10)  # pontos da curva e tamanhos da subcoorte do boosting
SUBCOORTE_BASE = 10  # baldes 0–9

CONJUNTOS = ("treino", "validacao_interna", "calibracao", "teste", "fora")


@dataclass(frozen=True)
class Origem:
    """Um corte no tempo da QP1: treino até `treino_ate`, recalibração nos anos de `calibracao` e teste nos de
    `teste` (anos da inspeção que fecha o intervalo). Os períodos são contíguos e não se sobrepõem."""
    nome: str
    treino_ate: int
    calibracao: tuple[int, int]
    teste: tuple[int, int]

    def __post_init__(self):
        c0, c1 = self.calibracao
        t0, t1 = self.teste
        if not (c0 == self.treino_ate + 1 and c0 <= c1 and t0 == c1 + 1 and t0 <= t1):
            raise ValueError(f"origem {self.nome}: períodos não contíguos ({self.treino_ate}, {self.calibracao}, "
                             f"{self.teste})")

    def descreve(self) -> dict:
        return {"nome": self.nome, "treino_ate": self.treino_ate, "calibracao": list(self.calibracao),
                "teste": list(self.teste)}


# Sensibilidade à origem temporal (critério fixado antes da conta): a principal é a da
# configuração base; A e B são as origens da sensibilidade, com o mesmo tamanho de cada período (escolha própria, como os anos da
# principal)
ORIGENS = {o.nome: o for o in (Origem("principal", TREINO_ATE, CALIBRACAO, TESTE),
                               Origem("A", 2017, (2018, 2019), (2020, 2022)),
                               Origem("B", 2018, (2019, 2020), (2021, 2023)))}
PRINCIPAL = ORIGENS["principal"]


def origem_por_nome(nome: str) -> Origem:
    """A origem pelo nome (`ORIGENS`)."""
    if nome not in ORIGENS:
        raise ValueError(f"origem {nome!r} fora de {list(ORIGENS)}")
    return ORIGENS[nome]


def sql_balde(col: str = "vehicle_id") -> str:
    """Balde 0–99 do carro, estável: os 8 primeiros dígitos hexadecimais do md5 do id, módulo 100."""
    return f"(CAST(('0x' || left(md5(CAST({col} AS VARCHAR)), 8)) AS UBIGINT) % {BALDES})"


def e_balde_de_teste(balde: int) -> bool:
    return balde in BALDES_TESTE


def ano_do_intervalo(test_date_fim) -> np.ndarray:
    """Ano a que o intervalo pertence: o da inspeção que o fecha."""
    return np.asarray(test_date_fim, dtype="datetime64[D]").astype("datetime64[Y]").astype(int) + 1970


def conjunto(balde, ano_fim, origem: Origem | None = None) -> np.ndarray:
    """Conjunto de cada intervalo, pelo balde do carro e pelo ano da inspeção que fecha (tabela do docstring), nos anos
    da `origem` (padrão: a principal)."""
    o = origem or PRINCIPAL
    b, a = np.asarray(balde), np.asarray(ano_fim)
    treino_ano = a <= o.treino_ate
    out = np.full(b.shape, "fora", dtype=object)
    out[treino_ano & (b < BALDES_VALIDACAO_INTERNA.start)] = "treino"
    out[treino_ano & (b >= BALDES_VALIDACAO_INTERNA.start) & (b < BALDES_VALIDACAO_INTERNA.stop)] = "validacao_interna"
    out[(a >= o.calibracao[0]) & (a <= o.calibracao[1]) & (b < BALDES_CALIBRACAO.stop)] = "calibracao"
    out[(a >= o.teste[0]) & (a <= o.teste[1]) & (b >= BALDES_TESTE.start)] = "teste"
    return out


def sql_conjunto(balde: str, ano_fim: str, origem: Origem | None = None) -> str:
    """O mesmo que `conjunto`, em SQL (`balde` e `ano_fim` são expressões inteiras)."""
    o = origem or PRINCIPAL
    v0, v1 = BALDES_VALIDACAO_INTERNA.start, BALDES_VALIDACAO_INTERNA.stop
    return f"""(CASE
        WHEN {ano_fim} <= {o.treino_ate} AND {balde} < {v0} THEN 'treino'
        WHEN {ano_fim} <= {o.treino_ate} AND {balde} >= {v0} AND {balde} < {v1} THEN 'validacao_interna'
        WHEN {ano_fim} BETWEEN {o.calibracao[0]} AND {o.calibracao[1]} AND {balde} < {BALDES_CALIBRACAO.stop}
            THEN 'calibracao'
        WHEN {ano_fim} BETWEEN {o.teste[0]} AND {o.teste[1]} AND {balde} >= {BALDES_TESTE.start} THEN 'teste'
        ELSE 'fora' END)"""


def baldes_subcoorte(k: int) -> range:
    """Os k baldes da subcoorte: 0..k−1, aninhados (a de 1 balde está dentro da de 2, e assim por diante)."""
    if k not in SUBCOORTES:
        raise ValueError(f"subcoorte de {k} baldes fora de {SUBCOORTES}.")
    return range(k)


def peso_selecao(k: int) -> float:
    """w: probabilidade de seleção de um negativo do ajuste (baldes 0–69) na variante com subcoorte de k baldes."""
    baldes_subcoorte(k)
    return k / len(BALDES_AJUSTE)


def selecao_variante(balde, y, k: int) -> np.ndarray:
    """Máscara da amostra da variante, entre intervalos de treino: subcoorte de k baldes + positivos dos baldes 0–69.

    Só faz sentido sobre intervalos do conjunto "treino" (anos até 2020); a validação interna (70–79) nunca entra.
    """
    b, yy = np.asarray(balde), np.asarray(y).astype(bool)
    sub = b < baldes_subcoorte(k).stop
    return sub | (yy & (b < BALDES_AJUSTE.stop))


def corrige_log_odds(eta_s: np.ndarray, w: float) -> np.ndarray:
    """Log-odds do modelo ajustado na variante → log-odds na população: soma `log w`."""
    return np.asarray(eta_s, dtype=float) + np.log(w)


def corrige_q(p_s: np.ndarray, w: float) -> np.ndarray:
    """A mesma correção em probabilidade, como no *boosting*: q = p / (p + (1 − p) / w) (He et al. 2014)."""
    p_s = np.asarray(p_s, dtype=float)
    return p_s / (p_s + (1 - p_s) / w)


def existe_nas_duas_pontas(cruza_2018: bool, taxonomia_ini, taxonomia_fim) -> np.ndarray:
    """A unidade existe nas duas pontas do intervalo (definição de existência em tcc.painel).

    `taxonomia_*` = 'legada'/'diretiva', ou booleano "é da Diretiva".
    """
    ini, fim = np.asarray(taxonomia_ini), np.asarray(taxonomia_fim)
    if cruza_2018:
        return np.ones(ini.shape, dtype=bool)
    dir_ = lambda t: t if t.dtype == bool else (t == "diretiva")  # noqa: E731
    return dir_(ini) & dir_(fim)


def sql_existe_nas_duas_pontas(cruza_2018: bool, taxonomia_ini: str = "taxonomia_ini",
                               taxonomia_fim: str = "taxonomia_fim") -> str:
    """O mesmo que `existe_nas_duas_pontas`, em SQL."""
    if cruza_2018:
        return "true"
    return f"({taxonomia_ini} = 'diretiva' AND {taxonomia_fim} = 'diretiva')"


def nivel_bonferroni(m: int, alfa: float = 0.05) -> float:
    """Nível do IC com a correção de Bonferroni para m comparações (Dunn 1961)."""
    if m < 1:
        raise ValueError("m precisa ser >= 1")
    return 1 - alfa / m


def corrige_probabilidade(p_s: np.ndarray, beta: float) -> np.ndarray:
    """Leva a probabilidade de um modelo treinado com undersampling de volta à taxa de base original.

    Com `beta` = fração dos negativos mantida, p = beta·p_s / (beta·p_s − p_s + 1) (Dal Pozzolo et al.
    2015). É o Teorema 2 de Elkan (2001) escrito com a razão de amostragem; na variante com *undersampling*, beta = w e a
    fórmula coincide com `corrige_q`.
    """
    p_s = np.asarray(p_s, dtype=float)
    return beta * p_s / (beta * p_s - p_s + 1)
