"""Candidatos da comparação da QP1 e a matriz de entrada que todos usam.

Candidatos (critério da QP1, do mais simples ao mais complexo): (0) piso: tábua de vida, taxa só por idade inteira,
estimada nas linhas do painel; (1) risco discreto logístico com idade em *spline* e as covariáveis;
(2) landmark por faixa de idade: uma logística por faixa ("logístico por faixa"); (3) *boosting*
(XGBoost na GPU). Todos devolvem **log-odds**; a variante soma `log w` (tcc.validacao.corrige_log_odds) antes da
recalibração.

Variáveis: as colunas `preditor_a` de `ESQUEMA` e de `ESQUEMA_COMPONENTES` (tcc.painel).
As de componente entram na forma larga de `sql_componentes_largo` (uma coluna por estado × unidade, as 107 unidades × 6
estados, 642 colunas, para todo alvo, inclusive o global), guardadas como matriz esparsa: verdadeiro = 1. Recuo, só se a
forma larga não couber na memória (opção explícita, `componentes_recuo`): os 6 estados da própria unidade-alvo + o número de
unidades com falha e o número com aviso na inspeção que abre.

Unidade que não existe na ponta (não cruza 2018, inspeção antes de 20/05/2018): nenhuma variável de era
(`legado_ini` saiu, para não reintroduzir o efeito de era, já recusado). Na logística, "não existia" vale o mesmo que
"não falhou" (0): limitação declarada. No XGBoost, a entrada fica ausente (faltante nativo); como a matriz é esparsa, o falso
também fica ausente, e os dois casos seguem o mesmo ramo, com a mesma limitação.

Variáveis do painel, com as correções posteriores à lista inicial:
- **sem datas**: a data da inspeção e a de primeiro uso, e os anos decimais derivados, saíram; fica a idade;
- **histórico em janela fixa**: no lugar de `seq` e do total de falhas prévias, o nº de episódios reprovados
  entre os 2 anteriores ao de início e o nº desses episódios existentes (0–2), do carro inteiro;
- **atributos do momento**: make, model e fuel_type são os da inspeção que abre, com a grafia unificada pela
  tabela fixa (`tcc.grafias`);
- **quilometragem**: `test_mileage_ini` e `mi_dia_anterior` inválidos pelas marcas do painel (regra vigente,
  ainda proposta: sentinela candidata no km; uso anterior não válido) viram faltante; depois, winsorização em
  p1/p99 por variável, com percentis fixados uma vez nas linhas da base (baldes 0–9, anos de treino, sem os positivos da
  variante) e reusados em todo lote (`sql_km`).

Codificação (escolhas de execução, não de método): make × model vira uma categoria (as 500 do top-500 de 2006–2020),
ao lado de make (as marcas desses 500); fuel_type com o vocabulário do treino. Categoria fora do
vocabulário fica desconhecida (−1): todo zero no *one-hot* da logística, faltante no XGBoost (que a manda a um ramo
arbitrário: limitação declarada). Na logística, numéricas com mediana do treino + indicador de ausente e
padronização, categóricas em *one-hot*; no XGBoost, ausente fica ausente e as categóricas entram como categóricas.

Configuração final, só com as opções de `Variaveis` (o padrão é a lista congelada acima, a da configuração base e da configuração preliminar):
as variáveis novas (`NUMERICAS_R2`), as duas formas do aviso que some (`tcc.painel.sql_aviso_que_some`) e a
interação idade × km na logística (idade em *spline* × km). As colunas novas entram DEPOIS das de `NUMERICAS` em
`Lote.num`, então as posições da configuração base (a idade na coluna 0) não mudam. A escolha entre as opções é feita fora deste módulo.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp

from tcc.painel import ESQUEMA_COMPONENTES, FORMAS_AVISO_QUE_SOME, JANELA_RECOMECO, preditores_aviso_que_some

ESTADOS_PREDITORES = tuple(c for c, (p, _) in ESQUEMA_COMPONENTES.items() if p == "preditor_a")
NUMERICAS = ("idade_ini", "reprovou_ini", "n_retestes_nt", "reteste_nt_passou", "n_reprovados_2_anteriores",
             "n_episodios_2_anteriores", "test_mileage_ini", "mi_dia_anterior")
CATEGORICAS = ("make_model", "make", "fuel_type", "test_result_ini")

# Quando cada variável de km é inválida pelas marcas do painel (tcc.painel, regra vigente)
KM_INVALIDO = {"test_mileage_ini": "coalesce(km_sentinela_candidata_ini, false)",
               "mi_dia_anterior": "NOT coalesce(mi_dia_anterior_valido, false)"}
PERCENTIS_KM = (0.01, 0.99)

# configuração final: o uso médio de vida (tcc.painel, ESQUEMA_R2) sai do km do início, então herda a marca dele; a idade
# abaixo de IDADE_MIN_USO_DE_VIDA já chega nula do painel. Fica fora de KM_INVALIDO para que a configuração base e a configuração preliminar
# (que leem KM_INVALIDO em `percentis_km` de scripts/qp1_comparacao.py) não mudem; a configuração final fixa os percentis
# sobre KM_INVALIDO | KM_INVALIDO_R2, com a mesma base (baldes 0–9, treino, sem os positivos da variante).
KM_INVALIDO_R2 = {"mi_por_ano_de_vida": "coalesce(km_sentinela_candidata_ini, false)"}
NUMERICAS_R2 = ("reprovou_anterior", "anos_desde_inspecao_anterior", "mi_por_ano_de_vida", "houve_aviso_ini",
                "houve_aviso_anterior")


def sql_km_derivado(col: str) -> str:
    """A variável de km depois de tirar o inválido (vira faltante), antes da winsorização."""
    return f"(CASE WHEN {(KM_INVALIDO | KM_INVALIDO_R2)[col]} THEN NULL ELSE {col} END)"


def sql_km(col: str, limites: dict[str, tuple[float, float]]) -> str:
    """A variável de km como entra nos modelos: derivada e winsorizada nos percentis fixados na base."""
    lo, hi = limites[col]
    x = sql_km_derivado(col)
    return f"(CASE WHEN {x} IS NULL THEN NULL ELSE least(greatest({x}, {float(lo)!r}), {float(hi)!r}) END)"


# colunas do painel que a configuração final guarda no cache (scripts/qp1_comparacao.py, preparo com --variaveis-r2): as
# variáveis novas e as do aviso que some; `aviso_sumiu_anterior` só monta a janela do recomeço
COLUNAS_CACHE_R2 = NUMERICAS_R2 + ("aviso_sumiu_ini", "aviso_sumiu_anterior")


@dataclass(frozen=True)
class Variaveis:
    """Quais variáveis entram nos três candidatos com modelo (logística, landmark, *boosting*); o piso só usa a idade.

    Padrão = a lista congelada da configuração base e da configuração preliminar: nada muda.
    - `r2`: as variáveis novas (`NUMERICAS_R2`) entram nas três técnicas; o uso médio de vida passa pela marca de km
      inválido (`KM_INVALIDO_R2`) e pela winsorização com percentis só da base (baldes 0–9, treino).
    - `aviso_que_some`: "nenhum"; "variavel" (aviso_sumiu_ini entra nas três técnicas); "recomeco" (as duas
      colunas da janela fixa passam a `tcc.painel.JANELA_RECOMECO`; nenhuma coluna nova).
    - `interacao_idade_km`: a interação idade × km, só na logística (a base da *spline* da idade × km padronizado; `Preparo`).
    """
    r2: bool = False
    aviso_que_some: str = "nenhum"
    interacao_idade_km: bool = False

    def __post_init__(self):
        if self.aviso_que_some not in FORMAS_AVISO_QUE_SOME:
            raise ValueError(f"aviso_que_some deve ser um de {FORMAS_AVISO_QUE_SOME}: {self.aviso_que_some!r}")

    @property
    def numericas(self) -> tuple[str, ...]:
        """As colunas de `Lote.num`, na ordem: NUMERICAS, depois as variáveis novas, depois a do aviso que some."""
        return NUMERICAS + (NUMERICAS_R2 if self.r2 else ()) + tuple(preditores_aviso_que_some(self.aviso_que_some))

    @property
    def km_invalido(self) -> dict[str, str]:
        """As variáveis de km com marca de inválido e winsorização (a configuração base: só KM_INVALIDO)."""
        return KM_INVALIDO | KM_INVALIDO_R2 if self.r2 else dict(KM_INVALIDO)

    @property
    def precisa_cache_r2(self) -> bool:
        """O cache tem de ter as colunas de COLUNAS_CACHE_R2 (as formas do aviso leem aviso_sumiu_* e reprovou_anterior)."""
        return self.r2 or self.aviso_que_some != "nenhum"

    def padrao(self) -> bool:
        return self == Variaveis()

    def config(self) -> dict:
        return {"variaveis_r2": self.r2, "aviso_que_some": self.aviso_que_some,
                "interacao_idade_km": self.interacao_idade_km}

    def sql_numerica(self, col: str, limites: dict[str, tuple[float, float]]) -> str:
        """A expressão SQL de uma coluna de `numericas`, como entra nos modelos (sobre as colunas do cache)."""
        if col in self.km_invalido:
            return sql_km(col, limites)
        if self.aviso_que_some == "recomeco" and col in JANELA_RECOMECO:
            return f"({JANELA_RECOMECO[col]})::DOUBLE"
        return f"{col}::DOUBLE"


@dataclass
class Vocab:
    """Vocabulário fixo das categóricas e a ordem das unidades (iguais em todo lote: treino, validação, teste)."""
    categorias: dict[str, list[str]]
    unidades: list[str]  # ordem das colunas de componente
    cruza: dict[str, bool]

    def codigos(self, nome: str, valores) -> np.ndarray:
        import pandas as pd
        return pd.Categorical(np.asarray(valores, dtype=object), categories=self.categorias[nome]).codes.astype(np.int32)

    def indice_unidade(self, unidades) -> np.ndarray:
        """Índice de cada unidade na ordem do vocabulário; −1 se não está nele."""
        import pandas as pd
        return pd.Categorical(np.asarray(unidades, dtype=object), categories=self.unidades).codes.astype(np.int64)

    @property
    def colunas_componentes(self) -> list[str]:
        return [f"{e}__{u}" for u in self.unidades for e in ESTADOS_PREDITORES]


@dataclass
class Lote:
    """Um bloco de intervalos do painel, com tudo o que os candidatos e as métricas precisam."""
    vehicle_id: np.ndarray
    balde: np.ndarray
    faixa_menor: np.ndarray  # o modelo do carro está na faixa 101–500
    ini_dir: np.ndarray  # a inspeção que abre é da árvore da Diretiva (taxonomia_ini = 'diretiva')
    fim_dir: np.ndarray  # a que fecha também (taxonomia_fim)
    num: np.ndarray  # n × len(NUMERICAS), float32, NaN = ausente
    cat: np.ndarray  # n × len(CATEGORICAS), int32, −1 = fora do vocabulário
    comp: sp.csr_matrix  # n × (unidades × estados), 1 = verdadeiro
    y_global: np.ndarray  # reprovou_fim
    y_unid: sp.csc_matrix  # n × unidades, 1 = falhou_fim
    novo: np.ndarray | None = None  # estrato "modelos novos" do teste; None = nenhum

    def __post_init__(self):
        if self.novo is None:
            self.novo = np.zeros(len(self.vehicle_id), dtype=bool)

    def __len__(self):
        return len(self.vehicle_id)

    @property
    def idade(self) -> np.ndarray:
        return self.num[:, NUMERICAS.index("idade_ini")]

    @property
    def marca_conhecida(self) -> np.ndarray:
        return self.cat[:, CATEGORICAS.index("make")] >= 0

    def sub(self, m: np.ndarray) -> "Lote":
        m = np.asarray(m)
        idx = np.flatnonzero(m) if m.dtype == bool else m
        return Lote(self.vehicle_id[idx], self.balde[idx], self.faixa_menor[idx], self.ini_dir[idx], self.fim_dir[idx],
                    self.num[idx], self.cat[idx], self.comp[idx], self.y_global[idx], self.y_unid.tocsr()[idx].tocsc(),
                    self.novo[idx])

    def nbytes(self) -> int:
        return int(sum(getattr(self, a).nbytes for a in ("vehicle_id", "balde", "faixa_menor", "ini_dir", "fim_dir",
                                                         "num", "cat", "y_global", "novo"))
                   + self.comp.data.nbytes + self.comp.indices.nbytes + self.comp.indptr.nbytes
                   + self.y_unid.data.nbytes + self.y_unid.indices.nbytes)


def concatena(lotes: list[Lote]) -> Lote:
    f = lambda a: np.concatenate([getattr(x, a) for x in lotes])  # noqa: E731
    return Lote(f("vehicle_id"), f("balde"), f("faixa_menor"), f("ini_dir"), f("fim_dir"),
                np.vstack([x.num for x in lotes]), np.vstack([x.cat for x in lotes]),
                sp.vstack([x.comp for x in lotes], format="csr"), f("y_global"),
                sp.vstack([x.y_unid for x in lotes], format="csc"), f("novo"))


def _verdadeiro(v) -> np.ndarray:
    v = np.asarray(v)
    return v.astype(bool) if v.dtype == bool else (v.astype(object) == True)  # noqa: E712 (nulo conta como falso)


def componentes_esparsos(n: int, linha: np.ndarray, ui: np.ndarray, estados: dict[str, np.ndarray],
                         n_unid: int) -> tuple[sp.csr_matrix, sp.csc_matrix]:
    """Tabela longa (uma linha por intervalo × unidade) → (preditores n × U·E, alvo falhou_fim n × U), esparsos.

    `linha` = índice do intervalo no lote; `ui` = índice da unidade (`Vocab.indice_unidade`, −1 = ignorar); `estados` =
    colunas da longa (falhou_ini, ..., falhou_fim), com nulo = falso. Coluna da unidade u e estado e = u·E + e (a ordem de
    `Vocab.colunas_componentes`). Equivale a `tcc.painel.sql_componentes_largo` com nulo e falso juntos em 0.
    """
    linha, ui = np.asarray(linha, dtype=np.int64), np.asarray(ui, dtype=np.int64)
    ok = ui >= 0
    E = len(ESTADOS_PREDITORES)
    rows, cols = [], []
    for e, nome in enumerate(ESTADOS_PREDITORES):
        m = ok & _verdadeiro(estados[nome])
        rows.append(linha[m])
        cols.append(ui[m] * E + e)
    r, c = np.concatenate(rows), np.concatenate(cols)
    comp = sp.csr_matrix((np.ones(len(r), dtype=np.float32), (r, c)), shape=(n, n_unid * E))
    m = ok & _verdadeiro(estados["falhou_fim"])
    y = sp.csc_matrix((np.ones(int(m.sum()), dtype=np.int8), (linha[m], ui[m])), shape=(n, n_unid))
    return comp, y


def alvo(lote: Lote, nome: str, vocab: Vocab) -> tuple[np.ndarray, np.ndarray]:
    """(máscara dos intervalos em que o alvo existe nas duas pontas, y)"""
    from tcc.validacao import existe_nas_duas_pontas
    if nome == "global":
        return np.ones(len(lote), dtype=bool), lote.y_global.astype(np.int8)
    j = vocab.unidades.index(nome)
    m = existe_nas_duas_pontas(vocab.cruza[nome], lote.ini_dir, lote.fim_dir)
    y = np.asarray(lote.y_unid[:, j].todense()).ravel().astype(np.int8)
    return m, y


# ---------------------------------------------------------------------------------------------------------------------
# Matrizes de entrada
# ---------------------------------------------------------------------------------------------------------------------
def _csr_denso(a: np.ndarray) -> sp.csr_matrix:
    """Bloco denso → CSR guardando TODAS as entradas, inclusive 0 e NaN (para o XGBoost, entrada ausente = NaN)."""
    n, d = a.shape
    return sp.csr_matrix((a.astype(np.float32).ravel(), np.tile(np.arange(d, dtype=np.int32), n),
                          np.arange(0, n * d + 1, d, dtype=np.int64)), shape=(n, d))


def componentes_recuo(comp: sp.csr_matrix, n_unid: int, ui: int | None) -> sp.csr_matrix:
    """Recuo: os 6 estados da unidade `ui` (nenhum no alvo global) + nº de unidades com falha e nº com
    aviso na inspeção que abre (soma de falhou_ini e de aviso_ini sobre as unidades)."""
    E = len(ESTADOS_PREDITORES)
    soma = lambda e: np.asarray(comp[:, [u * E + e for u in range(n_unid)]].sum(axis=1), dtype=np.float32)  # noqa: E731
    resumo = sp.csr_matrix(np.hstack([soma(ESTADOS_PREDITORES.index("falhou_ini")),
                                      soma(ESTADOS_PREDITORES.index("aviso_ini"))]))
    if ui is None:
        return resumo
    return sp.hstack([comp[:, ui * E:(ui + 1) * E], resumo], format="csr")


def tipos_xgb(n_comp: int, n_num: int = len(NUMERICAS)) -> list[str]:
    return ["q"] * n_num + ["c"] * len(CATEGORICAS) + ["q"] * n_comp


def matriz_xgb(lote: Lote, comp: sp.csr_matrix | None = None) -> tuple[sp.csr_matrix, list[str]]:
    """Numéricas e categóricas (ausente = NaN) e componentes (`comp`, padrão a forma larga); tipos para o XGBoost."""
    comp = lote.comp if comp is None else comp
    cat = lote.cat.astype(np.float32)
    cat[lote.cat < 0] = np.nan
    X = sp.hstack([_csr_denso(np.hstack([lote.num, cat])), comp], format="csr")
    return X, tipos_xgb(comp.shape[1], lote.num.shape[1])


class Preparo:
    """Pré-processamento da logística, ajustado no treino: spline da idade, numéricas, one-hot, componentes.

    `interacao_idade_km` (configuração final; só com `spline`, isto é, só na logística): soma as colunas
    B_j(idade) × z(km), j = cada função da base da *spline* da idade e z = `test_mileage_ini` depois da imputação pela
    mediana e da padronização (a mesma coluna que entra sozinha; o indicador de km ausente já está na matriz). Com a
    idade em *spline*, o efeito do km varia com a idade pela mesma base. Sem a opção, a matriz é a da configuração base.
    """

    def __init__(self, vocab: Vocab, spline: bool, n_nos: int = 8, interacao_idade_km: bool = False):
        if interacao_idade_km and not spline:
            raise ValueError("a interação idade × km é só da logística, com a idade em spline")
        self.vocab, self.spline, self.n_nos = vocab, spline, n_nos
        self.interacao_idade_km = interacao_idade_km

    def fit(self, lote: Lote) -> "Preparo":
        from sklearn.preprocessing import SplineTransformer
        num = lote.num.astype(np.float64)
        self.mediana = np.nanmedian(num, axis=0)
        self.mediana[np.isnan(self.mediana)] = 0.0
        self.com_ausente = np.flatnonzero(np.isnan(num).any(axis=0))
        imp = np.where(np.isnan(num), self.mediana, num)
        self.media, self.dp = imp.mean(axis=0), imp.std(axis=0)
        self.dp[self.dp == 0] = 1.0
        if self.spline:
            # escolha própria: spline cúbica com 8 nós nos quantis da idade do treino, mais nós onde há
            # carros; fixa a priori, sem grade (a validação interna serve só à parada do boosting e ao k; na configuração
            # final, com --grade-boosting, também à grade do boosting, que não mexe nesta spline)
            self.st = SplineTransformer(n_knots=self.n_nos, degree=3, knots="quantile", extrapolation="constant")
            self.st.fit(lote.idade[:, None])
        return self

    BLOCO_LINHAS = 2_000_000  # a matriz sai em blocos de linhas: os intermediários densos (numéricas em float64, base da
    # spline, interação) ocupam um bloco por vez. Cada linha só depende de si e do que o `fit` aprendeu, então o
    # resultado é o mesmo de uma vez só. Motivo: a configuração final
    # com --interacao-idade-km morreu por memória ao montar a matriz do global.

    def transform(self, lote: Lote, comp: sp.csr_matrix | None = None) -> sp.csr_matrix:
        comp = lote.comp if comp is None else comp
        n = len(lote)
        if n <= self.BLOCO_LINHAS:
            return self._transform(lote.num, lote.idade, lote.cat, comp)
        partes = [self._transform(lote.num[i:i + self.BLOCO_LINHAS], lote.idade[i:i + self.BLOCO_LINHAS],
                                  lote.cat[i:i + self.BLOCO_LINHAS], comp[i:i + self.BLOCO_LINHAS])
                  for i in range(0, n, self.BLOCO_LINHAS)]
        return sp.vstack(partes, format="csr")

    def _transform(self, num: np.ndarray, idade: np.ndarray, cat_: np.ndarray, comp: sp.csr_matrix) -> sp.csr_matrix:
        n = num.shape[0]
        num = num.astype(np.float64)
        aus = np.isnan(num)
        imp = (np.where(aus, self.mediana, num) - self.media) / self.dp
        blocos = []
        if self.spline:
            base_idade = self.st.transform(idade[:, None])
            # getattr: um Preparo gravado antes desta opção (checkpoint da configuração base) não tem o atributo
            if getattr(self, "interacao_idade_km", False):
                z_km = imp[:, NUMERICAS.index("test_mileage_ini")]
                interacao = base_idade * z_km[:, None]
            imp = np.delete(imp, NUMERICAS.index("idade_ini"), axis=1)
            blocos.append(sp.csr_matrix(base_idade.astype(np.float32)))
        blocos += [sp.csr_matrix(imp.astype(np.float32)), sp.csr_matrix(aus[:, self.com_ausente].astype(np.float32))]
        for j, nome in enumerate(CATEGORICAS):
            k = len(self.vocab.categorias[nome])
            c = cat_[:, j]
            ok = c >= 0
            blocos.append(sp.csr_matrix((np.ones(int(ok.sum()), np.float32), (np.flatnonzero(ok), c[ok])), shape=(n, k)))
        blocos.append(comp)
        if self.spline and getattr(self, "interacao_idade_km", False):  # no fim: as colunas de antes não mudam de lugar
            blocos.append(sp.csr_matrix(interacao.astype(np.float32)))
        return sp.hstack(blocos, format="csr")


# ---------------------------------------------------------------------------------------------------------------------
# Candidatos. Recebem matrizes já montadas (o pré-processamento é um só para todos os alvos e amostras: ajustado na
# subcoorte da base inteira; padronizar e posicionar os nós não usa o rótulo) e devolvem log-odds na escala da amostra
# de ajuste; quem chama soma log w na variante.
# ---------------------------------------------------------------------------------------------------------------------
def _logodds(p: float) -> float:
    p = min(max(p, 1e-6), 1 - 1e-6)
    return float(np.log(p / (1 - p)))


class Piso:
    """Tábua de vida: taxa observada por idade inteira (floor) no treino; idade sem dado → taxa do treino inteiro."""
    nome = "piso"

    def fit(self, idade: np.ndarray, y: np.ndarray) -> "Piso":
        i = np.clip(np.floor(idade).astype(int), 0, 41)
        k, n = np.bincount(i, weights=y, minlength=42), np.bincount(i, minlength=42)
        self.global_ = float(y.mean())
        self.taxa = np.where(n > 0, k / np.maximum(n, 1), self.global_)
        self.n = n
        return self

    def eta(self, idade: np.ndarray) -> np.ndarray:
        p = np.clip(self.taxa[np.clip(np.floor(idade).astype(int), 0, 41)], 1e-6, 1 - 1e-6)
        return np.log(p / (1 - p))


class Nulo:
    """Referência do Brier escalonado contra o nulo: a taxa constante do treino."""
    nome = "nulo"

    def fit(self, y: np.ndarray) -> "Nulo":
        self.c = _logodds(float(y.mean()))
        return self

    def eta(self, n: int) -> np.ndarray:
        return np.full(n, self.c)


@dataclass(frozen=True)
class Otimizador:
    """Como o L-BFGS do scikit-learn ajusta a logística e cada faixa do landmark (base e variante).

    O padrão é o da configuração base da QP1 (matriz em float32, tol 1e-4 do scikit-learn, até 500 iterações) e não muda o
    ajuste. `float64` converte só os valores da matriz esparsa para o ajuste (os índices são compartilhados, não copiados).
    A escolha para a configuração final é feita fora deste módulo. O scikit-learn fixa a outra regra de parada do L-BFGS,
    a redução relativa do objetivo (ftol = 64 · eps do float64); ela não é parâmetro daqui.
    """
    float64: bool = False
    tol: float = 1e-4
    max_iter: int = 500

    def config(self) -> dict:
        return {"float64": self.float64, "tol": self.tol, "max_iter": self.max_iter}


# mensagem do L-BFGS-B (scipy) → motivo da parada, em palavras; o status 0 junta as duas primeiras, e só a primeira é
# convergência pelo gradiente (um ajuste que para com gradiente acima da tol e sem aviso é
# compatível com a segunda; quando a mensagem não foi gravada, a causa é [INFERÊNCIA])
MOTIVOS_LBFGS = (("PROJECTED GRADIENT", "gradiente_abaixo_da_tol"),
                 ("RELATIVE REDUCTION", "reducao_relativa_do_objetivo"),
                 ("ITERATIONS REACHED LIMIT", "limite_de_iteracoes"),
                 ("ABNORMAL", "busca_em_linha_falhou"))


def motivo_da_parada(mensagem: str | None) -> str:
    m = str(mensagem or "").upper()
    return next((nome for chave, nome in MOTIVOS_LBFGS if chave in m), "outro")


# Memória a mais do ajuste em float64 (estimativa para o plano da variante): 8 bytes por
# valor não nulo da matriz (a cópia dos valores; índices compartilhados) + os vetores por linha do scikit-learn, que
# passam de 4 para 8 bytes. Fora das componentes, cada linha tem no máximo 23 valores não nulos (logística: 4 da spline
# cúbica, 7 numéricas, até 8 indicadores de ausente, até 4 do one-hot; o landmark tem 20); as de componente se contam.
NNZ_FORA_COMPONENTES_MAX = 4 + (len(NUMERICAS) - 1) + len(NUMERICAS) + len(CATEGORICAS)
# acréscimo por linha do scikit-learn em float32, medido na configuração base (logistica_k10 do global: pico no ajuste − antes,
# sobre as linhas); em float64 dobra
BYTES_SKLEARN_POR_LINHA_FLOAT32 = 16


def nnz_fora_componentes_max(n_num: int = len(NUMERICAS), interacao_idade_km: bool = False, n_nos: int = 8) -> int:
    """NNZ_FORA_COMPONENTES_MAX com `n_num` numéricas (configuração final) e, se for o caso, a interação idade × km (uma coluna
    por função da base da spline cúbica: n_nos + 2)."""
    return 4 + (n_num - 1) + n_num + len(CATEGORICAS) + ((n_nos + 2) if interacao_idade_km else 0)


def extra_float64_gib(linhas: int, nnz_componentes: int, nnz_fora: int = NNZ_FORA_COMPONENTES_MAX) -> float:
    """Limite superior da memória a mais (GiB) de um ajuste em float64 em relação ao float32 da configuração base."""
    nnz = linhas * nnz_fora + nnz_componentes
    return (8 * nnz + linhas * BYTES_SKLEARN_POR_LINHA_FLOAT32) / 2**30


def como_float64(X):
    """A matriz com os valores em float64; na CSR, índices e ponteiros são os mesmos arrays (só os valores dobram)."""
    if sp.issparse(X):
        X = X.tocsr()
        return sp.csr_matrix((X.data.astype(np.float64), X.indices, X.indptr), shape=X.shape, copy=False)
    return np.asarray(X, dtype=np.float64)


class _CapturaLBFGS:
    """Guarda o resultado do `scipy.optimize.minimize` chamado pelo scikit-learn dentro do `fit` (status, mensagem,
    iterações e o gradiente do objetivo no ponto final), que o `LogisticRegression` não expõe. Não muda o cálculo."""

    def __enter__(self):
        import scipy.optimize as so
        self._so, self._orig, self.resultado = so, so.minimize, None

        def minimize(*a, **kw):
            r = self._orig(*a, **kw)
            self.resultado = r
            return r
        so.minimize = minimize
        return self

    def __exit__(self, *_):
        self._so.minimize = self._orig


class Logistica:
    """Risco discreto logístico (candidato 1) sobre a matriz de `Preparo`; também é a peça de cada faixa do landmark.

    Depois do `fit`, `convergencia` diz como o otimizador parou (`resumo_convergencia` é a versão plana, uma linha)."""
    nome = "logistica"

    def __init__(self, otimizador: Otimizador | None = None):
        self.otimizador = otimizador or Otimizador()

    def fit(self, X: sp.csr_matrix, y: np.ndarray) -> "Logistica":
        import warnings
        from sklearn.exceptions import ConvergenceWarning
        from sklearn.linear_model import LogisticRegression
        o = self.otimizador
        self.constante = None
        if y.min() == y.max():  # uma classe só: não há o que ajustar
            self.constante = _logodds(float(y.mean()))
            self.convergencia = {"ajustou": False, "motivo_parada": "uma_classe", "n_iter": 0, **o.config()}
            return self
        Xf = como_float64(X) if o.float64 else X
        # escolha própria: L2 padrão do scikit-learn (C = 1), fixa a priori; com milhões de linhas o efeito
        # nos coeficientes é desprezível e evita a separação perfeita num modelo de carro raro dentro de uma faixa
        with _CapturaLBFGS() as cap, warnings.catch_warnings(record=True) as avisos:
            warnings.simplefilter("always", ConvergenceWarning)
            m = LogisticRegression(C=1.0, max_iter=o.max_iter, tol=o.tol).fit(Xf, y)
        conv = [w for w in avisos if issubclass(w.category, ConvergenceWarning)]
        for w in avisos:  # os outros avisos seguem o caminho normal
            if not issubclass(w.category, ConvergenceWarning):
                warnings.showwarning(w.message, w.category, w.filename, w.lineno)
        self.coef, self.intercepto, self.n_iter = m.coef_.ravel(), float(m.intercept_[0]), int(m.n_iter_[0])
        r = cap.resultado
        gmax = float(np.max(np.abs(r.jac))) if r is not None and getattr(r, "jac", None) is not None else None
        self.convergencia = {
            "ajustou": True, **o.config(), "dtype_X": str(Xf.dtype), "n_iter": self.n_iter,
            "status_lbfgs": int(r.status) if r is not None else None,
            "mensagem_lbfgs": str(r.message) if r is not None else None,
            "motivo_parada": motivo_da_parada(r.message) if r is not None else "nao_capturado",
            "aviso_convergencia": bool(conv), "aviso": str(conv[0].message)[:300] if conv else None,
            # gradiente do objetivo que o L-BFGS minimiza (média da log-loss + ||coef||² / (2 C n), intercepto sem
            # penalidade) no ponto final, como o otimizador o viu: na precisão da matriz
            "gradiente_max_abs": gmax,
            "gradiente_abaixo_da_tol": None if gmax is None else bool(gmax <= o.tol)}
        return self

    def resumo_convergencia(self) -> dict:
        """Uma linha (colunas `otim_*` e `n_iter`) para o CSV da validação e o resumo da execução."""
        c = getattr(self, "convergencia", None) or {}
        return {"n_iter": c.get("n_iter"), "otim_dtype": c.get("dtype_X"), "otim_tol": c.get("tol"),
                "otim_max_iter": c.get("max_iter"), "otim_motivo_parada": c.get("motivo_parada"),
                "otim_aviso_convergencia": c.get("aviso_convergencia", False),
                "otim_gradiente_max_abs": c.get("gradiente_max_abs"),
                "otim_gradiente_abaixo_da_tol": c.get("gradiente_abaixo_da_tol")}

    def eta(self, X: sp.csr_matrix) -> np.ndarray:
        if self.constante is not None:
            return np.full(X.shape[0], self.constante)
        return np.asarray(X @ self.coef, dtype=np.float64).ravel() + self.intercepto


class Landmark:
    """Uma logística por faixa de idade [c_i, c_{i+1}) (candidato 2), sobre a matriz sem spline (idade linear)."""
    nome = "landmark"

    def __init__(self, cortes: list[float], otimizador: Otimizador | None = None):
        self.cortes = list(cortes)
        self.otimizador = otimizador or Otimizador()

    def faixa(self, idade: np.ndarray) -> np.ndarray:
        return np.clip(np.searchsorted(self.cortes, idade, side="right") - 1, 0, len(self.cortes) - 1)

    def fit(self, X: sp.csr_matrix | None, idade: np.ndarray, y: np.ndarray, montar=None) -> "Landmark":
        """`montar(máscara)` monta só as linhas de uma faixa (poupa memória quando X seria uma cópia grande)."""
        f = self.faixa(idade)
        self.modelos = {}
        for i in range(len(self.cortes)):
            m = f == i
            if m.any():
                self.modelos[i] = Logistica(self.otimizador).fit(montar(m) if montar is not None else X[m], y[m])
        self.global_ = _logodds(float(y.mean()))
        self.convergencia = [{"faixa": i, "idade_de": self.cortes[i], "linhas": int((f == i).sum()),
                              **mod.convergencia} for i, mod in self.modelos.items()]
        return self

    def resumo_convergencia(self) -> dict:
        """O pior caso entre as faixas (mais iterações, maior gradiente, algum aviso) e o detalhe por faixa em JSON."""
        import json
        fs = [c for c in getattr(self, "convergencia", []) if c.get("ajustou")]
        g = [c["gradiente_max_abs"] for c in fs if c.get("gradiente_max_abs") is not None]
        o = self.otimizador
        return {"n_iter": max((c["n_iter"] for c in fs), default=0),
                "otim_dtype": "float64" if o.float64 else (fs[0]["dtype_X"] if fs else None), "otim_tol": o.tol,
                "otim_max_iter": o.max_iter,
                "otim_motivo_parada": ";".join(sorted({c["motivo_parada"] for c in fs})) or None,
                "otim_aviso_convergencia": any(c["aviso_convergencia"] for c in fs),
                "otim_gradiente_max_abs": max(g) if g else None,
                "otim_gradiente_abaixo_da_tol": all(c["gradiente_abaixo_da_tol"] for c in fs) if fs else None,
                "otim_por_faixa": json.dumps(getattr(self, "convergencia", []), ensure_ascii=False, default=str)}

    def eta(self, X: sp.csr_matrix, idade: np.ndarray) -> np.ndarray:
        f = self.faixa(idade)
        out = np.full(X.shape[0], self.global_)  # faixa sem dado no treino: taxa do treino
        for i, mod in self.modelos.items():
            m = f == i
            if m.any():
                out[m] = mod.eta(X[m])
        return out


class XGBoost:
    """*Boosting* na GPU (candidato 3), parada antecipada na validação interna com a margem corrigida."""
    nome = "xgboost"
    # escolha própria, fixa a priori e sem grade, por tempo: profundidade 8, taxa 0,1, 256 bins, até 1.000
    # rodadas com parada em 25 sem melhora na validação interna (balde 70). A validação interna serve
    # só a esta parada e à escolha do k da variante.
    PARAMS = dict(objective="binary:logistic", eval_metric="logloss", tree_method="hist", device="cuda", max_depth=8,
                  learning_rate=0.1, max_bin=256, max_cat_to_onehot=1)

    def __init__(self, rodadas: int = 1000, parada: int = 25, params: dict | None = None):
        """`params`: só `max_depth` e `learning_rate`, por cima de PARAMS (a escolha da grade da configuração final,
        `GRADE_XGBOOST`); sem eles, os da configuração base."""
        fora = set(params or {}) - {"max_depth", "learning_rate"}
        if fora:
            raise ValueError(f"XGBoost: só max_depth e learning_rate mudam pela grade, não {sorted(fora)}")
        self.rodadas, self.parada = rodadas, parada
        self.params = dict(params or {})

    def fit(self, X: sp.csr_matrix, y: np.ndarray, tipos: list[str],
            valid: tuple[sp.csr_matrix, np.ndarray] | None = None, log_w: float = 0.0) -> "XGBoost":
        import xgboost as xgb
        self.tipos = tipos
        # intercepto explícito (a taxa do treino): a margem de base da validação SUBSTITUI o base_score, então ela tem
        # de ser logit(base_score) + log w para que a log-loss de parada seja a da probabilidade corrigida
        self.base_score = float(np.clip(np.mean(y), 1e-6, 1 - 1e-6))
        params = {**self.PARAMS, **getattr(self, "params", {}), "base_score": self.base_score}
        d = xgb.QuantileDMatrix(X, label=y, feature_types=tipos, enable_categorical=True)
        evals, kw = [], {}
        if valid is not None:
            margem = _logodds(self.base_score) + log_w
            dv = xgb.DMatrix(valid[0], label=valid[1], feature_types=tipos, enable_categorical=True,
                             base_margin=np.full(len(valid[1]), margem, dtype=np.float32))
            evals, kw = [(dv, "valid")], {"early_stopping_rounds": self.parada}
        self.b = xgb.train(params, d, self.rodadas, evals=evals, verbose_eval=False, **kw)
        del d
        try:
            self.rodadas_usadas = int(self.b.best_iteration) + 1
        except AttributeError:
            self.rodadas_usadas = self.rodadas
        return self

    def dmatrix(self, X: sp.csr_matrix):
        import xgboost as xgb
        return xgb.DMatrix(X, feature_types=self.tipos, enable_categorical=True)

    def eta(self, d) -> np.ndarray:
        return self.b.predict(d, output_margin=True, iteration_range=(0, self.rodadas_usadas)).astype(np.float64)


# ---------------------------------------------------------------------------------------------------------------------
# Grade pequena do boosting (configuração final; a decisão de rodar é externa a este módulo)
# ---------------------------------------------------------------------------------------------------------------------
# profundidade {4, 6, 8} × taxa {0,05; 0,1}: as 6 configurações da grade (escolha própria);
# o padrão (8; 0,1) da configuração base está nela
GRADE_XGBOOST = tuple({"max_depth": d, "learning_rate": t} for d in (4, 6, 8) for t in (0.05, 0.1))
PADRAO_XGBOOST = {"max_depth": XGBoost.PARAMS["max_depth"], "learning_rate": XGBoost.PARAMS["learning_rate"]}


def rotulo_grade(cfg: dict) -> str:
    return f"d{cfg['max_depth']}_t{cfg['learning_rate']:g}"


def escolhe_da_grade(nomes: list[str], bs: np.ndarray, reps: np.ndarray, margem: float, nivel: float = 0.95) -> dict:
    """A regra da grade, sobre a validação interna (os baldes que a parada não usou), com a mesma medida:
    a configuração de menor Brier fica se **supera** o padrão (8; 0,1) por `margem`, isto é, se o limite inferior do IC
    normal (erro-padrão do bootstrap de veículos) de Δskill = (BS_padrão − BS_c) / BS_piso, com BS_piso recalculado em
    cada réplica, passa de `margem` (`tcc.comparacao.supera`; unilateral a 2,5 % com nivel 0,95);
    senão, o padrão. A estimativa só se reporta. Empate no Brier: a primeira na ordem de GRADE_XGBOOST.

    `nomes` = os rótulos de GRADE_XGBOOST e "piso"; `bs` (C) e `reps` (B × C) na ordem de `nomes`
    (`tcc.comparacao.bootstrap_brier`). A margem vem de fora (sem valor padrão aqui)."""
    from tcc import comparacao as cmp
    rot = [rotulo_grade(c) for c in GRADE_XGBOOST]
    nomes = list(nomes)
    if set(nomes) != set(rot) | {"piso"}:
        raise ValueError(f"a grade avaliada não é GRADE_XGBOOST + piso: {sorted(nomes)}")
    ix = {n: i for i, n in enumerate(nomes)}
    padrao = rotulo_grade(PADRAO_XGBOOST)
    melhor = min(rot, key=lambda r: (bs[ix[r]], rot.index(r)))
    ic = {r: cmp.ic_dskill(bs, reps, ix[r], ix[padrao], ix["piso"], nivel) for r in rot}
    escolhido = melhor if melhor != padrao and ic[melhor]["ic_inf"] > margem else padrao
    return {"escolhido": dict(GRADE_XGBOOST[rot.index(escolhido)]), "rotulo_escolhido": escolhido,
            "melhor_brier": melhor, "padrao": padrao, "dskill_sobre_padrao": ic, "margem": margem, "nivel": nivel,
            "brier": {n: float(bs[ix[n]]) for n in nomes}, "superou_o_padrao": escolhido != padrao}
