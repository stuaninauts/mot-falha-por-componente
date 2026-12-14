#!/usr/bin/env python3
"""
QP2: a idade ou a quilometragem explica melhor a falha de cada componente?

Escolhas da análise:
taxa = toda falha (a da QP1); U = odômetro na inspeção que abre, em *spline*, mais `delta_mi`; controles = ano que fecha o
intervalo (categoria), marca e modelo e combustível; margem m = 0,002. Vans fora pelos 67 pares da lista da configuração final
(dados_curados/vans/excluir_modelos.csv). A QP2 é inferência, não predição: o km do intervalo (pós-evento na QP1) é aqui a exposição de uso.

Modelo, por alvo (subsistema; o global também roda, só descritivo, fora da tabela do critério, nível 95 %): logística de tempo discreto, uma linha por
intervalo, logit P(falha) = T + U + C, ajustada com o otimizador da configuração final (float64, tol 1e-4, 500 iterações;
`tcc.candidatos.Logistica`, L2 com C = 1 como na QP1):
  T = idade na inspeção que abre em *spline* (a regra de nós da QP1, `tcc.candidatos.Preparo`: cúbica, 8 nós nos quantis) + `dias`;
  U = odômetro na inspeção que abre em *spline* (a mesma regra) + `delta_mi`;
  C = ano que fecha (one-hot) + make × model + make + fuel_type (vocabulário da QP1, `tcc.candidatos.CATEGORICAS` menos o
      resultado da inspeção que abre);
  fora: o estado das unidades na inspeção que abre (mediador; Schisterman, Cole & Platt 2009) e o resto das variáveis da QP1.
Três modelos: completo (T+U+C), sem T (U+C) e sem U (T+C).

Linhas: só intervalos com `mi_dia_valido`, sem o estrato "modelos novos", com o alvo existindo nas duas pontas (a janela de cada subsistema). Winsorização p1/p99 de `test_mileage_ini`, `delta_mi` e `mi_dia`, percentis só dos baldes de ajuste
(refeita para as variáveis da QP2).

Medida: ajuste nos baldes 0-9 (2006-2025), medida nos baldes 10-19 (carros fora do ajuste). **Nunca se leem os baldes 80-99**
(os carros do teste da QP1): toda leitura passa por `arquivos_b`, que recusa balde fora dos permitidos. Δ_T = (BS_semT − BS_completo)
/ BS_nulo e Δ_U análogo; BS_nulo = Brier da taxa constante do alvo nos baldes de ajuste (`tcc.candidatos.Nulo`), recalculado em
cada réplica; IC normal com erro-padrão do bootstrap de veículos (`tcc.comparacao`, réplicas e semente da QP1); Bonferroni
entre os subsistemas com 200 falhas ou mais nos baldes 10-19. Classe (QP2): passa = limite inferior do IC acima de m;
tempo (só Δ_T passa), uso (só Δ_U), misto (os dois; com S = Δ_T / (Δ_T + Δ_U) e o seu IC), nenhum. Ao lado, só descritivo:
a classe nas margens 0, 0,002 e 0,01 (`classe_por_margem`) e a faixa de margens em que a classe
principal e o veredito de cada relógio se mantêm (os pontos de quebra são os limites inferiores dos ICs). A resposta é a da margem principal. Também ao lado, sem decidir: as isóclinas
de risco do modelo completo numa grade pequena idade × km (quantis 5 %..95 % das linhas de ajuste, 10 × 10) com dias e
delta_mi na mediana e as categóricas e o ano que fecha na moda (escolha própria: uma referência, não a média da frota, para a
conta caber em 100 pontos), e o gradiente parcial padronizado de cada eixo (`isoclinas`); só na conta, nunca no --so-tempo.

Robustez: `--robustez a` só intervalos que abrem em 2022 ou depois (unidade do odômetro verificada);
`--robustez b` só carros cujo odômetro nunca desce no painel. Cada uma é uma execução à parte, com saída própria
(<saida>/robustez_<x>/), e usa o m de Bonferroni da execução principal (lido de <saida>/contagem_medida.json e gravado; o filtro
não reconta o m, que fica ao lado como `m_bonferroni_proprio`). `--consolidar-robustez` lê os três classes.json e grava
classe_final.csv/json: componente que troca de classe em (a) ou (b) sai "não classificado (robustez)".

Exposição: o cache da configuração final (`scripts/qp1_comparacao.py --variaveis-r2`) não guarda `dias`, `delta_mi`, `mi_dia` nem
`mi_dia_valido` (pós-evento na QP1, nunca entraram no cache). A etapa `exposicao` os calcula com o mesmo `tcc.painel.sql_painel`
do preparo, a partir do MOT (data/interim/mot/results, só leitura), só para os baldes que a execução usa (0-9 no --so-tempo,
0-19 na conta), e grava um anexo por balde (<exposicao>/exposicao/balde=N, meta/balde=N.json), ligado ao cache por
`test_id_ini`; cada linha do cache tem de ter a sua e, linha a linha, o mesmo ano que fecha, `test_mileage_ini` e `idade_ini`
do cache (a contagem de divergências vai no meta do anexo, e com qualquer divergência nada se grava). Custo medido no preparo da configuração final: ~145 s e ~20 GiB por
grupo de 5 baldes com os itens (`preparar_log.jsonl` do cache); o anexo não lê os itens.

Modo --so-tempo (ensaio de máquina): ajusta os três modelos nos alvos pedidos e grava só tempo, memória (RSS
e pico), linhas e convergência; nenhum Brier, nenhum Δ, e não lê os baldes 10-19.

Interromper e retomar: arquivo <saida>/PARAR (parada calma entre passos, sai com código 3), Ctrl+C (130), SIGTERM (143). Cada alvo
grava <saida>/alvos/<alvo>.json (no --so-tempo, <saida>/so_tempo/<alvo>.json) de forma atômica e, na conta, cada modelo ajustado
vira checkpoint em --modelos; rodar o mesmo comando pula o que está pronto com a mesma configuração e código compatível.

Escolhas próprias (não estão no critério; a mais simples em cada ponto):
  - linhas com sentinela candidata no km de uma das pontas saem (o `delta_mi` dela não é confiável; a QP1 a trata como faltante);
  - os nós das duas *splines*, a padronização de `dias` e `delta_mi` e os percentis saem das linhas de ajuste (baldes 0-9, todos
    os anos da QP2), os nós por alvo; `dias` não é winsorizado (o critério só pede `mi_dia` e `delta_mi`); `mi_dia` é winsorizado e
    registrado, mas não entra no modelo (é uma alternativa de U que não foi escolhida);
  - vocabulário de combustível e de ano que fecha: o das linhas de ajuste da QP2; make × model e make, os da QP1 (top-500 de
    2006-2020 sem as vans);
  - BS_nulo usa a taxa do ajuste (como o nulo da QP1), não a da medida;
  - o global roda se pedido, com nível 95 % (como na QP1), fora do m de Bonferroni e marcado `descritivo`;
  - classe final: subsistema que fica sem modelo numa robustez também sai "não classificado (robustez)";
  - S e o seu IC só quando Δ_T + Δ_U > 0; IC normal com erro-padrão do bootstrap, como o do Δ;
  - robustez (b): "monotonicidade por veículo" = nenhum intervalo do carro com `delta_negativo` no painel inteiro (usa o futuro
    do carro, aceitável porque a QP2 é inferência e o filtro é só de robustez).

Uso (ensaio de máquina, primeiro):
  uv run --extra boost python scripts/qp2_tempo_ou_uso.py --so-tempo --alvos s20174 s20232
Uso (conta):
  uv run --extra boost python scripts/qp2_tempo_ou_uso.py --alvos todos
Uso (classe final, depois da principal e das duas robustezes):
  uv run --extra boost python scripts/qp2_tempo_ou_uso.py --consolidar-robustez
Saída: --saida (padrão reports/qp2/): alvos/<alvo>.json, classes.csv e classes.json (só se todos os alvos têm a mesma
       configuração e código compatível), contagem_medida.json, execucoes/, estado.json, classe_final.csv/json; no
       --so-tempo, so_tempo/<alvo>.json e execucoes/.
"""
from __future__ import annotations

