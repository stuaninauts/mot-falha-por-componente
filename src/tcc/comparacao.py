"""Métricas, incerteza e a regra de decisão do critério da QP1, como código.

- **Métrica que decide:** Brier escalonado contra o piso, `1 − BS/BS_piso`, fora da amostra (Brier 1950; Murphy 1973).
  Ao lado, sem decidir: log-loss, Brier escalonado contra o nulo (taxa constante) e calibração por faixa de idade.
- **Onde se mede:** no conjunto de todos os modelos de carro (os 500 maiores de 2006–2020) e na faixa 101–500;
  "global" em "onde se mede" quer dizer todos os modelos, não o alvo global.
  O estrato "modelos novos" do teste é descritivo e não entra na regra.
- **Incerteza e margem**: para cada par, Δskill = (BS_j − BS_i) / BS_piso (o quanto i ganha de j em
  pontos de skill), com BS_piso **recalculado em cada réplica** do *bootstrap* e no mesmo recorte. *Bootstrap* de
  veículos (Field & Welsh 2007): o veículo é a unidade reamostrada, com todos os seus intervalos. O IC é o **normal com
  erro-padrão do bootstrap** (Efron & Tibshirani 1993): no nível de Bonferroni, com m na casa de 100, o percentil pediria
  quantis de 0,025 %, que só se estimam com dezenas de milhares de réplicas (o percentil também é gravado, para
  conferência; **escolha própria**). Nível 95 % no alvo global; nos alvos por subsistema, 1 − 0,05/m, m = alvos por
  subsistema com avaliação confiável e com modelo (Bonferroni; Dunn 1961).
  **i supera j só se o limite inferior do IC de Δskill passa de `MARGEM` = 0,01** (1 ponto de skill; teste unilateral a
  2,5 % no global). Com milhões de carros, "o IC exclui zero" não decide: quase sempre o mais complexo "ganharia". A margem
  é **escolha própria**.
- **Regra de decisão** (`decide`, com a margem acima): em cada recorte, sai todo candidato superado
  por **algum** outro; entre os que sobram, fica o mais simples pela `ORDEM`. **Inspirado** no conjunto de confiança de
  modelos de Hansen, Lunde & Nason (2011), [10.3982/ECTA5771](https://doi.org/10.3982/ECTA5771), mas não é o procedimento
  deles (lá a eliminação é sequencial, com teste conjunto): aqui os testes são par a par, sem ajuste entre os pares:
  **escolha própria**. Depois, a faixa 101–500: com ≥ 200 falhas no teste, fica o mais simples entre o
  escolhido em todos os modelos e o da faixa; com menos, a faixa não decide e sai marcada. "A idade basta" só quando o piso
  é o escolhido final, depois dos dois recortes.
- **Marcas da verificação logo depois do sorteio**: "base sem positivo" = nenhum positivo na subcoorte da
  base (só a base sai; piso e variante competem); "sem modelo" = nenhum positivo nos baldes 0–69 (o alvo inteiro sai);
  "sem avaliação confiável" = menos de 200 falhas no teste (Collins et al. 2016; Van Calster et al. 2019).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.stats import norm

from tcc.validacao import nivel_bonferroni  # noqa: F401 (o nível do IC mora com a partição)

LIMIAR_FALHAS_TESTE = 200
MARGEM = 0.01  # 1 ponto de skill (Δ do Brier escalonado contra o piso)
EPS = 1e-12  # só para a log-loss não ir a infinito numa previsão 0 ou 1

# Candidatos, do mais simples ao mais complexo (critério da QP1): técnica primeiro, e dentro de cada
# técnica a base (sem reamostrar) antes da variante.
ORDEM = ("piso", "logistica", "logistica_var", "landmark", "landmark_var", "xgboost", "xgboost_var")
TECNICA = {c: c.removesuffix("_var") for c in ORDEM}


def sigmoide(eta: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-np.clip(np.asarray(eta, dtype=float), -500, 500)))


def logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS)
    return np.log(p / (1 - p))


def brier(y, p) -> float:
    y, p = np.asarray(y, dtype=float), np.asarray(p, dtype=float)
    return float(np.mean((p - y) ** 2))


def log_loss(y, p) -> float:
    y, p = np.asarray(y, dtype=float), np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log1p(-p)))


def escalonado(bs: float, bs_ref: float) -> float:
    """Brier escalonado contra uma referência: 1 − BS/BS_ref. Positivo = melhor que a referência."""
    return 1 - bs / bs_ref


@dataclass
class Soma:
    """Acumulador por blocos (previsão balde a balde): n, positivos, soma de p, soma do erro quadrático, soma da log-loss."""
    n: int = 0
    pos: float = 0.0
    soma_p: float = 0.0
    soma_sq: float = 0.0
    soma_ll: float = 0.0

    def add(self, y, p):
        y, p = np.asarray(y, dtype=float), np.asarray(p, dtype=float)
        pc = np.clip(p, EPS, 1 - EPS)
        self.n += len(y)
        self.pos += y.sum()
        self.soma_p += p.sum()
        self.soma_sq += ((p - y) ** 2).sum()
        self.soma_ll += -(y * np.log(pc) + (1 - y) * np.log1p(-pc)).sum()

    def resumo(self) -> dict:
        n = max(self.n, 1)
        return {"n": self.n, "positivos": int(self.pos), "taxa_observada": self.pos / n, "p_medio": self.soma_p / n,
                "brier": self.soma_sq / n, "log_loss": self.soma_ll / n}


def calibracao_por_faixa(idade, y, p, cortes) -> list[dict]:
    """Por faixa de idade [c_i, c_{i+1}): n, positivos, taxa observada, p médio e razão observado/esperado."""
    idade, y, p = np.asarray(idade), np.asarray(y, dtype=float), np.asarray(p, dtype=float)
    lim = list(cortes) + [np.inf]
    out = []
    for lo, hi in zip(lim[:-1], lim[1:]):
        m = (idade >= lo) & (idade < hi)
        n = int(m.sum())
        o, e = (float(y[m].mean()), float(p[m].mean())) if n else (np.nan, np.nan)
        out.append({"faixa_idade": f"{lo:g}–{hi - 1:g}" if np.isfinite(hi) else f"{lo:g}+", "n": n,
                    "positivos": int(y[m].sum()), "taxa_observada": o, "p_medio": e,
                    "razao_o_e": o / e if n and e > 0 else np.nan})
    return out


# ---------------------------------------------------------------------------------------------------------------------
# Recalibração em 2021–22 (critério da QP1; Steyerberg et al. 2004; Janssen et al. 2008): logística no log-odds
# ---------------------------------------------------------------------------------------------------------------------
def recalibra_ajusta(eta, y, iteracoes: int = 50) -> tuple[float, float]:
    """(a, b) de logit P(y=1) = a + b·eta, por Newton–Raphson (dois parâmetros; sem penalização).

    Previsão constante (o nulo): só o intercepto se ajusta (b = 1), e a previsão vira a taxa da calibração.
    """
    eta, y = np.asarray(eta, dtype=float), np.asarray(y, dtype=float)
    if np.ptp(eta) < 1e-12:
        return float(logit(np.array([y.mean()]))[0] - eta[0]), 1.0
    def ll(a_, b_):
        z = a_ + b_ * eta
        return float(np.sum(y * z - np.logaddexp(0, z)))

    a, b = 0.0, 1.0
    atual = ll(a, b)
    for _ in range(iteracoes):
        p = sigmoide(a + b * eta)
        w = p * (1 - p)
        g = np.array([np.sum(y - p), np.sum((y - p) * eta)])
        h = np.array([[w.sum(), (w * eta).sum()], [(w * eta).sum(), (w * eta * eta).sum()]])
        passo = np.linalg.lstsq(h + 1e-9 * np.eye(2), g, rcond=None)[0]
        t = 1.0  # Newton amortecido: corta o passo até a verossimilhança subir
        while t > 1e-8 and ll(a + t * passo[0], b + t * passo[1]) < atual:
            t /= 2
        a, b = a + t * passo[0], b + t * passo[1]
        novo = ll(a, b)
        if abs(novo - atual) < 1e-10 * max(1.0, abs(atual)) or np.max(np.abs(t * passo)) < 1e-10:
            break
        atual = novo
    return float(a), float(b)


def recalibra_aplica(eta, a: float, b: float) -> np.ndarray:
    return sigmoide(a + b * np.asarray(eta, dtype=float))


# ---------------------------------------------------------------------------------------------------------------------
# Bootstrap de veículos
# ---------------------------------------------------------------------------------------------------------------------
def agrega_por_veiculo(vehicle_id, erro_quadratico: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(ids únicos, soma do erro quadrático por veículo e candidato (V×C), intervalos por veículo)."""
    ids, inv = np.unique(np.asarray(vehicle_id), return_inverse=True)
    sq = np.atleast_2d(np.asarray(erro_quadratico, dtype=float).T).T
    s = np.zeros((len(ids), sq.shape[1]))
    for c in range(sq.shape[1]):
        s[:, c] = np.bincount(inv, weights=sq[:, c], minlength=len(ids))
    return ids, s, np.bincount(inv, minlength=len(ids)).astype(float)


def bootstrap_brier(soma: np.ndarray, n_v: np.ndarray, replicas: int, semente: int = 0) -> np.ndarray:
    """Brier por réplica e candidato (B×C), reamostrando veículos com reposição (multinomial, o bootstrap exato).

    `soma` (V×C) e `n_v` (V) vêm de `agrega_por_veiculo`. A mesma semente dá as mesmas réplicas para qualquer alvo com
    os mesmos veículos: as réplicas se compartilham entre alvos e regiões.
    """
    rng = np.random.default_rng(semente)
    V = len(n_v)
    out = np.empty((replicas, soma.shape[1]))
    for r in range(replicas):
        cont = np.bincount(rng.integers(0, V, V), minlength=V).astype(float)
        out[r] = (cont @ soma) / (cont @ n_v)
    return out


def _ic_normal(d: float, dr: np.ndarray, nivel: float) -> dict:
    ep = float(np.std(dr, ddof=1))
    z = norm.ppf(1 - (1 - nivel) / 2)
    q = np.quantile(dr, [(1 - nivel) / 2, 1 - (1 - nivel) / 2])
    return {"ep_bootstrap": ep, "ic_inf": d - z * ep, "ic_sup": d + z * ep,
            "ic_percentil_inf": float(q[0]), "ic_percentil_sup": float(q[1]), "nivel": nivel}