import argparse
import gc
import json
import signal
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import duckdb
import numpy as np
import scipy.sparse as sp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import qp1_comparacao as cq  # noqa: E402
from qp1_discriminacao import raiz_dados  # noqa: E402
from tcc import comparacao as cmp  # noqa: E402
from tcc.balanceamento import INICIO_POR_AMOSTRA, sql_inspecoes  # noqa: E402
from tcc.candidatos import Logistica, Nulo, Otimizador, Vocab  # noqa: E402
from tcc.painel import sql_painel  # noqa: E402
from tcc.proveniencia import _git, metadados  # noqa: E402
from tcc.validacao import BALDES_TESTE, sql_balde, sql_existe_nas_duas_pontas  # noqa: E402

BALDES_AJUSTE_B = range(0, 10)
BALDES_MEDIDA_B = range(10, 20)
MARGEM = 0.002  # margem de relevância principal
MARGENS_DE_LEITURA = (0.0, 0.002, 0.01)  # só descritivo; a régua é MARGEM
LIMIAR_FALHAS = cmp.LIMIAR_FALHAS_TESTE  # 200 falhas nos baldes 10-19 para entrar no Bonferroni
OTIMIZADOR = Otimizador(float64=True, tol=1e-4, max_iter=500)  # o da configuração final
N_NOS = 8  # a regra da QP1 (tcc.candidatos.Preparo)
PERCENTIS = (0.01, 0.99)
MODELOS = {"completo": ("T", "U", "C"), "sem_T": ("U", "C"), "sem_U": ("T", "C")}
COLUNAS_BS = ("completo", "sem_T", "sem_U", "nulo")  # a ordem das colunas do bootstrap
CATS_B = ("make_model", "make", "fuel_type")
WINSOR = ("test_mileage_ini", "delta_mi", "mi_dia")
INICIO_UNIDADE_VERIFICADA = 2022  # tcc.painel.INICIO_MILHAS_ASSUMIDAS
ROBUSTEZ = {"nenhuma": "", "a": f" AND e.ano_ini >= {INICIO_UNIDADE_VERIFICADA}", "b": " AND e.km_monotono"}
# o código de que cada coisa depende: o cache (como em scripts/qp1_discriminacao.py), o anexo e as saídas desta pergunta
DEP_CACHE = ["src", "scripts/qp1_comparacao.py", "scripts/crosswalk_2018.py"]
DEP_EXPOSICAO = ["src", "scripts/qp2_tempo_ou_uso.py"]
DEP_SAIDA = ["src", "scripts/qp1_comparacao.py", "scripts/qp1_discriminacao.py", "scripts/qp2_tempo_ou_uso.py"]
VANS = "dados_curados/vans/excluir_modelos.csv"
QUANTIS_GRADE = tuple(round(0.05 + 0.1 * i, 2) for i in range(10))  # grade das isóclinas: quantis 5 %, 15 %, ..., 95 %
SEM_METRICA = ("brier", "delta", "dskill", "ic_", "classe", "parte_tempo", "log_loss", "isoclinas", "gradiente")  # chaves que o --so-tempo não grava


# ----------------------------------------------------------------------------------------------------------------------
# guarda dos baldes: o que esta execução pode ler
# ----------------------------------------------------------------------------------------------------------------------
_PERMITIDOS: set[int] = set(BALDES_AJUSTE_B)
LIDOS: set[int] = set()  # todo balde de que algum arquivo foi listado para leitura (vai no resumo e nos testes)


def configura_baldes(so_tempo: bool) -> None:
    """--so-tempo: só os baldes de ajuste; na conta, ajuste e medida. Os 80-99 nunca."""
    global _PERMITIDOS
    _PERMITIDOS = set(BALDES_AJUSTE_B) | (set() if so_tempo else set(BALDES_MEDIDA_B))
    LIDOS.clear()


def arquivos_b(raiz: Path, tipo: str, baldes) -> list[str]:
    """Os Parquet de `tipo` (painel, longo, exposicao) dos `baldes`, depois de conferir que todos são permitidos."""
    baldes = list(baldes)
    proibidos = sorted(b for b in baldes if b in BALDES_TESTE or b not in _PERMITIDOS)
    if proibidos:
        raise RuntimeError(f"leitura recusada dos baldes {proibidos} (permitidos: {sorted(_PERMITIDOS)}; 80-99 nunca)")
    LIDOS.update(baldes)
    return [str(f) for b in baldes for f in sorted((Path(raiz) / tipo / f"balde={b}").glob("*.parquet"))]


# ----------------------------------------------------------------------------------------------------------------------
# proveniência
# ----------------------------------------------------------------------------------------------------------------------
_PROV: dict = {}


def prov() -> dict:
    """`metadados` deste script no início do processo, mais a assinatura do código (para parar se ele mudar no meio)."""
    if not _PROV:
        _PROV.update(metadados(__file__))
        _PROV["_assinatura"] = cq.assinatura_codigo()
    return {k: v for k, v in _PROV.items() if not k.startswith("_")}