def ic_diferenca(bs: np.ndarray, reps: np.ndarray, i: int, j: int, nivel: float) -> dict:
    """IC da diferença de Brier BS_i − BS_j (só descreve; quem decide é `ic_dskill`)."""
    d = float(bs[i] - bs[j])
    return {"diferenca": d, **_ic_normal(d, reps[:, i] - reps[:, j], nivel)}


def ic_dskill(bs: np.ndarray, reps: np.ndarray, i: int, j: int, piso: int, nivel: float) -> dict:
    """IC de Δskill = (BS_j − BS_i) / BS_piso, o ganho de i sobre j em pontos de skill.

    BS_piso é recalculado em cada réplica (a coluna `piso` das mesmas réplicas, no mesmo recorte). Positivo = i melhor.
    """
    d = float((bs[j] - bs[i]) / bs[piso])
    return {"dskill": d, **_ic_normal(d, (reps[:, j] - reps[:, i]) / reps[:, piso], nivel)}


# ---------------------------------------------------------------------------------------------------------------------
# Tabela de decisão
# ---------------------------------------------------------------------------------------------------------------------
def supera(bs: np.ndarray, reps: np.ndarray, i: int, j: int, piso: int, nivel: float, margem: float = MARGEM) -> bool:
    """i supera j: o limite inferior do IC de Δskill = (BS_j − BS_i)/BS_piso passa de `margem`."""
    return ic_dskill(bs, reps, i, j, piso, nivel)["ic_inf"] > margem


def _piso(nomes: list[str]) -> int:
    if "piso" not in nomes:
        raise ValueError(f"sem o piso, não há Δskill: {nomes}")
    return list(nomes).index("piso")


def sobreviventes(nomes: list[str], bs: np.ndarray, reps: np.ndarray, nivel: float, margem: float = MARGEM) -> list[str]:
    """Os candidatos que nenhum outro supera (pela margem), na ordem de `nomes`."""
    n, p = len(nomes), _piso(nomes)
    return [nomes[j] for j in range(n)
            if not any(supera(bs, reps, i, j, p, nivel, margem) for i in range(n) if i != j)]


def escolhe(nomes: list[str], bs: np.ndarray, reps: np.ndarray, nivel: float, margem: float = MARGEM) -> str:
    """O mais simples entre os não superados (com a margem acima). `nomes` na ORDEM."""
    return sobreviventes(nomes, bs, reps, nivel, margem)[0]


def pares(nomes: list[str], bs: np.ndarray, reps: np.ndarray, nivel: float, margem: float = MARGEM) -> list[dict]:
    """Estimativa e IC de Δskill de **todos** os pares (simples, complexo), e quem supera quem."""
    p = _piso(nomes)
    out = []
    for i in range(len(nomes)):
        for j in range(i + 1, len(nomes)):
            ic = ic_dskill(bs, reps, j, i, p, nivel)  # ganho do mais complexo sobre o mais simples
            out.append({"simples": nomes[i], "complexo": nomes[j], **ic, "margem": margem,
                        "complexo_supera": ic["ic_inf"] > margem, "simples_supera": ic["ic_sup"] < -margem,
                        **{f"brier_{k}": v for k, v in ic_diferenca(bs, reps, i, j, nivel).items()
                           if k in ("diferenca", "ic_inf", "ic_sup")}})
    return out


def decide(nomes: list[str], regioes: dict[str, tuple[np.ndarray, np.ndarray]], nivel: float,
           faixa_confiavel: bool = True, margem: float = MARGEM) -> dict:
    """Aplica a regra. `regioes` = {"todos": (bs, reps), "faixa_101_500": (bs, reps)}, mesmas colunas, na ORDEM.

    `faixa_confiavel` = a faixa 101–500 tem ≥ 200 falhas no teste neste alvo; se não, ela não decide.
    """
    if [c for c in ORDEM if c in nomes] != list(nomes) or "piso" not in nomes:
        raise ValueError(f"candidatos fora da ordem do critério, ou sem o piso: {nomes}")
    sob = {r: sobreviventes(nomes, bs, reps, nivel, margem) for r, (bs, reps) in regioes.items()}
    et = sob["todos"][0]
    ef = sob["faixa_101_500"][0] if "faixa_101_500" in sob else None
    usa_faixa = ef is not None and faixa_confiavel
    escolhido = min(et, ef, key=nomes.index) if usa_faixa else et
    if escolhido == "piso":
        regra = "o piso sobra e é o mais simples: a idade basta"
    elif not usa_faixa:
        regra = "o mais simples dos não superados em todos os modelos (a faixa 101–500 não decide neste alvo)"
    elif et == ef:
        regra = "o mais simples dos não superados, o mesmo em todos os modelos e na faixa 101–500"
    else:
        regra = "escolhidos diferentes em todos os modelos e na faixa 101–500: fica o mais simples dos dois"
    return {"escolhido_todos": et, "escolhido_faixa_101_500": ef, "faixa_decide": usa_faixa,
            "sobreviventes_todos": ";".join(sob["todos"]),
            "sobreviventes_faixa_101_500": ";".join(sob.get("faixa_101_500", [])), "escolhido": escolhido,
            "tecnica_escolhida": TECNICA[escolhido], "regra": regra, "nivel": nivel, "margem_dskill": margem}


def marcas(positivos_base: int | None, positivos_0_69: int | None, positivos_teste: int | None) -> dict:
    """Marcas por código, da contagem no painel; None = recorte não contado."""
    return {"base_sem_positivo": None if positivos_base is None else positivos_base == 0,
            "sem_modelo": None if positivos_0_69 is None else positivos_0_69 == 0,
            "sem_avaliacao_confiavel": None if positivos_teste is None else positivos_teste < LIMIAR_FALHAS_TESTE}