def prov_agora() -> dict:
    from datetime import datetime, timezone
    prov()
    if cq.assinatura_codigo() != _PROV["_assinatura"]:
        raise cq.CodigoMudou("o commit ou o código não commitado mudou desde o início da execução")
    return {**prov(), "gerado_em": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def exige_commitado() -> None:
    """Número só nasce de código commitado."""
    if prov().get("codigo_nao_commitado") is not False:
        sys.exit("código não commitado em src/ ou scripts/: commite antes de rodar")


def sem_mudanca(commit: str | None, dependencias: list[str]) -> bool:
    """Os arquivos de `dependencias` são os mesmos em `commit` e no HEAD."""
    if not commit:
        return False
    if commit == _git(ROOT, "rev-parse", "HEAD"):
        return True
    return _git(ROOT, "diff", "--name-only", commit, "HEAD", "--", *dependencias) == ""


def compativel(meta: dict, dependencias: list[str] = DEP_SAIDA) -> bool:
    """Um artefato gravado se reaproveita se o código que o gravou e o atual estão commitados e não mudaram onde importa."""
    return (prov().get("codigo_nao_commitado") is False and meta.get("codigo_nao_commitado") is False
            and sem_mudanca(meta.get("commit"), dependencias))


# ----------------------------------------------------------------------------------------------------------------------
# cache da configuração final e anexo de exposição
# ----------------------------------------------------------------------------------------------------------------------
def confere_cache(raiz: Path, baldes, insumos_sha: str) -> dict[int, str]:
    """balde → commit do cache, depois de conferir cada balde: código commitado, mesmos insumos, colunas da configuração final e
    código de que o cache depende (DEP_CACHE) igual ao do HEAD. Outra mudança em scripts/ não invalida o cache."""
    out = {}
    for b in baldes:
        f = raiz / "meta" / f"balde={b}.json"
        if not f.exists():
            sys.exit(f"cache sem o balde {b}: {f}")
        m = json.loads(f.read_text())
        if m.get("codigo_nao_commitado") is not False or m.get("insumos_sha256") != insumos_sha:
            sys.exit(f"cache inválido no balde {b}: código não commitado ou insumos diferentes")
        if m.get("variaveis_r2") is not True:
            sys.exit(f"cache do balde {b} sem as colunas da configuração final (prepare com --variaveis-r2)")
        if not sem_mudanca(m.get("commit"), DEP_CACHE):
            sys.exit(f"cache do balde {b}: o código de que ele depende mudou desde {str(m.get('commit'))[:7]}")
        out[b] = m["commit"]
    return out


def sql_exposicao(painel: str) -> str:
    """As colunas da exposição de uso de cada intervalo, sobre a saída de `tcc.painel.sql_painel` do carro inteiro."""
    return f"""SELECT test_id_ini, dias, delta_mi, mi_dia, coalesce(mi_dia_valido, false) AS mi_dia_valido,
                      coalesce(km_sentinela_candidata_fim, false) AS km_sentinela_candidata_fim,
                      year(test_date_ini)::INT AS ano_ini,
                      NOT bool_or(coalesce(delta_negativo, false)) OVER (PARTITION BY vehicle_id) AS km_monotono,
                      year(test_date_fim)::INT AS _ano_fim, test_mileage_ini AS _test_mileage_ini,
                      idade_ini AS _idade_ini
               FROM {painel}"""


# conferência linha a linha do anexo contra o cache: coluna do cache → coluna do anexo que tem de ser igual
CONFERE_LINHA = {"ano_fim": "_ano_fim", "test_mileage_ini": "_test_mileage_ini", "idade_ini": "_idade_ini"}


def sql_divergencias(ex: str) -> str:
    """Por balde: linhas do anexo e quantas divergem do cache em cada coluna de CONFERE_LINHA (IS DISTINCT FROM: nulo
    de um lado só também diverge). `ex` tem as colunas do anexo e as do cache com prefixo c_."""
    cols = ", ".join(f"count(*) FILTER (WHERE c_{c} IS DISTINCT FROM {e}) AS d_{c}" for c, e in CONFERE_LINHA.items())
    return f"SELECT balde, count(*) AS n, {cols} FROM {ex} GROUP BY 1"


def exposicao_valida(raiz_e: Path, b: int, commit_cache: str) -> tuple[bool, str]:
    f = raiz_e / "meta" / f"balde={b}.json"
    if not f.exists() or not (raiz_e / "exposicao" / f"balde={b}").exists():
        return False, "ausente"
    m = json.loads(f.read_text())
    if m.get("codigo_nao_commitado") is not False:
        return False, "gravada com código não commitado"
    if m.get("cache_commit") != commit_cache:
        return False, "de outro cache"
    if m.get("divergencias") != 0:
        return False, "sem a conferência linha a linha contra o cache, ou com divergência"
    if not sem_mudanca(m.get("commit"), DEP_EXPOSICAO):
        return False, f"código mudou desde {str(m.get('commit'))[:7]}"
    return True, "ok"


def preparar_exposicao(dados: Path, cache: Path, raiz_e: Path, baldes, commits_cache: dict[int, str], grupo: int,
                       threads: int, memoria: str, registro: dict) -> None:
    """Grava o anexo de exposição dos baldes que faltam (ou cujo anexo não vale mais), de `grupo` em `grupo` baldes."""
    import shutil
    falta = [b for b in baldes if not exposicao_valida(raiz_e, b, commits_cache[b])[0]]
    registro["exposicao_feita"] = falta
    if not falta:
        return
    exige_commitado()
    for d in ("exposicao", "meta"):
        (raiz_e / d).mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute(f"SET threads={threads}; SET memory_limit='{memoria}'; SET preserve_insertion_order=false; "
                f"SET temp_directory='{raiz_e / 'duckdb_tmp'}';")
    res = cq.lista(cq.particoes(Path(dados) / "results", range(2006, 2026)))
    for i in range(0, len(falta), grupo):
        g = falta[i:i + grupo]
        cq.checa_parada(f"exposição, antes dos baldes {g}")
        t0 = time.time()
        for b in g:  # o que sobrou de um preparo interrompido
            shutil.rmtree(raiz_e / "exposicao" / f"balde={b}", ignore_errors=True)
            (raiz_e / "meta" / f"balde={b}.json").unlink(missing_ok=True)
        fonte = (f"(SELECT * FROM read_parquet({res}, hive_partitioning=true) "
                 f"WHERE {sql_balde('vehicle_id')} IN ({', '.join(map(str, g))}))")
        con.execute(f"CREATE OR REPLACE TABLE insp AS "
                    f"{sql_inspecoes(fonte, INICIO_POR_AMOSTRA['completo'], primeiro_uso='momento')}")
        con.execute(f"CREATE OR REPLACE TABLE painel AS {sql_painel('insp', atributos='momento')}")
        con.execute("DROP TABLE insp")
        pc = cq.lista(arquivos_b(cache, "painel", g))
        cc = ", ".join(f"{c} AS c_{c}" for c in CONFERE_LINHA)
        con.execute(f"""CREATE OR REPLACE TABLE ex AS
            SELECT e.*, c.* EXCLUDE (test_id_ini) FROM ({sql_exposicao('painel')}) e
            JOIN (SELECT test_id_ini, balde, {cc} FROM read_parquet({pc}, hive_partitioning=true)) c
            USING (test_id_ini)""")
        con.execute("DROP TABLE painel")
        n_cache = dict(con.sql(f"SELECT balde, count(*) FROM read_parquet({pc}, hive_partitioning=true) "
                               "GROUP BY 1").fetchall())
        conf = {int(r[0]): {"n": int(r[1]), **{c: int(v) for c, v in zip(CONFERE_LINHA, r[2:])}}
                for r in con.sql(sql_divergencias("ex")).fetchall()}
        n_ex = {b: v["n"] for b, v in conf.items()}
        if any(n_cache.get(b, 0) != n_ex.get(b, 0) for b in g):
            sys.exit(f"exposição: linhas do cache sem anexo (cache {n_cache}, anexo {n_ex}); o painel mudou?")
        div = {b: {c: conf.get(b, {}).get(c, 0) for c in CONFERE_LINHA} for b in g}
        if any(sum(d.values()) for d in div.values()):
            sys.exit(f"exposição: anexo diverge do cache linha a linha {div}; nada gravado (o painel mudou?)")
        fora = ", ".join(list(CONFERE_LINHA.values()) + [f"c_{c}" for c in CONFERE_LINHA])
        con.execute(f"COPY (SELECT * EXCLUDE ({fora}) FROM ex) TO '{raiz_e / 'exposicao'}' "
                    "(FORMAT parquet, COMPRESSION zstd, PARTITION_BY (balde), OVERWRITE_OR_IGNORE)")
        con.execute("DROP TABLE ex")
        seg = round(time.time() - t0, 1)
        for b in g:  # o meta por último: marca o balde como pronto
            cq.grava_json(raiz_e / "meta" / f"balde={b}.json",
                          {"balde": b, "linhas": int(n_ex.get(b, 0)), "cache": str(cache), "cache_commit": commits_cache[b],
                           "divergencias": int(sum(div[b].values())), "divergencias_por_coluna": div[b],
                           "conferencia_linha_a_linha": {f"cache.{c}": f"painel.{e.lstrip('_')}" if c != "ano_fim" else
                                                         "year(painel.test_date_fim)" for c, e in CONFERE_LINHA.items()},
                           **prov_agora()})
        registro.setdefault("exposicao", []).append({"baldes": g, "segundos": seg, "pico_rss_gib": cq.pico_rss_gib(),
                                                     "threads": threads, "memoria": memoria})
        print(f"exposição {g}: {seg} s", flush=True)
    con.close()


def confere_exposicao(raiz_e: Path, baldes, commits_cache: dict[int, str]) -> dict[int, str]:
    out = {}
    for b in baldes:
        ok, motivo = exposicao_valida(raiz_e, b, commits_cache[b])
        if not ok:
            sys.exit(f"anexo de exposição do balde {b}: {motivo} (rode sem --sem-preparar)")
        out[b] = json.loads((raiz_e / "meta" / f"balde={b}.json").read_text())["commit"]
    return out


# ----------------------------------------------------------------------------------------------------------------------
# leitura das linhas da QP2
# ----------------------------------------------------------------------------------------------------------------------
@dataclass
class Dados:
    vehicle_id: np.ndarray
    idade: np.ndarray
    km: np.ndarray
    dias: np.ndarray
    delta_mi: np.ndarray
    ano_fim: np.ndarray
    cat: np.ndarray  # n × len(CATS_B), −1 = fora do vocabulário
    y: np.ndarray

    def __len__(self):
        return len(self.y)


class LeitorB:
    """As linhas da QP2 (cache + anexo), por alvo e por baldes, com o km e o delta_mi winsorizados."""

    def __init__(self, cache: Path, raiz_e: Path, robustez: str, threads: int, memoria: str):
        self.cache, self.raiz_e, self.robustez = Path(cache), Path(raiz_e), robustez
        self.con = duckdb.connect()
        self.con.execute(f"SET threads={threads}; SET memory_limit='{memoria}'; SET preserve_insertion_order=false;")
        self.limites: dict | None = None
        self.vocab: Vocab | None = None
        self.anos: list[int] = []

    def de_onde(self, baldes) -> str:
        """FROM e WHERE das linhas da QP2 nos `baldes` (sem a máscara do alvo)."""
        pf = cq.lista(arquivos_b(self.cache, "painel", baldes))
        ef = cq.lista(arquivos_b(self.raiz_e, "exposicao", baldes))
        return (f"read_parquet({pf}, hive_partitioning=true) p "
                f"JOIN read_parquet({ef}, hive_partitioning=true) e USING (test_id_ini) "
                f"WHERE NOT p.novo AND e.mi_dia_valido AND NOT coalesce(p.km_sentinela_candidata_ini, false) "
                f"AND NOT e.km_sentinela_candidata_fim{ROBUSTEZ[self.robustez]}{cq._EXCLUSAO.e('p.make', 'p.model')}")

    def _x(self, col: str) -> str:
        return {"test_mileage_ini": "p.test_mileage_ini", "delta_mi": "e.delta_mi", "mi_dia": "e.mi_dia"}[col]

    def fixa(self, ranking: Path, unidades: dict[str, bool]) -> dict:
        """Percentis p1/p99 e vocabulário, só das linhas de ajuste (baldes 0-9)."""
        d = self.de_onde(BALDES_AJUSTE_B)
        q = ", ".join(f"quantile_cont({self._x(c)}::DOUBLE, {list(PERCENTIS)}) AS {c}" for c in WINSOR)
        r = self.con.sql(f"SELECT count(*), {q} FROM {d}").fetchone()
        if not r[0]:
            sys.exit("nenhuma linha de ajuste da QP2 nos baldes 0-9")
        self.limites = {c: [float(v) for v in r[i + 1]] for i, c in enumerate(WINSOR)}
        top = self.con.sql(f"SELECT make, model FROM read_csv('{ranking}', types={{'make': 'VARCHAR', 'model': 'VARCHAR'}}) "
                           f"WHERE posicao <= {cq.TOP}{cq._EXCLUSAO.e()} ORDER BY posicao").fetchall()
        combust = [x[0] for x in self.con.sql(f"SELECT DISTINCT p.fuel_type FROM {d} AND p.fuel_type IS NOT NULL "
                                              "ORDER BY 1").fetchall()]
        self.anos = [int(x[0]) for x in self.con.sql(f"SELECT DISTINCT p.ano_fim FROM {d} ORDER BY 1").fetchall()]
        cats = {"make_model": [f"{m}|{o}" for m, o in top], "make": sorted({m for m, _ in top}), "fuel_type": combust}
        self.vocab = Vocab(cats, sorted(unidades), dict(unidades))
        for nome, valores in cats.items():
            self.con.execute(f"CREATE OR REPLACE TABLE v_{nome} (valor VARCHAR, codigo INTEGER)")
            if valores:
                self.con.executemany(f"INSERT INTO v_{nome} VALUES (?, ?)", [(v, i) for i, v in enumerate(valores)])
        return {"linhas_de_ajuste": int(r[0]), "percentis": list(PERCENTIS), "limites": self.limites,
                "anos_fim": self.anos, "combustiveis": combust, "make_model": len(cats["make_model"])}

    def _w(self, col: str) -> str:
        lo, hi = self.limites[col]
        return f"least(greatest({self._x(col)}::DOUBLE, {lo!r}), {hi!r})"

    def ler(self, baldes, alvo: str) -> Dados | None:
        if alvo == "global":
            y, junta, existe = "p.reprovou_fim", "", "true"
        else:
            lf = cq.lista(arquivos_b(self.cache, "longo", baldes))
            y = "coalesce(l.f, false)"
            junta = (f"LEFT JOIN (SELECT test_id_ini, bool_or(falhou_fim) AS f FROM read_parquet({lf}, "
                     f"hive_partitioning=true) WHERE unidade = '{alvo}' GROUP BY 1) l USING (test_id_ini)")
            existe = sql_existe_nas_duas_pontas(self.vocab.cruza[alvo], "p.taxonomia_ini", "p.taxonomia_fim")
        d = self.de_onde(baldes)
        frm, where = d.split(" WHERE ", 1)
        cats = {"make_model": "p.make || '|' || p.model", "make": "p.make", "fuel_type": "p.fuel_type"}
        joins = " ".join(f"LEFT JOIN v_{k} ON v_{k}.valor = {e}" for k, e in cats.items())
        t = self.con.sql(f"""
            SELECT p.vehicle_id, p.idade_ini::DOUBLE AS idade, {self._w('test_mileage_ini')} AS km, e.dias::DOUBLE AS dias,
                   {self._w('delta_mi')} AS delta_mi, p.ano_fim::INT AS ano_fim,
                   {", ".join(f"coalesce(v_{k}.codigo, -1) AS c_{k}" for k in cats)}, ({y})::TINYINT AS y
            FROM {frm} {junta} {joins}
            WHERE {where} AND {existe}
            ORDER BY p.vehicle_id, p.test_id_ini""").fetchnumpy()
        if len(t["y"]) == 0:
            return None
        f = lambda k: np.asarray(t[k], dtype=np.float64)  # noqa: E731
        out = Dados(np.asarray(t["vehicle_id"], dtype=np.int64), f("idade"), f("km"), f("dias"), f("delta_mi"),
                    np.asarray(t["ano_fim"], dtype=np.int32),
                    np.column_stack([np.asarray(t[f"c_{k}"], dtype=np.int32) for k in cats]),
                    np.asarray(t["y"], dtype=np.int8))
        if any(np.isnan(a).any() for a in (out.idade, out.km, out.dias, out.delta_mi)):
            raise RuntimeError(f"{alvo}: valor ausente numa variável da QP2 (idade, km, dias ou delta_mi)")
        return out


def contar_medida(leitor: LeitorB, unidades: dict[str, bool]) -> dict:
    """Falhas de cada subsistema (e do global) nas linhas de medida (baldes 10-19), com a existência nas duas pontas."""
    d = leitor.de_onde(BALDES_MEDIDA_B)
    frm, where = d.split(" WHERE ", 1)
    lf = cq.lista(arquivos_b(leitor.cache, "longo", BALDES_MEDIDA_B))
    con = leitor.con
    con.execute("CREATE OR REPLACE TABLE v_unid (unidade VARCHAR, cruza BOOLEAN)")
    con.executemany("INSERT INTO v_unid VALUES (?, ?)", list(unidades.items()))
    glob = con.sql(f"SELECT count(*), sum(p.reprovou_fim::INT) FROM {frm} WHERE {where}").fetchone()
    por = dict(con.sql(f"""
        WITH b AS (SELECT p.test_id_ini, p.taxonomia_ini, p.taxonomia_fim FROM {frm} WHERE {where})
        SELECT l.unidade, count(DISTINCT l.test_id_ini)
        FROM read_parquet({lf}, hive_partitioning=true) l JOIN b USING (test_id_ini) JOIN v_unid v USING (unidade)
        WHERE l.falhou_fim AND (v.cruza OR (b.taxonomia_ini = 'diretiva' AND b.taxonomia_fim = 'diretiva'))
        GROUP BY 1""").fetchall())
    falhas = {u: int(por.get(u, 0)) for u in sorted(unidades)}
    conf = sorted(u for u, n in falhas.items() if n >= LIMIAR_FALHAS)
    return {"baldes": [BALDES_MEDIDA_B.start, BALDES_MEDIDA_B.stop - 1], "linhas_global": int(glob[0]),
            "falhas_global": int(glob[1] or 0), "falhas_por_subsistema": falhas, "limiar": LIMIAR_FALHAS,
            "subsistemas_com_avaliacao_confiavel": conf, "m_bonferroni": len(conf)}


# ----------------------------------------------------------------------------------------------------------------------
# matrizes e ajuste
# ----------------------------------------------------------------------------------------------------------------------
def _onehot(codigos: np.ndarray, k: int) -> sp.csr_matrix:
    ok = codigos >= 0
    return sp.csr_matrix((np.ones(int(ok.sum()), np.float32), (np.flatnonzero(ok), codigos[ok])), shape=(len(codigos), k))


def _spline_csr(st, x: np.ndarray, pedaco: int = 2_000_000) -> sp.csr_matrix:
    """A base da *spline* em CSR, por pedaços (a matriz densa inteira não caberia com dezenas de milhões de linhas)."""
    return sp.vstack([sp.csr_matrix(st.transform(x[i:i + pedaco, None]).astype(np.float32))
                      for i in range(0, max(len(x), 1), pedaco)], format="csr")


class PreparoB:
    """Os três blocos da QP2 (T, U, C), ajustados nas linhas de ajuste do alvo; não usa o rótulo."""

    def __init__(self, vocab: Vocab, anos: list[int], n_nos: int = N_NOS):
        self.vocab, self.anos, self.n_nos = vocab, list(anos), n_nos

    def fit(self, d: Dados) -> "PreparoB":
        from sklearn.preprocessing import SplineTransformer
        mk = lambda: SplineTransformer(n_knots=self.n_nos, degree=3, knots="quantile", extrapolation="constant")  # noqa
        self.st_idade, self.st_km = mk().fit(d.idade[:, None]), mk().fit(d.km[:, None])
        self.z = {c: (float(getattr(d, c).mean()), float(getattr(d, c).std()) or 1.0) for c in ("dias", "delta_mi")}
        # referência das isóclinas (só descritivo): quantis e desvio dos dois eixos, mediana de dias e delta_mi, moda das
        # categóricas e do ano que fecha, todos das linhas de ajuste
        moda = lambda v: int(np.bincount(v[v >= 0]).argmax()) if (v >= 0).any() else -1  # noqa: E731
        self.ref = {"q_idade": np.quantile(d.idade, QUANTIS_GRADE).tolist(), "q_km": np.quantile(d.km, QUANTIS_GRADE).tolist(),
                    "dp_idade": float(d.idade.std()), "dp_km": float(d.km.std()),
                    "dias": float(np.median(d.dias)), "delta_mi": float(np.median(d.delta_mi)),
                    "ano_fim": int(np.bincount(d.ano_fim - d.ano_fim.min()).argmax() + d.ano_fim.min()),
                    "cat": [moda(d.cat[:, j]) for j in range(d.cat.shape[1])]}
        return self

    def _zcol(self, d: Dados, c: str) -> sp.csr_matrix:
        m, s = self.z[c]
        return sp.csr_matrix(((getattr(d, c) - m) / s).astype(np.float32)[:, None])

    def blocos(self, d: Dados) -> dict[str, sp.csr_matrix]:
        ano = np.searchsorted(self.anos, d.ano_fim)
        ano = np.where((ano < len(self.anos)) & (np.take(self.anos, np.minimum(ano, len(self.anos) - 1)) == d.ano_fim),
                       ano, -1)
        c = [_onehot(ano.astype(np.int64), len(self.anos))]
        c += [_onehot(d.cat[:, j], len(self.vocab.categorias[n])) for j, n in enumerate(CATS_B)]
        return {"T": sp.hstack([_spline_csr(self.st_idade, d.idade), self._zcol(d, "dias")], format="csr"),
                "U": sp.hstack([_spline_csr(self.st_km, d.km), self._zcol(d, "delta_mi")], format="csr"),
                "C": sp.hstack(c, format="csr")}

    @staticmethod
    def X(blocos: dict[str, sp.csr_matrix], modelo: str) -> sp.csr_matrix:
        return sp.hstack([blocos[b] for b in MODELOS[modelo]], format="csr")


def ajusta(X: sp.csr_matrix, y: np.ndarray) -> tuple[Logistica, dict]:
    """A logística da configuração final, com tempo e memória do trecho."""
    rss0 = cq.rss_gib()
    t0 = time.time()
    with cq.AmostraRSS() as amostra:
        m = Logistica(OTIMIZADOR).fit(X, y)
    return m, {"segundos_ajuste": round(time.time() - t0, 1), "rss_antes_gib": rss0,
               "pico_rss_ajuste_gib": round(amostra.pico_mib / 1024, 2), "pico_rss_processo_gib": cq.pico_rss_gib(),
               "colunas": int(X.shape[1]), "nnz": int(X.nnz), **m.resumo_convergencia(),
               "otim_mensagem": (getattr(m, "convergencia", {}) or {}).get("mensagem_lbfgs")}


class Checkpoint:
    """Preparo e modelos de um alvo em <modelos>/<alvo>/ (joblib + meta JSON com a configuração e o commit)."""

    def __init__(self, raiz: Path | None, alvo: str, config: dict):
        self.d = None if raiz is None else Path(raiz) / alvo
        self.config = cq.normaliza(config)

    def carrega(self, nome: str):
        if self.d is None or not (self.d / f"{nome}.json").exists():
            return None
        import joblib
        m = json.loads((self.d / f"{nome}.json").read_text())
        f = self.d / f"{nome}.joblib"
        if m.get("configuracao") != self.config or not compativel(m) or not f.exists() or cq.sha256(f) != m.get("sha256"):
            return None
        return joblib.load(f), m

    def grava(self, nome: str, obj, extra: dict) -> None:
        if self.d is None:
            return
        import io
        import joblib
        buf = io.BytesIO()
        joblib.dump(obj, buf)
        f = self.d / f"{nome}.joblib"
        cq.grava_atomico(f, buf.getvalue())
        cq.grava_json(self.d / f"{nome}.json", {"configuracao": self.config, "sha256": cq.sha256(f), **extra,
                                                **prov_agora()})


# ----------------------------------------------------------------------------------------------------------------------
# medida e classe (puras)
# ----------------------------------------------------------------------------------------------------------------------
def isoclinas(prep: "PreparoB", modelo: Logistica) -> dict:
    """Risco do modelo completo numa grade idade × km (quantis 5 %..95 % das linhas de ajuste, 10 × 10), com dias e delta_mi
    na mediana e as categóricas e o ano que fecha na moda; e o gradiente parcial padronizado do log-odds em cada eixo
    (derivada por diferença central × desvio-padrão do eixo, média sobre a grade). Só descritivo: não entra na classe."""
    r = prep.ref
    qi, qk = np.asarray(r["q_idade"]), np.asarray(r["q_km"])
    I, K = np.meshgrid(qi, qk, indexing="ij")

    def eta(idade, km):
        n = idade.size
        d = Dados(np.zeros(n, np.int64), idade.ravel(), km.ravel(), np.full(n, r["dias"]), np.full(n, r["delta_mi"]),
                  np.full(n, r["ano_fim"], np.int32), np.tile(np.asarray(r["cat"], np.int32), (n, 1)), np.zeros(n, np.int8))
        return modelo.eta(PreparoB.X(prep.blocos(d), "completo")).reshape(idade.shape)

    hi, hk = 0.01 * r["dp_idade"] or 1e-3, 0.01 * r["dp_km"] or 1.0
    gi = (eta(I + hi, K) - eta(I - hi, K)) / (2 * hi) * r["dp_idade"]
    gk = (eta(I, K + hk) - eta(I, K - hk)) / (2 * hk) * r["dp_km"]
    g = {"idade": float(gi.mean()), "km": float(gk.mean())}
    return {"grade": {"quantis": list(QUANTIS_GRADE), "idade": qi.tolist(), "km": qk.tolist(),
                      "risco_idade_por_km": cmp.sigmoide(eta(I, K)).tolist()},
            "referencia": {k: v for k, v in r.items() if k not in ("q_idade", "q_km")},
            "gradiente_padronizado": g,
            "parte_idade_no_gradiente": (abs(g["idade"]) / (abs(g["idade"]) + abs(g["km"]))
                                         if abs(g["idade"]) + abs(g["km"]) > 0 else None),
            "leitura": "isóclinas verticais (risco muda com a idade) = tempo; horizontais = uso; diagonais = mistura",
            "nota": "só descritivo (ao lado, sem decidir); controles na referência, não na média da frota"}


def classe_de(passa_t: bool, passa_u: bool) -> str:
    """A tabela de classes da QP2."""
    return {(True, False): "tempo", (False, True): "uso", (True, True): "misto"}.get((passa_t, passa_u), "nenhum")


def classe_na_margem(ic_inf_t: float, ic_inf_u: float, m: float) -> str:
    return classe_de(ic_inf_t > m, ic_inf_u > m)


def faixas_de_margem(ic_inf_t: float, ic_inf_u: float) -> list[dict]:
    """Segmentos de margem [de, ate) com a mesma classe, de 0 até depois do último ponto de quebra (os limites inferiores
    positivos dos ICs)."""
    bordas = [0.0] + sorted({float(v) for v in (ic_inf_t, ic_inf_u) if v > 0})
    seg: list[dict] = []
    for i, a in enumerate(bordas):
        b = bordas[i + 1] if i + 1 < len(bordas) else None
        meio = a + (b - a) / 2 if b is not None else a + 0.01
        c = classe_na_margem(ic_inf_t, ic_inf_u, meio)
        if seg and seg[-1]["classe"] == c:
            seg[-1]["ate"] = b
        else:
            seg.append({"de": a, "ate": b, "classe": c})
    return seg


def veredito_se_mantem(ic_inf: float, margem: float) -> dict:
    """Faixa de margens [de, ate) em que o veredito do relógio na margem principal (passa ou não) se mantém."""
    ic_inf = float(ic_inf)
    if ic_inf > margem:
        return {"passa": True, "de": 0.0, "ate": ic_inf}
    return {"passa": False, "de": max(0.0, ic_inf), "ate": None}


def medida(bs: np.ndarray, reps: np.ndarray, nivel: float, margem: float = MARGEM) -> dict:
    """Δ_T, Δ_U (com IC), a classe, S e a sensibilidade à margem. `bs` e `reps` nas colunas de COLUNAS_BS."""
    i = {c: k for k, c in enumerate(COLUNAS_BS)}
    dt = cmp.ic_dskill(bs, reps, i["completo"], i["sem_T"], i["nulo"], nivel)
    du = cmp.ic_dskill(bs, reps, i["completo"], i["sem_U"], i["nulo"], nivel)
    ti, ui = dt["ic_inf"], du["ic_inf"]
    classe = classe_na_margem(ti, ui, margem)
    s = None
    if dt["dskill"] + du["dskill"] > 0:
        rt = (reps[:, i["sem_T"]] - reps[:, i["completo"]]) / reps[:, i["nulo"]]
        ru = (reps[:, i["sem_U"]] - reps[:, i["completo"]]) / reps[:, i["nulo"]]
        with np.errstate(divide="ignore", invalid="ignore"):
            sr = rt / (rt + ru)
        sr = sr[np.isfinite(sr)]
        sv = dt["dskill"] / (dt["dskill"] + du["dskill"])
        s = {"S": sv, **(cmp._ic_normal(sv, sr, nivel) if len(sr) > 1 else {}),
             "nota": "S = Δ_T / (Δ_T + Δ_U); ao lado, não decide"}
    seg = faixas_de_margem(ti, ui)
    atual = next(x for x in seg if x["de"] <= margem and (x["ate"] is None or margem < x["ate"]))
    return {"brier": dict(zip(COLUNAS_BS, map(float, bs))), "delta_T": dt, "delta_U": du, "nivel": nivel,
            "margem": margem, "passa_T": bool(ti > margem), "passa_U": bool(ui > margem), "classe": classe, "parte_tempo": s,
            "classe_por_margem": {f"{m:g}": classe_na_margem(ti, ui, m) for m in MARGENS_DE_LEITURA},
            "faixa_da_classe_principal": {"de": atual["de"], "ate": atual["ate"]}, "segmentos_de_margem": seg,
            "veredito_se_mantem": {"delta_T": veredito_se_mantem(ti, margem), "delta_U": veredito_se_mantem(ui, margem)},
            "nota_margens": "só descritivo: a resposta é a classe na margem principal"}


# ----------------------------------------------------------------------------------------------------------------------
# um alvo
# ----------------------------------------------------------------------------------------------------------------------
def rodar_alvo(alvo: str, leitor: LeitorB, a, config: dict, cont: dict | None) -> dict:
    """Ajusta os três modelos (e, fora do --so-tempo, mede nos baldes 10-19). Devolve o JSON do alvo."""
    ck = Checkpoint(None if a.so_tempo else a.modelos, alvo, config)
    out: dict = {"alvo": alvo, "modelos": {}}
    cq.checa_parada(f"{alvo}: antes da leitura do ajuste")
    t0 = time.time()
    fit = leitor.ler(BALDES_AJUSTE_B, alvo)
    out["leitura_ajuste"] = {"segundos": round(time.time() - t0, 1), "rss_gib": cq.rss_gib(),
                             "pico_rss_processo_gib": cq.pico_rss_gib()}
    if fit is None or fit.y.min() == fit.y.max():
        out["sem_modelo"] = True
        out["linhas_ajuste"] = 0 if fit is None else len(fit)
        return out
    out.update({"sem_modelo": False, "linhas_ajuste": len(fit), "positivos_ajuste": int(fit.y.sum()),
                "veiculos_ajuste": int(len(np.unique(fit.vehicle_id)))})
    got = ck.carrega("preparo")
    if got is None:
        t0 = time.time()
        prep = PreparoB(leitor.vocab, leitor.anos).fit(fit)
        nulo = Nulo().fit(fit.y.astype(float))
        out["segundos_preparo"] = round(time.time() - t0, 1)
        ck.grava("preparo", {"prep": prep, "nulo": nulo}, {})
    else:
        prep, nulo = got[0]["prep"], got[0]["nulo"]
    mods: dict[str, Logistica] = {}
    blocos = None
    for nome in MODELOS:
        cq.checa_parada(f"{alvo}: antes do modelo {nome}")
        got = ck.carrega(nome)
        if got is not None:
            mods[nome] = got[0]
            out["modelos"][nome] = {**got[1].get("ajuste", {}), "do_checkpoint": True}
            continue
        if blocos is None:
            t0 = time.time()
            blocos = prep.blocos(fit)
            out["segundos_matriz"] = round(time.time() - t0, 1)
        X = prep.X(blocos, nome)
        print(f"{alvo}: ajustando {nome} ({X.shape[0]} linhas × {X.shape[1]} colunas)", flush=True)
        mods[nome], info = ajusta(X, fit.y)
        del X
        gc.collect()
        out["modelos"][nome] = info
        ck.grava(nome, mods[nome], {"ajuste": info})
    del blocos, fit
    gc.collect()
    if a.so_tempo:
        return out

    # medida nos baldes 10-19, balde a balde (um carro nunca cruza baldes: a soma por veículo se concatena)
    t0 = time.time()
    somas, nvs, n, falhas = [], [], 0, 0
    for b in BALDES_MEDIDA_B:
        cq.checa_parada(f"{alvo}: medida, antes do balde {b}")
        d = leitor.ler([b], alvo)
        if d is None:
            continue
        bl = prep.blocos(d)
        p = [cmp.sigmoide(mods[m].eta(prep.X(bl, m))) for m in MODELOS] + [cmp.sigmoide(nulo.eta(len(d)))]
        sq = np.column_stack([(pi - d.y) ** 2 for pi in p])
        _, s, nv = cmp.agrega_por_veiculo(d.vehicle_id, sq)
        somas.append(s)
        nvs.append(nv)
        n += len(d)
        falhas += int(d.y.sum())
        del d, bl, p, sq
        gc.collect()
    soma, n_v = np.vstack(somas), np.concatenate(nvs)
    bs = soma.sum(axis=0) / n_v.sum()
    reps = cmp.bootstrap_brier(soma, n_v, a.bootstrap, a.semente)
    confiavel = alvo == "global" or falhas >= LIMIAR_FALHAS
    m_bonf = cont["m_bonferroni"]
    nivel = 0.95 if alvo == "global" else cmp.nivel_bonferroni(max(1, m_bonf))
    out.update({"linhas_medida": n, "falhas_medida": falhas, "veiculos_medida": int(len(n_v)),
                "avaliacao_confiavel": confiavel, "m_bonferroni": m_bonf, "segundos_medida": round(time.time() - t0, 1),
                "taxa_nulo_ajuste": float(1 / (1 + np.exp(-nulo.c))), **medida(bs, reps, nivel, MARGEM),
                "isoclinas": isoclinas(prep, mods["completo"])})
    if alvo == "global":  # fora da tabela do critério: a QP2 é por componente
        out.update({"descritivo": True, "nota_global": "alvo global: só descritivo, fora da tabela do critério da QP2 "
                                                       "e do m de Bonferroni (nível 95 %)"})
    else:
        out["descritivo"] = False
    return out


def sem_metrica(obj) -> bool:
    """Nenhuma chave de métrica (Brier, Δ, IC, classe, S) em lugar nenhum do objeto (a regra do --so-tempo)."""
    if isinstance(obj, dict):
        return all(not any(str(k).startswith(p) for p in SEM_METRICA) and sem_metrica(v) for k, v in obj.items())
    if isinstance(obj, list):
        return all(sem_metrica(v) for v in obj)
    return True


def consolidar(saida: Path, config: dict) -> tuple[list[dict], list[str]]:
    """classes.csv e classes.json: uma linha por alvo pronto. Recusa (não grava nada) se algum alvos/*.json tem outra
    configuração ou foi gravado com código incompatível; devolve (linhas, recusados)."""
    cfg = cq.normaliza(config)
    linhas, recusados = [], []
    for f in sorted((saida / "alvos").glob("*.json")):
        r = json.loads(f.read_text())
        if r.get("configuracao") != cfg:
            recusados.append(f"{f.name}: configuração diferente")
            continue
        if not compativel(r):
            recusados.append(f"{f.name}: código incompatível ou não commitado")
            continue
        if r.get("sem_modelo"):
            linhas.append({"alvo": r["alvo"], "sem_modelo": True})
            continue
        linhas.append({"alvo": r["alvo"], "sem_modelo": False, "descritivo": r.get("descritivo", r["alvo"] == "global"),
                       "classe": r["classe"],
                       "avaliacao_confiavel": r["avaliacao_confiavel"], "falhas_medida": r["falhas_medida"],
                       "delta_T": r["delta_T"]["dskill"], "delta_T_ic_inf": r["delta_T"]["ic_inf"],
                       "delta_T_ic_sup": r["delta_T"]["ic_sup"], "delta_U": r["delta_U"]["dskill"],
                       "delta_U_ic_inf": r["delta_U"]["ic_inf"], "delta_U_ic_sup": r["delta_U"]["ic_sup"],
                       "S": (r.get("parte_tempo") or {}).get("S"), "nivel": r["nivel"],
                       **{f"classe_m_{k}": v for k, v in r["classe_por_margem"].items()},
                       "classe_vale_de": r["faixa_da_classe_principal"]["de"],
                       "classe_vale_ate": r["faixa_da_classe_principal"]["ate"]})
    if recusados:
        return linhas, recusados
    campos = list(dict.fromkeys(c for r in linhas for c in r))
    if linhas:
        cq.grava_csv(saida / "classes.csv", campos, linhas)
        cq.grava_json(saida / "classes.json", {"configuracao": cfg, "alvos": linhas,
                                               "nota": "global: descritivo, fora da tabela do critério", **prov_agora()},
                      indent=2)
    return linhas, []


# comparáveis entre a execução principal e as de robustez (o resto, como os percentis, muda com o filtro)
CHAVES_ROBUSTEZ = ("modo", "margem", "otimizador", "n_nos", "modelos", "bootstrap", "semente", "m_bonferroni",
                   "insumos_sha256", "exclusao_modelos_sha256", "cache_commits")
NAO_CLASSIFICADO = "não classificado (robustez)"


def classe_final(principal: dict, robustas: dict[str, dict | None]) -> tuple[str, str]:
    """(classe final, motivo) de um alvo, dada a linha de classes.json da principal e as de cada robustez (None = ausente).
    Critério da QP2: componente que troca de classe em (a) ou (b) não se classifica."""
    if principal.get("sem_modelo"):
        return "sem modelo", "sem modelo na execução principal"
    if principal.get("descritivo"):
        return "descritivo (global)", "o global fica fora da tabela do critério"
    falta = [k for k, r in robustas.items() if r is None]
    if falta:
        return "pendente", f"robustez {', '.join(falta)} sem este alvo"
    # escolha própria: robustez sem modelo não confirma a classe, então o alvo não se classifica
    troca = [k for k, r in robustas.items() if r.get("sem_modelo") or r.get("classe") != principal["classe"]]
    if troca:
        return NAO_CLASSIFICADO, "classe diferente (ou sem modelo) em " + ", ".join(
            f"{k}: {robustas[k].get('classe', 'sem modelo')}" for k in troca)
    return principal["classe"], "a mesma classe em (a) e (b)"


def consolidar_robustez(saida: Path) -> dict:
    """classe_final.csv e classe_final.json a partir dos classes.json da principal e de robustez_a e robustez_b."""
    arqs = {"principal": saida / "classes.json", "a": saida / "robustez_a" / "classes.json",
            "b": saida / "robustez_b" / "classes.json"}
    faltam = [str(p) for p in arqs.values() if not p.exists()]
    if faltam:
        sys.exit(f"--consolidar-robustez: faltam {faltam} (rode a conta principal e as de --robustez a e b)")
    d = {k: json.loads(p.read_text()) for k, p in arqs.items()}
    for k, esperado in (("principal", "nenhuma"), ("a", "a"), ("b", "b")):
        if d[k]["configuracao"].get("robustez") != esperado:
            sys.exit(f"--consolidar-robustez: {arqs[k]} não é da robustez {esperado}")
        if not compativel(d[k]):
            sys.exit(f"--consolidar-robustez: {arqs[k]} gravado com código incompatível ou não commitado")
        dif = [c for c in CHAVES_ROBUSTEZ if d[k]["configuracao"].get(c) != d["principal"]["configuracao"].get(c)]
        if dif:
            sys.exit(f"--consolidar-robustez: {arqs[k]} com configuração diferente da principal em {dif}")
    por = {k: {r["alvo"]: r for r in v["alvos"]} for k, v in d.items()}
    linhas = []
    for alvo, r in por["principal"].items():
        rob = {k: por[k].get(alvo) for k in ("a", "b")}
        c, motivo = classe_final(r, rob)
        linhas.append({"alvo": alvo, "classe_final": c, "classe_principal": r.get("classe"),
                       "classe_robustez_a": (rob["a"] or {}).get("classe"), "classe_robustez_b": (rob["b"] or {}).get("classe"),
                       "avaliacao_confiavel": r.get("avaliacao_confiavel"), "motivo": motivo})
    cq.grava_csv(saida / "classe_final.csv", list(linhas[0]) if linhas else ["alvo"], linhas)
    out = {"regra": "componente que troca de classe em (a) ou (b) não se classifica (robustez); o global é "
                    "descritivo", "fontes": {k: {"arquivo": str(p), "sha256": cq.sha256(p)} for k, p in arqs.items()},
           "alvos": linhas, **prov_agora()}
    cq.grava_json(saida / "classe_final.json", out, indent=2)
    return out


# ----------------------------------------------------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    dados_raiz = raiz_dados()
    rk = dados_raiz / "reports" / "qp1_base"
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--alvos", nargs="+", default=["todos"], help="'global', unidades (s<id>, g<i>), 'top20' ou 'todos'")
    ap.add_argument("--so-tempo", action="store_true",
                    help="ensaio de máquina: só os três ajustes; grava tempo, memória, linhas e convergência; não lê 10-19")
    ap.add_argument("--robustez", choices=sorted(ROBUSTEZ), default="nenhuma",
                    help="a: só intervalos que abrem em 2022+; b: só carros com odômetro monótono (saída própria)")
    ap.add_argument("--consolidar-robustez", action="store_true",
                    help="só lê os classes.json da principal, de robustez_a e de robustez_b e grava a classe final")
    ap.add_argument("--memoria", default="20GB", help="limite de memória do DuckDB (leitura e anexo)")
    ap.add_argument("--threads", type=int, default=12)
    ap.add_argument("--grupo", type=int, default=5, help="baldes por grupo no anexo de exposição")
    ap.add_argument("--sem-preparar", action="store_true", help="não grava o anexo de exposição (para se faltar)")
    ap.add_argument("--bootstrap", type=int, default=1000, help="réplicas (as da QP1)")
    ap.add_argument("--semente", type=int, default=20261006, help="semente (a da QP1)")
    ap.add_argument("--saida", type=Path, default=ROOT / "reports" / "qp2")
    ap.add_argument("--cache", type=Path, default=dados_raiz / "data" / "processed" / "qp1" / "painel_ate2025")
    ap.add_argument("--exposicao", type=Path, default=dados_raiz / "data" / "processed" / "qp2" / "exposicao_ate2025")
    ap.add_argument("--modelos", type=Path, default=dados_raiz / "data" / "processed" / "qp2" / "modelos")
    ap.add_argument("--dados", type=Path, default=dados_raiz / "data" / "interim" / "mot")
    ap.add_argument("--excluir-modelos", type=Path, default=dados_raiz / VANS)
    ap.add_argument("--ranking", type=Path, default=rk / "ranking_modelos" / "top500_2006_2020.csv")
    ap.add_argument("--ranking-2025", type=Path, default=rk / "ranking_modelos" / "top500_2006_2025.csv")
    ap.add_argument("--grafias", type=Path, default=rk / "grafias")
    a = ap.parse_args(argv)
    t_inicio = time.time()
    exige_commitado()
    if a.consolidar_robustez:
        out = consolidar_robustez(a.saida)
        print(json.dumps({r["alvo"]: r["classe_final"] for r in out["alvos"]}, ensure_ascii=False, indent=1))
        return 0
    saida = a.saida if a.robustez == "nenhuma" else a.saida / f"robustez_{a.robustez}"
    a.modelos = a.modelos if a.robustez == "nenhuma" else a.modelos / f"robustez_{a.robustez}"
    saida.mkdir(parents=True, exist_ok=True)
    configura_baldes(a.so_tempo)
    cq.configura_parada(saida / "PARAR")
    if (saida / "PARAR").exists():
        (saida / "PARAR").unlink()
        print("AVISO: PARAR de uma execução anterior apagado", flush=True)
    import shlex
    comando = shlex.join(["uv", "run", "--extra", "boost", "python", "scripts/qp2_tempo_ou_uso.py",
                          *(sys.argv[1:] if argv is None else argv)])
    estado = cq.Estado(saida / "estado.json", comando)
    estado.grava(situacao="rodando", so_tempo=a.so_tempo)
    signal.signal(signal.SIGTERM, cq._sinal)

    exc = cq.ler_exclusao(a.excluir_modelos, a.ranking, a.ranking_2025)
    cq.configura_exclusao(exc)
    isha = cq.Insumos(a.ranking, a.ranking_2025, a.grafias).sha256()
    baldes = sorted(_PERMITIDOS)
    registro: dict = {}
    resultados: dict[str, dict] = {}
    situacao, codigo = "terminado", 0
    config = None
    resumo: dict = {"pergunta": "QP2: tempo ou uso, por componente", "so_tempo": a.so_tempo, "robustez": a.robustez,
                    "margem": MARGEM, "margens_de_leitura": list(MARGENS_DE_LEITURA), "otimizador": OTIMIZADOR.config(),
                    "baldes_ajuste": [0, 9], "baldes_medida": None if a.so_tempo else [10, 19],
                    "exclusao_modelos": {k: v for k, v in (exc.descreve() or {}).items() if k != "lista"}}
    try:
        commits_cache = confere_cache(a.cache, baldes, isha)
        if not a.sem_preparar:
            estado.grava(rodando={"etapa": "exposição", "desde": cq.agora()})
            preparar_exposicao(a.dados, a.cache, a.exposicao, baldes, commits_cache, a.grupo, a.threads, a.memoria,
                               registro)
        commits_expo = confere_exposicao(a.exposicao, baldes, commits_cache)
        unidades = json.loads((a.cache / "unidades.json").read_text())
        leitor = LeitorB(a.cache, a.exposicao, a.robustez, a.threads, a.memoria)
        fixado = leitor.fixa(a.ranking, unidades)
        alvos = cq.resolver_alvos(a.alvos, leitor.vocab)
        cont = None
        if not a.so_tempo:
            cont = contar_medida(leitor, unidades)
            if a.robustez != "nenhuma":  # o m de Bonferroni é o da principal, fixo (não se reconta com o filtro)
                p = a.saida / "contagem_medida.json"
                if not p.exists():
                    sys.exit(f"--robustez {a.robustez}: rode antes a conta principal (falta {p}, que fixa o m)")
                princ = json.loads(p.read_text())
                if princ.get("robustez") != "nenhuma" or not compativel(princ):
                    sys.exit(f"{p}: não é da conta principal ou foi gravado com código incompatível")
                cont.update({"m_bonferroni_proprio": cont["m_bonferroni"], "m_bonferroni": princ["m_bonferroni"],
                             "m_bonferroni_de": {"arquivo": str(p), "sha256": cq.sha256(p),
                                                 "nota": "fixo da execução principal; o filtro não reconta o m"}})
            cq.grava_json(saida / "contagem_medida.json", {**cont, "robustez": a.robustez, **prov_agora()}, indent=2)
        config = {"modo": "so_tempo" if a.so_tempo else "conta", "robustez": a.robustez, "margem": MARGEM,
                  "otimizador": OTIMIZADOR.config(), "n_nos": N_NOS, "modelos": MODELOS,
                  "bootstrap": None if a.so_tempo else a.bootstrap, "semente": None if a.so_tempo else a.semente,
                  "m_bonferroni": None if cont is None else cont["m_bonferroni"], "insumos_sha256": isha,
                  "exclusao_modelos_sha256": exc.sha256, "cache_commits": sorted(set(commits_cache.values())),
                  "exposicao_commits": sorted(set(commits_expo.values())), "fixado": fixado}
        resumo.update({"alvos": alvos, "fixado_no_ajuste": fixado, "contagem_medida": cont,
                       "cache": {"pasta": str(a.cache), "commits": config["cache_commits"]},
                       "exposicao": {"pasta": str(a.exposicao), "commits": config["exposicao_commits"]}})
        pasta = saida / ("so_tempo" if a.so_tempo else "alvos")
        for k, alvo in enumerate(alvos):
            f = pasta / f"{alvo}.json"
            if f.exists():
                m = json.loads(f.read_text())
                if m.get("configuracao") == cq.normaliza(config) and compativel(m):
                    print(f"{alvo}: pronto, pulado", flush=True)
                    continue
            estado.grava(rodando={"alvo": alvo, "desde": cq.agora()}, alvos_feitos=k, alvos_total=len(alvos))
            t0 = time.time()
            r = rodar_alvo(alvo, leitor, a, config, cont)
            r.update({"segundos_alvo": round(time.time() - t0, 1), "pico_rss_processo_gib": cq.pico_rss_gib(),
                      "configuracao": cq.normaliza(config), **prov_agora()})
            if a.so_tempo and not sem_metrica({k_: v for k_, v in r.items() if k_ != "configuracao"}):
                raise RuntimeError("--so-tempo com métrica na saída")
            cq.grava_json(f, r, indent=2)
            resultados[alvo] = r
            print(json.dumps({"alvo": alvo, "segundos": r["segundos_alvo"], "classe": r.get("classe")},
                             ensure_ascii=False), flush=True)
    except cq.Parada as e:
        situacao, codigo = f"parado pelo arquivo PARAR ({e})", cq.SAIDA_PARADA
        (saida / "PARAR").unlink(missing_ok=True)
    except cq.CodigoMudou as e:
        situacao, codigo = f"recusado: {e}", cq.SAIDA_CODIGO_MUDOU
    except KeyboardInterrupt as e:
        sig = getattr(e, "signum", signal.SIGINT)
        situacao, codigo = f"interrompido ({signal.Signals(sig).name})", 128 + int(sig)
    except BaseException as e:
        estado.grava(situacao=f"erro: {type(e).__name__}: {e}")
        raise
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    if not a.so_tempo and codigo == 0 and config is not None:
        resumo["classes"], recusados = consolidar(saida, config)
        if recusados:
            situacao, codigo = f"classes.csv não gravado: alvos incompatíveis {recusados}", 5
    resumo.update({"situacao": situacao, "registro": registro, "baldes_lidos": sorted(LIDOS),
                   "alvos_nesta_execucao": sorted(resultados), "segundos_total": round(time.time() - t_inicio, 1),
                   "pico_rss_gib": cq.pico_rss_gib(), **prov()})
    if a.so_tempo:
        resumo.pop("classes", None)
    carimbo = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
    cq.grava_json(saida / "execucoes" / f"resumo_{'so_tempo_' if a.so_tempo else ''}{carimbo}.json", resumo, indent=2)
    estado.grava(situacao=situacao, codigo_de_saida=codigo, rodando=None)
    if codigo:
        print(f"{situacao}. O que estava pronto ficou salvo. Para retomar:\n  {comando}", flush=True)
    return codigo


if __name__ == "__main__":
    sys.exit(main())
