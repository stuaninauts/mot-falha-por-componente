#!/usr/bin/env python3
"""
Comparação de técnicas da QP1 (configuração base).

Este script só executa o critério; a partição e a seleção da variante estão em tcc.validacao, as métricas, o bootstrap,
a margem e a regra de decisão em tcc.comparacao, os candidatos e as variáveis em tcc.candidatos, as grafias em tcc.grafias.

Insumos, gerados antes por `scripts/tabela_de_grafias.py` e `scripts/ranking_modelos.py`:
  --grafias      as tabelas fechadas de grafia (make × model e make), aplicadas ao make × model **do momento**;
  --ranking      o top-500 de 2006–2020 sobre essa chave: universo, faixas e vocabulário de make × model da QP1;
  --ranking-2025 o top-500 de 2006–2025: os pares dele fora do de 2006–2020 são o estrato descritivo "modelos novos" do
                 teste (entram como make × model desconhecido; marca conhecida, se for), que não altera o vencedor.
O sha256 dos quatro arquivos (`insumos_sha256`) vai na proveniência do cache.

Etapas (cache em <cache>/painel_ate<ano>/, padrão data/processed/qp1_base/):
  1. preparar  - monta o painel (`sql_painel` com os atributos do momento) e o estado por unidade
                 (`sql_componentes`) **por balde de carros**, aplica as grafias, guarda o top-500 de 2006–2020 (e, só no
                 teste, os modelos novos) e grava um Parquet por balde, com meta/balde=N.json (commit). Um balde em cache
                 só se reaproveita se a proveniência bate com o código atual (`cache_valido`).
  2. contar    - a verificação logo depois do sorteio: falhas e intervalos de cada alvo e da faixa 101–500 em cada
                 conjunto, **no painel** e pela regra do critério. Daí saem, por código, "base sem positivo" (subcoorte),
                 "sem modelo" (baldes 0–69) e "sem avaliação confiável" (< 200 falhas no teste).
  3. ajustar   - por alvo: piso, logística com idade em spline, landmark por faixa de idade e XGBoost na GPU; base e
                 variante (só alvos por subsistema); curva de aprendizado; k do boosting pela log-loss corrigida na
                 validação interna (baldes 70–79, anos de treino).
  4. avaliar   - (fase completa) recalibração logística em 2021–22 de todos os candidatos, teste em 2023–25, métricas em
                 todos os modelos e na faixa 101–500, IC de Δskill por bootstrap de veículos para todos os pares, regra de
                 decisão com a margem de 0,01; métricas, sem IC nem decisão, no
                 estrato "modelos novos" (marca conhecida e marca nova à parte).

Quilometragem: os percentis p1/p99 de `test_mileage_ini` e `mi_dia_anterior` (depois de o inválido virar
faltante) saem uma vez das linhas da base - baldes 0–9, conjunto de treino - e valem para todo lote; vão no resumo.

Otimizador da logística e do landmark (base e variante; preparo da configuração final): --otimizador-float64,
--otimizador-tol e --otimizador-max-iter (tcc.candidatos.Otimizador). Sem elas, o ajuste é o da configuração base (float32,
tol 1e-4, 500 iterações). Cada ajuste grava como o L-BFGS parou (iterações, motivo, aviso de convergência, gradiente
máximo; no landmark, por faixa) no checkpoint, no CSV da validação (colunas otim_*) e no resumo (otimizador_por_ajuste).

Preparo da configuração final, sem mudar o padrão (sem as flags, tudo é como na configuração base):
  --saida <pasta>  todas as saídas (estado.json, PARAR, execucoes/, contagens, validacao/, escolha_k/, metricas/, ic/,
                   decisao/, resumo.json...) vão para ela; padrão reports/qp1_base (no ensaio, .../ensaio). Pasta
                   própria exige `--modelos` próprio, e nenhuma das duas pode estar dentro da configuração base (nem conter);
                   --excluir-modelos e --so-tempo exigem pasta própria; preparar fora da saída padrão não escreve
                   no cache da configuração base (use --cache próprio).
  --excluir-modelos <csv>  pares make × model (colunas make, model; grafia já unificada, a chave do top-500 de
                   2006–2020) que saem do universo da QP1 em todo conjunto (treino, validação interna, calibração e teste)
                   e no estrato "modelos novos", ANTES de contar e de ajustar: o filtro é na leitura do cache (que não
                   muda). Saem também do vocabulário de make × model e de make. As faixas de volume ficam as do ranking
                   (as posições não se refazem). O resumo grava caminho, sha256, os pares e as linhas removidas por
                   recorte (`exclusao_modelos`). Par fora dos dois rankings para a execução (grafia não unificada?).
  --so-tempo       ensaio de tempo (fase completa): só ajusta a logística e o landmark (base e variante, como na
                   configuração base), sem checkpoints, sem validação interna, sem calibração e sem teste; grava por ajuste só
                   tempo, memória, linhas, n_iter e como o otimizador parou (so_tempo/so_tempo_<alvo>.csv) e o resumo
                   da execução. Nenhuma métrica de candidato.

Código da configuração final completa (as escolhas entre as opções não são daqui). Sem as flags, as colunas,
o cache, as matrizes, os checkpoints e o resumo são os de antes; com qualquer uma, exige --saida e --modelos próprios:
  --variaveis-r2   o preparo grava no cache as variáveis novas da configuração final (`tcc.painel.ESQUEMA_R2` e `ESQUEMA_AVISOS_R2`) e as
                   do aviso que some, calculadas no painel inteiro antes do filtro (meta `variaveis_r2`; use
                   --cache próprio); na leitura, essas entram nas três técnicas, e o uso médio de vida passa
                   pela marca de km inválido e pela winsorização com percentis só da base (KM_INVALIDO_R2).
  --aviso-que-some {nenhum,variavel,recomeco}  as duas formas do aviso que some (`tcc.painel.sql_aviso_que_some`): "variavel"
                   soma `aviso_sumiu_ini` às três técnicas; "recomeco" troca as duas colunas da janela t−1, t−2,
                   item 5, por `tcc.painel.JANELA_RECOMECO`. Exige o cache de --variaveis-r2.
  --interacao-idade-km  interação só na logística (base da spline da idade × km padronizado; `Preparo`).
  --grade-boosting --grade-margem M [--grade-rodadas N]  6 configurações do XGBoost (`GRADE_XGBOOST`) no alvo
                   global, parada no balde 70, comparadas nos baldes 71–79 pela medida da validação interna (IC do Δskill por
                   bootstrap de veículos; `grade_boosting`); vale para todos os alvos e se grava em
                   grade_boosting/grade_boosting.json e no checkpoint (_grade/).

Sensibilidade à origem temporal, sem mudar o
padrão (sem a flag, ou com --origem principal, tudo é como na configuração base):
  --origem {principal,A,B}  os anos dos conjuntos (`tcc.validacao.ORIGENS`: A treina até 2017, recalibra em 2018–19 e
                   testa em 2020–22; B, até 2018, 2019–20 e 2021–23); os baldes e o resto da configuração não mudam.
                   Tudo o que sai do período acompanha a origem: o filtro "modelos novos só no teste" do preparo, o
                   vocabulário, os percentis do km, as contagens e as leituras, e os rankings, cujo padrão passa a ser
                   reports/qp1_origens/<origem>/ranking_modelos/ (`scripts/ranking_modelos.py --origem`; a origem gravada ao lado
                   do ranking tem de ser a pedida). Só na fase completa; exige --saida, --modelos e --cache próprios
                   (o painel continua o de 2006–2025, como na configuração base). A origem vai na meta do cache, na
                   configuração dos checkpoints e das decisões e no resumo (só quando não é a principal).
  --m-bonferroni N fixa o m de Bonferroni (padrão: o contado nesta execução). Na sensibilidade à origem, 92, o da configuração
                   base (o m não se recalcula), porque numa origem com treino até 2017 as unidades
                   que não cruzam 2018 ficam sem modelo e o m contado cairia; o contado vai junto (m_bonferroni_contado,
                   no resumo e em cada decisão). Exige --saida própria.

Fases:
  --fase ensaio    só anos até 2020 (nada de calibração nem de teste é lido) e só a validação interna; mede tempo e RAM
                   e extrapola. Nenhuma métrica aqui escolhe técnica.
  --fase completa  a execução do critério; padrão: todos os alvos (global e top-20 primeiro). Execuções por partes
                   acumulam: cada alvo grava os seus arquivos, e o resumo.json e o decisao.csv consolidam todos.
                   Pode ser interrompida a qualquer momento (abaixo).

Interromper e retomar (sem mudar nada do critério; contínua e interrompida + retomada dão as mesmas saídas):
  - Um grupo de alvos por vez (`--grupo-alvos`, padrão 10; 1 = um alvo por vez): ajustar cada alvo, e então uma
    passada de validação interna, de recalibração e de teste para o grupo, e a decisão de cada alvo. Cada saída se grava
    num temporário e se renomeia (atômica); decisao/decisao_<alvo>.json é a última e marca o alvo como pronto.
    O mesmo comando de novo pula o alvo cuja decisão é homogênea com a execução (`decisao_pronta`: código compatível e
    a mesma configuração de `configuracoes`); a decisão não homogênea vai para decisao/substituidas/ antes de o alvo
    se refazer; `--refazer-alvos` faz o mesmo com os alvos pedidos, mesmo homogêneos, e apaga os checkpoints deles.
  - Checkpoints em <cache>/modelos/painel_ate<ano>/<alvo>/ (ou `--modelos`): cada modelo treinado (XGBoost em .ubj; piso,
    nulo, logística e landmark com joblib), com meta JSON; o plano da variante, a validação interna e a recalibração; o
    preparo em _preparo/. Na retomada, carrega o que tem meta compatível e retreina o resto (`Checkpoints`).
  - Parada calma: criar o arquivo <saída>/PARAR (padrão reports/qp1_base/PARAR; no ensaio, .../ensaio/PARAR): termina o
    passo em andamento (o modelo, ou o balde lido), sai com código 3 e apaga o PARAR. Ctrl+C sai com 130 e SIGTERM com
    143; o que já está pronto continua válido. O preparo atende ao PARAR entre grupos de baldes e retoma do balde seguinte.
  - Progresso: impresso no começo e em <saída>/estado.json (alvos prontos / total, o que está rodando,
    `comando_de_retomada`). Se o commit ou o código não commitado muda no meio, a execução sai com código 4.
    Retomar = rodar o mesmo comando:
        uv run --extra boost python scripts/qp1_comparacao.py --fase completa

Uso:   uv run --extra boost python scripts/qp1_comparacao.py --fase ensaio --subcoortes 1 \
           --alvos global s20174 s20232 [--dados /caminho/data/interim/mot] [--cache /caminho/cache]
       uv run --extra boost python scripts/qp1_comparacao.py --fase completa [--alvos global top20] [--componentes recuo]
Saída: --saida (padrão reports/qp1_base/[ensaio/]): resumo.json, execucoes/resumo_<data>.json, contagens.csv, contagens/,
       validacao/, escolha_k/, estado.json; na completa também metricas/, calibracao/, ic/, decisao/ e decisao.csv
"""
from __future__ import annotations

import argparse
import csv
import gc
import hashlib
import io
import json
import os
import resource
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import numpy as np
import scipy.sparse as sp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from tcc import comparacao as cmp  # noqa: E402
from tcc import continuidade as ct  # noqa: E402
from tcc import crosswalk as cw  # noqa: E402
from tcc import grafias as gf  # noqa: E402
from tcc.balanceamento import FAIXA_RESTO, FAIXAS_DE_VOLUME, INICIO_POR_AMOSTRA, sql_inspecoes  # noqa: E402
from tcc.painel import (  # noqa: E402
    ESQUEMA_COMPONENTES, FORMAS_AVISO_QUE_SOME, cruzam_2018, preditores_a, sql_aviso_que_some, sql_avisos_r2,
    sql_componentes, sql_painel, unidades_componentes)
from tcc.candidatos import (  # noqa: E402
    COLUNAS_CACHE_R2, ESTADOS_PREDITORES, GRADE_XGBOOST, KM_INVALIDO, NUMERICAS, PADRAO_XGBOOST, PERCENTIS_KM, Landmark,
    Logistica, Lote, Nulo, Otimizador, Piso, Preparo, Variaveis, Vocab, XGBoost, alvo, componentes_esparsos,
    componentes_recuo, escolhe_da_grade, extra_float64_gib, matriz_xgb, nnz_fora_componentes_max, rotulo_grade, sql_km,
    sql_km_derivado)
from tcc.proveniencia import metadados  # noqa: E402
from tcc.validacao import (  # noqa: E402
    BALDES_AJUSTE, BALDES_CALIBRACAO, BALDES_TESTE, BALDES_VALIDACAO_INTERNA, ORIGENS, PRINCIPAL, SUBCOORTE_BASE,
    SUBCOORTES, TREINO_ATE, Origem, baldes_subcoorte, corrige_log_odds, peso_selecao, sql_balde, sql_conjunto,
    sql_existe_nas_duas_pontas)

DADOS = ROOT / "data" / "interim" / "mot"  # --dados
RESULTS = DADOS / "results"
ITEMS = DADOS / "items"
CONTINUIDADE = ROOT / "reports" / "continuidade_2018"
PROCESSED = ROOT / "data" / "processed" / "qp1_base"  # --cache
PROCESSED_PADRAO = PROCESSED  # o cache e os checkpoints da configuração base (protegidos quando --saida é outra pasta)
REPORTS = ROOT / "reports" / "qp1_base"  # a saída padrão (a da configuração base; --saida muda)
SUBSISTEMAS_RECORTE = ROOT / "reports" / "recorte_e_particoes" / "subsistemas.csv"
TOP = 500
FAIXA_MENOR = "101–500"  # a "faixa de menor volume" do critério

# colunas do painel guardadas no cache: chaves, as preditor_a de ESQUEMA, a era
# das pontas (existência da unidade), o alvo global e as marcas de km que tornam o km inválido (
# item 6; só entram para virar faltante). Nada de pos_evento nem flag_fim entra como variável.
COLUNAS_PAINEL = (["vehicle_id", "test_id_ini", "taxonomia_ini", "taxonomia_fim", "reprovou_fim",
                   "km_sentinela_candidata_ini", "mi_dia_anterior_valido"]
                  + [c for c in preditores_a() if c != "vehicle_id"])


def configura_caminhos(dados: Path, cache: Path):
    """--dados (raiz do MOT em Parquet, só leitura) e --cache (onde o painel por balde é gravado)."""
    global DADOS, RESULTS, ITEMS, PROCESSED
    DADOS, PROCESSED = Path(dados), Path(cache)
    RESULTS, ITEMS = DADOS / "results", DADOS / "items"


SAIDA_ORIGENS = ROOT / "reports" / "qp1_origens"  # <origem>/ranking_modelos/ (scripts/ranking_modelos.py --origem)
_ORIGEM: Origem = PRINCIPAL  # --origem: os anos dos conjuntos; a principal é a da configuração base


def configura_origem(o: Origem) -> None:
    global _ORIGEM
    _ORIGEM = o


def origem_meta() -> dict | None:
    """A origem como vai na meta do cache, na configuração e no resumo: nada na principal (tudo como antes)."""
    return None if _ORIGEM == PRINCIPAL else _ORIGEM.descreve()


def anos(par: tuple[int, int]) -> str:
    """'2021–22' para (2021, 2022): só para as mensagens de progresso."""
    return f"{par[0]}–{str(par[1])[2:]}"


def ranking_da_origem(o: Origem) -> tuple[Path, Path]:
    """Os dois rankings padrão de uma origem que não a principal (scripts/ranking_modelos.py --origem)."""
    pasta = SAIDA_ORIGENS / o.nome / "ranking_modelos"
    return pasta / f"top500_2006_{o.treino_ate}.csv", pasta / f"top500_2006_{o.teste[1]}.csv"


def confere_ranking_da_origem(ranking: Path, ranking_fim: Path, o: Origem) -> None:
    """Numa origem que não a principal, os dois rankings têm de ter saído de `scripts/ranking_modelos.py --origem` com esta
    origem (sobreposicao.json da mesma pasta, código commitado): um ranking de outro período vazaria o teste."""
    for arq in (ranking, ranking_fim):
        s = Path(arq).parent / "sobreposicao.json"
        if not s.exists():
            sys.exit(f"--origem {o.nome}: {arq} sem sobreposicao.json ao lado (rode scripts/ranking_modelos.py --origem)")
        r = json.loads(s.read_text())
        if r.get("origem") != o.descreve() or r.get("codigo_nao_commitado") is not False:
            sys.exit(f"--origem {o.nome}: {arq} não saiu de scripts/ranking_modelos.py --origem {o.nome} com código commitado")
    if Path(ranking).name != f"top500_2006_{o.treino_ate}.csv" or Path(ranking_fim).name != f"top500_2006_{o.teste[1]}.csv":
        sys.exit(f"--origem {o.nome}: rankings com os anos errados ({Path(ranking).name}, {Path(ranking_fim).name})")


@dataclass
class Insumos:
    """Os arquivos que definem a chave e o universo da QP1: top-500 de 2006–2020 e de 2006–2025, grafias
    (numa outra origem: top-500 dos anos de treino dela e até o fim do teste dela)."""
    ranking: Path
    ranking_2025: Path
    grafias: Path

    def arquivos(self) -> dict[str, Path]:
        tr, fim = _ORIGEM.treino_ate, _ORIGEM.teste[1]  # na principal: 2020 e 2025, as chaves de sempre
        return {f"ranking_2006_{tr}": self.ranking, f"ranking_2006_{fim}": self.ranking_2025,
                "grafias_make_model": self.grafias / "make_model.csv", "grafias_make": self.grafias / "make.csv"}

    def sha256(self) -> str:
        """Um sha dos quatro arquivos juntos: muda se qualquer um mudar (vai na meta de cada balde do cache)."""
        return hashlib.sha256(";".join(f"{k}:{sha256(p)}" for k, p in self.arquivos().items()).encode()).hexdigest()

    def descreve(self) -> dict:
        return {k: {"caminho": str(p), "sha256": sha256(p)} for k, p in self.arquivos().items()}


@dataclass
class Exclusao:
    """--excluir-modelos: pares make × model fora do universo da QP1 (configuração final; a lista vem da tabela fixa dados_curados/vans/excluir_modelos.csv).

    O filtro vale para o par onde ele aparecer: no top-500 de 2006–2020 (treino, validação interna, calibração e teste)
    e no estrato "modelos novos" do teste. Escolha própria, a mais conservadora: um par da lista nunca entra em conta
    nenhuma. Sem lista, `e()` devolve texto vazio e toda consulta fica igual à de antes."""
    caminho: Path | None = None
    sha256: str | None = None
    pares: tuple[tuple[str, str], ...] = ()
    no_top500: tuple[tuple[str, str], ...] = ()
    em_modelos_novos: tuple[tuple[str, str], ...] = ()
    marcas_fora_do_vocabulario: tuple[str, ...] = ()  # todos os pares delas no top-500 estão na lista

    def ativa(self) -> bool:
        return bool(self.pares)

    def chaves(self) -> set[str]:
        return {f"{m}|{o}" for m, o in self.pares}

    def cond(self, make: str = "make", model: str = "model") -> str:
        """Condição SQL de "o par fica" (fora da lista)."""
        lit = ", ".join("'" + k.replace("'", "''") + "'" for k in sorted(self.chaves()))
        return f"coalesce({make} || '|' || {model}, '') NOT IN ({lit})"

    def e(self, make: str = "make", model: str = "model") -> str:
        """' AND <o par fica>' para somar a um WHERE; vazio sem lista."""
        return f" AND {self.cond(make, model)}" if self.ativa() else ""

    def descreve(self) -> dict | None:
        if not self.ativa():
            return None
        return {"caminho": str(self.caminho), "sha256": self.sha256, "pares": len(self.pares),
                "pares_no_top500_2006_2020": len(self.no_top500), "pares_em_modelos_novos": len(self.em_modelos_novos),
                "lista": [f"{m}|{o}" for m, o in self.pares],
                "marcas_fora_do_vocabulario": list(self.marcas_fora_do_vocabulario),
                "nota_marcas": "modelo novo que fica e é de uma dessas marcas passa a contar como marca nova no estrato",
                "regra": "o par sai onde aparecer: top-500 de 2006–2020 (todo conjunto) e estrato \"modelos novos\"; "
                         "sai também do vocabulário; faixas de volume como no ranking (posições não se refazem)"}


_EXCLUSAO = Exclusao()  # sem --excluir-modelos: nada sai


def configura_exclusao(e: Exclusao) -> None:
    global _EXCLUSAO
    _EXCLUSAO = e


def ler_exclusao(caminho: Path, ranking: Path, ranking_2025: Path) -> Exclusao:
    """Lê a lista (colunas make e model; as outras se ignoram) e confere cada par contra os dois rankings: par que não
    está no top-500 de 2006–2020 nem no de 2006–2025 para a execução (a chave tem de ser a grafia unificada)."""
    linhas = ler_csv(caminho)
    if not linhas or not {"make", "model"} <= set(linhas[0]):
        sys.exit(f"--excluir-modelos {caminho}: precisa das colunas make e model")
    pares = sorted({(r["make"], r["model"]) for r in linhas})
    if any(not m or not o for m, o in pares):
        sys.exit(f"--excluir-modelos {caminho}: make ou model vazio")

    def top(arq: Path) -> set[tuple[str, str]]:
        return {(r["make"], r["model"]) for r in ler_csv(arq) if int(r["posicao"]) <= TOP}
    t20, t25 = top(ranking), top(ranking_2025)
    fora = [f"{m}|{o}" for m, o in pares if (m, o) not in t20 and (m, o) not in t25]
    if fora:
        sys.exit(f"--excluir-modelos {caminho}: {len(fora)} par(es) fora dos dois rankings (grafia não unificada?): "
                 f"{fora[:10]}")
    fora_vocab = sorted({m for m, _ in t20} - {m for m, o in t20 if (m, o) not in set(pares)})
    return Exclusao(Path(caminho), sha256(caminho), tuple(pares), tuple(p for p in pares if p in t20),
                    tuple(p for p in pares if p not in t20), tuple(fora_vocab))


COLUNAS_LONGO = ["test_id_ini", "unidade"] + [c for c, (p, _) in ESQUEMA_COMPONENTES.items() if p == "preditor_a"] + [
    "falhou_fim"]

_VARIAVEIS = Variaveis()  # sem --variaveis-r2, --aviso-que-some e --interacao-idade-km: a lista da configuração base


def configura_variaveis(v: Variaveis) -> None:
    global _VARIAVEIS
    _VARIAVEIS = v


def pico_rss_gib() -> float:
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20, 2)


def particoes(raiz: Path, anos) -> list[str]:
    return [str(p) for a in anos for p in sorted((raiz / f"year={a}").glob("month=*/*.parquet"))]


def lista(parts: list[str]) -> str:
    return "[" + ", ".join(repr(p) for p in parts) + "]"


def ler_csv(p: Path) -> list[dict]:
    with open(p, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def sha256(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


# ----------------------------------------------------------------------------------------------------------------------
# interromper e retomar: escrita atômica, parada calma, estado legível, código compatível
# ----------------------------------------------------------------------------------------------------------------------
SAIDA_PARADA = 3  # código de saída da parada calma (arquivo PARAR); Ctrl+C sai com 130 e SIGTERM com 143


def _tmp(p: Path, sufixo: str = "") -> Path:
    """Temporário ao lado do destino: começa com "." e leva ".tmp-<pid>", então nenhum glob de saída o pega."""
    return p.with_name(f".{p.name}.tmp-{os.getpid()}{sufixo}")


def _fsync(p: Path) -> None:
    with open(p, "rb+") as fh:
        os.fsync(fh.fileno())


def grava_atomico(p: Path, dados: str | bytes) -> None:
    """Grava num temporário e renomeia (`os.replace`): quem lê vê o arquivo antigo ou o novo inteiro, nunca um pedaço."""
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp(p)
    try:
        with open(tmp, "wb") as fh:
            fh.write(dados.encode("utf-8") if isinstance(dados, str) else dados)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, p)
    finally:
        tmp.unlink(missing_ok=True)


def grava_json(p: Path, obj, indent: int = 1) -> None:
    grava_atomico(p, json.dumps(obj, indent=indent, ensure_ascii=False, default=str))


def grava_csv(p: Path, campos: list[str], linhas) -> None:
    buf = io.StringIO()
    w = csv.DictWriter(buf, campos)
    w.writeheader()
    w.writerows(linhas)
    grava_atomico(p, buf.getvalue())


def _vivo(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def limpa_temporarios(raiz: Path, excluir=()) -> int:
    """Apaga os temporários de escrita que um processo morto (kill -9, falta de luz) deixou em `raiz`, fora das
    subpastas `excluir`. Só os de processo que não existe mais (o pid está no nome): uma execução não apaga o
    temporário de outra que ainda está gravando."""
    n = 0
    raiz = Path(raiz)
    fora = [raiz / e for e in excluir]
    if raiz.exists():
        for f in raiz.rglob(".*.tmp-*"):
            pid = f.name.split(".tmp-")[-1].split(".")[0]
            if (not f.is_file() or any(d in f.parents for d in fora) or not pid.isdigit() or int(pid) == os.getpid()
                    or _vivo(int(pid))):
                continue
            f.unlink(missing_ok=True)
            n += 1
    return n


def normaliza(obj):
    """A forma JSON de uma configuração (tupla vira lista etc.), para comparar com a gravada."""
    return json.loads(json.dumps(obj, default=str))


class Parada(Exception):
    """Parada calma pedida pelo arquivo PARAR: sai entre dois passos, com tudo o que já ficou pronto salvo."""


class Interrompido(KeyboardInterrupt):
    """SIGTERM tratado como Ctrl+C (sai já; a escrita atômica garante que nada fica pela metade)."""

    def __init__(self, signum: int):
        super().__init__(signum)
        self.signum = signum


def _sinal(signum, _frame):
    raise Interrompido(signum)


_PARAR: Path | None = None  # arquivo da parada calma: <saída>/PARAR (reports/qp1_base/PARAR na fase completa)


def configura_parada(p: Path | None) -> None:
    global _PARAR
    _PARAR = None if p is None else Path(p)


def checa_parada(onde: str) -> None:
    """Chamada entre dois passos (antes de cada modelo, de cada balde lido, de cada alvo)."""
    if _PARAR is not None and _PARAR.exists():
        raise Parada(onde)


def agora() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


class Estado:
    """estado.json na pasta de saída: alvos prontos / total, o que está rodando e o comando de retomada."""

    def __init__(self, arquivo: Path | None = None, comando: str = ""):
        self.arquivo = arquivo
        self.d = {"situacao": "rodando", "pid": os.getpid(), "inicio": agora(), "comando_de_retomada": comando,
                  "parada_calma": f"crie o arquivo {_PARAR}" if _PARAR else None, "rodando": None}

    def grava(self, **kw) -> None:
        self.d.update(kw)
        self.d["atualizado_em"] = agora()
        if self.arquivo is not None:
            grava_json(self.arquivo, self.d)


_ESTADO = Estado()


def passo(alvo, etapa: str) -> None:
    """Registra no estado.json o passo que começa agora."""
    _ESTADO.grava(rodando={"alvo": alvo, "etapa": etapa, "desde": agora()})


SAIDA_CODIGO_MUDOU = 4  # o commit ou o código não commitado mudou durante a execução
_PROV: dict = {}  # proveniência do processo, capturada uma vez (`prov_inicial`)


class CodigoMudou(Exception):
    """O HEAD ou o estado não commitado de src/ e scripts/ mudou desde o início da execução."""


def assinatura_codigo() -> str:
    """HEAD + o que não está commitado em src/ e scripts/ (lista e conteúdo do diff): muda se o código que vale mudar."""
    from tcc.proveniencia import _git
    partes = [_git(ROOT, "rev-parse", "HEAD"), _git(ROOT, "status", "--porcelain", "--", "src", "scripts"),
              _git(ROOT, "diff", "HEAD", "--", "src", "scripts")]
    return hashlib.sha256(json.dumps(partes).encode()).hexdigest()


def prov_inicial() -> dict:
    """`metadados` do script no início do processo (commit, código não commitado, branch); o que o processo grava leva
    esta proveniência, e não a do momento da gravação, porque o código que roda é o que foi carregado no início."""
    if not _PROV:
        _PROV.update(metadados(__file__))
        _PROV["_assinatura"] = assinatura_codigo()
    return {k: v for k, v in _PROV.items() if not k.startswith("_")}


def prov_agora() -> dict:
    """A proveniência do início, com a hora desta gravação; antes, confere que o código não mudou (`confere_codigo`)."""
    from datetime import datetime, timezone
    confere_codigo()
    return {**prov_inicial(), "gerado_em": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def confere_codigo() -> None:
    """Recusa continuar (CodigoMudou) se o HEAD ou o estado não commitado mudou desde o início: o que se gravasse ou se
    reaproveitasse daqui em diante levaria uma proveniência falsa."""
    prov_inicial()
    if assinatura_codigo() != _PROV["_assinatura"]:
        raise CodigoMudou(f"o commit ou o código não commitado de src/ ou scripts/ mudou desde o início da execução "
                          f"(commit do início: {str(_PROV.get('commit'))[:7]})")


_CODIGO: dict = {}  # memória do processo: o código do início está commitado? e o diff de cada commit até o HEAD do início


def codigo_compativel(meta: dict) -> tuple[bool, str]:
    """Um checkpoint ou uma decisão só se reaproveita se foi gravado sem código não commitado, no commit atual ou num
    commit do qual `src/` e `scripts/` não mudaram (a regra do cache, `cache_valido`), e se o código que roda agora
    também está commitado (senão não há como saber se mudou). Antes, confere que o código não mudou no meio."""
    from tcc.proveniencia import _git
    confere_codigo()
    if "atual" not in _CODIGO:
        _CODIGO["atual"] = prov_inicial()["codigo_nao_commitado"]
        _CODIGO["head"] = prov_inicial()["commit"]
        _CODIGO["diff"] = {}
    if _CODIGO["atual"] is not False:
        return False, "código atual não commitado"
    if meta.get("codigo_nao_commitado") is not False:
        return False, "gravado com código não commitado"
    c = meta.get("commit")
    if c != _CODIGO["head"]:
        if c not in _CODIGO["diff"]:
            mudou = _git(ROOT, "diff", "--name-only", f"{c}", "HEAD", "--", "src", "scripts")
            _CODIGO["diff"][c] = mudou == ""
        if not _CODIGO["diff"][c]:
            return False, f"código mudou desde {str(c)[:7]}"
    return True, "ok"


# ----------------------------------------------------------------------------------------------------------------------
# 1 · preparar: painel e estado por unidade, por balde
# ----------------------------------------------------------------------------------------------------------------------
def mapa_unidades(con) -> tuple[list[tuple[int, str]], dict[str, bool]]:
    """Pares rfr → unidade e unidade → cruza 2018, como no restante do pipeline."""
    import crosswalk_2018
    from crosswalk_2018 import lookups
    # a árvore de defeitos (data/raw/mot, só leitura) ao lado de --dados (data/interim/mot)
    crosswalk_2018.RAW = DADOS.parents[1] / "raw" / "mot"
    sha = hashlib.sha256(cw.CURADO.read_bytes()).hexdigest()
    if sha != ct.FROZEN_SHA256:
        sys.exit(f"tabela curada não é a congelada: {sha} != {ct.FROZEN_SHA256}")
    tree, det = lookups(con)
    sub, classe, grupos = ct.mapeamento_congelado(tree, det, cw.load_rules())
    sozinhos, grupos_que_cruzam = cruzam_2018(ler_csv(CONTINUIDADE / "continuidade_por_subsistema.csv"),
                                              ler_csv(CONTINUIDADE / "grupos_fundidos.csv"), grupos)
    return unidades_componentes(sub, classe, grupos, sozinhos, grupos_que_cruzam)


def dir_cache(ate: int) -> Path:
    return PROCESSED / f"painel_ate{ate}"


def cache_valido(raiz: Path, b: int, insumos_sha: str, exige_r2: bool = False, exato: bool = False) -> tuple[bool, str]:
    """Um balde do cache só se reaproveita se foi gerado sem código não commitado, com os mesmos insumos, e no commit atual
    ou num commit do qual `src/` e `scripts/` não mudaram (diff vazio entre os dois).

    configuração final: `exige_r2` recusa o balde sem as colunas de COLUNAS_CACHE_R2 (meta `variaveis_r2`); `exato` (o preparo)
    recusa também o balde com elas quando não se pedem, para um cache não misturar baldes das duas formas."""
    from tcc.proveniencia import _git
    f = raiz / "meta" / f"balde={b}.json"
    if not f.exists():
        return False, "sem meta"
    m = json.loads(f.read_text())
    if m.get("codigo_nao_commitado") is not False:
        return False, "gerado com código não commitado"
    if m.get("insumos_sha256") != insumos_sha:
        return False, "insumos diferentes"
    if m.get("origem") != origem_meta():  # na principal, a meta não tem origem (como antes)
        return False, "outra origem temporal"
    tem_r2 = m.get("variaveis_r2") is True
    if exige_r2 and not tem_r2:
        return False, "sem as colunas da configuração final (prepare com --variaveis-r2)"
    if exato and tem_r2 != exige_r2:
        return False, "com as colunas da configuração final, que este preparo não pede"
    head = _git(ROOT, "rev-parse", "HEAD")
    if m.get("commit") != head:
        mudou = _git(ROOT, "diff", "--name-only", f"{m.get('commit')}", "HEAD", "--", "src", "scripts")
        if mudou is None or mudou != "":
            return False, f"código mudou desde {str(m.get('commit'))[:7]}"
    return True, "ok"


def conferir_cache(raiz: Path, insumos_sha: str, exige_r2: bool = False) -> dict:
    """`cache_valido` em TODOS os baldes presentes no cache, em qualquer combinação de etapas; para no primeiro inválido."""
    presentes = sorted(int(d.name.split("=")[1]) for d in (raiz / "painel").glob("balde=*"))
    invalidos = {b: m for b in presentes for ok, m in [cache_valido(raiz, b, insumos_sha, exige_r2)] if not ok}
    if invalidos:
        sys.exit(f"cache inválido: {invalidos} (balde \"sem meta\" = preparo interrompido: rode a etapa preparar, que o "
                 "refaz sozinho; proveniência diferente: preparar com --refazer-cache)")
    commits = sorted({json.loads((raiz / "meta" / f"balde={b}.json").read_text())["commit"] for b in presentes})
    return {"baldes_no_cache": len(presentes), "commits_dos_baldes": commits, "insumos_sha256": insumos_sha}


def baldes_incompletos(raiz: Path, baldes) -> list[int]:
    """Apaga e devolve os baldes que um preparo interrompido deixou pela metade.

    Um balde está pronto quando painel/balde=N existe e meta/balde=N.json também: o meta se grava por último (atômico),
    depois das duas cópias (painel e longo). Dado sem meta, ou meta sem painel, é balde incompleto: sai do cache, e o
    preparo retoma do primeiro balde que falta (o grupo em andamento na interrupção se refaz inteiro).
    """
    out = []
    for b in baldes:
        tem_meta = (raiz / "meta" / f"balde={b}.json").exists()
        tem_dados = any((raiz / d / f"balde={b}").exists() for d in ("painel", "longo"))
        if (tem_dados and not tem_meta) or (tem_meta and not (raiz / "painel" / f"balde={b}").exists()):
            for d in ("painel", "longo"):  # só o cache deste script, dentro de data/processed/qp1_base
                shutil.rmtree(raiz / d / f"balde={b}", ignore_errors=True)
            (raiz / "meta" / f"balde={b}.json").unlink(missing_ok=True)
            out.append(b)
    return out


def preparar(baldes: list[int], ate: int, insumos: Insumos, grupo: int, threads: int, memoria: str, registro: dict,
             refazer: bool = False, r2: bool = False):
    """Grava painel/balde=N e longo/balde=N (e meta/balde=N.json) para os baldes que não estão no cache válido.

    Recusa rodar com código não commitado (a proveniência do cache ficaria falsa). Balde em cache inválido: com
    `refazer`, é apagado e refeito; sem, o script para e lista os baldes. Balde incompleto (preparo interrompido) é
    apagado e refeito sem pedir nada (`baldes_incompletos`). Entre dois grupos, atende à parada calma (PARAR).

    `r2` (configuração final, --variaveis-r2 ou --aviso-que-some): o painel sai com `sql_painel(..., r2=True)` e o cache guarda
    também COLUNAS_CACHE_R2: as variáveis novas (`sql_avisos_r2`) e as do aviso que some (`sql_aviso_que_some`), todas
    calculadas no painel inteiro do balde, ANTES do filtro de top-500 e de idade; o meta leva `variaveis_r2`. Sem
    `r2`, as colunas e o meta são os de antes.
    """
    raiz = dir_cache(ate)
    prov = prov_inicial()
    if prov["codigo_nao_commitado"] is not False:
        sys.exit("preparar: há código não commitado em src/ ou scripts/; commite antes de gerar o cache")
    rsha = insumos.sha256()
    for d in ("painel", "longo", "meta"):
        (raiz / d).mkdir(parents=True, exist_ok=True)
    incompletos = baldes_incompletos(raiz, baldes)
    if incompletos:
        print(f"preparar: {len(incompletos)} balde(s) incompleto(s) de um preparo interrompido, refeitos: {incompletos}",
              flush=True)
    registro["cache_incompleto_refeito"] = incompletos
    invalidos = {}
    for b in baldes:
        if (raiz / "painel" / f"balde={b}").exists():
            ok, motivo = cache_valido(raiz, b, rsha, exige_r2=r2, exato=True)
            if not ok:
                invalidos[b] = motivo
    if invalidos and not refazer:
        sys.exit(f"preparar: baldes em cache inválido (use --refazer-cache): {invalidos}")
    for b in invalidos:  # só o cache deste script, dentro de data/processed/qp1_base
        for d in ("painel", "longo"):
            shutil.rmtree(raiz / d / f"balde={b}", ignore_errors=True)
        (raiz / "meta" / f"balde={b}.json").unlink(missing_ok=True)
    registro["cache_refeito"] = invalidos
    falta = [b for b in baldes if not (raiz / "meta" / f"balde={b}.json").exists()]
    print(f"preparar: {len(baldes) - len(falta)}/{len(baldes)} baldes prontos no cache; faltam {len(falta)}", flush=True)
    con = duckdb.connect()
    con.execute(f"SET threads={threads}; SET memory_limit='{memoria}'; SET preserve_insertion_order=false; "
                f"SET temp_directory='{PROCESSED / 'duckdb_tmp'}';")
    pares, unidades = mapa_unidades(con)
    grava_json(raiz / "unidades.json", unidades)
    con.execute("CREATE TABLE rfr_unidade (rfr_id BIGINT, unidade VARCHAR)")
    con.executemany("INSERT INTO rfr_unidade VALUES (?, ?)", pares)
    con.execute("CREATE TABLE unidades (unidade VARCHAR, cruza_2018 BOOLEAN)")
    con.executemany("INSERT INTO unidades VALUES (?, ?)", list(unidades.items()))
    faixa_sql = " ".join(f"WHEN posicao <= {lim} THEN '{nome}'" for lim, nome in FAIXAS_DE_VOLUME)
    # o top-500 de 2006–2020 (scripts/ranking_modelos.py) é o universo e dá as faixas; o de 2006–2025 só
    # define os "modelos novos", guardados só no conjunto de teste (estrato descritivo)
    for tab, arq in (("ranking", insumos.ranking), ("ranking_2025", insumos.ranking_2025)):
        con.execute(f"""CREATE TABLE {tab} AS
            SELECT make, model, posicao, CASE {faixa_sql} ELSE '{FAIXA_RESTO}' END AS faixa
            FROM read_csv('{arq}', types={{'make': 'VARCHAR', 'model': 'VARCHAR'}}) WHERE posicao <= {TOP}""")
        if con.sql(f"SELECT count(*) FROM {tab}").fetchone()[0] != TOP:
            sys.exit(f"{arq}: sem 500 linhas")
    # tabelas fechadas de grafia (scripts/tabela_de_grafias.py)
    con.execute(f"CREATE TABLE g_mm AS SELECT * FROM read_csv('{insumos.grafias / 'make_model.csv'}', all_varchar=true)")
    con.execute(f"CREATE TABLE g_mk AS SELECT * FROM read_csv('{insumos.grafias / 'make.csv'}', all_varchar=true)")
    anos = list(range(2006, ate + 1))
    res, its = lista(particoes(RESULTS, anos)), lista(particoes(ITEMS, anos))
    cols = ", ".join(f"p.{c}" for c in COLUNAS_PAINEL)
    if r2:  # as variáveis novas que saem do próprio painel e as que saem dos itens (avisos e sumiço), da tabela `x`
        do_painel = [c for c in COLUNAS_CACHE_R2 if c in ("reprovou_anterior", "anos_desde_inspecao_anterior",
                                                         "mi_por_ano_de_vida")]
        cols += ", " + ", ".join(f"p.{c}" if c in do_painel else f"x.{c}" for c in COLUNAS_CACHE_R2)
    for i in range(0, len(falta), grupo):
        g = falta[i:i + grupo]
        checa_parada(f"preparar, antes dos baldes {g}")
        passo(None, f"preparar baldes {g} ({i}/{len(falta)} feitos nesta execução)")
        t0 = time.time()
        fonte = (f"(SELECT * FROM read_parquet({res}, hive_partitioning=true) "
                 f"WHERE {sql_balde('vehicle_id')} IN ({', '.join(map(str, g))}))")
        con.execute(f"CREATE OR REPLACE TABLE insp AS {sql_inspecoes(fonte, INICIO_POR_AMOSTRA['completo'], primeiro_uso='momento')}")
        # atributos do momento; grafia unificada pela tabela fixa
        con.execute(f"CREATE OR REPLACE TABLE painel0 AS {sql_painel('insp', atributos='momento', r2=r2)}")
        con.execute("DROP TABLE insp")
        con.execute(f"CREATE OR REPLACE TABLE painel AS {gf.sql_aplica('painel0', 'g_mm', 'g_mk')}")
        con.execute("DROP TABLE painel0")
        # os NT que abrem os episódios t−1 e t−2 de um intervalo são test_id_ini de outras linhas do painel inteiro:
        # as pontas abaixo já os contêm (as colunas da configuração final não pedem itens a mais)
        con.execute(f"""CREATE OR REPLACE TABLE itens AS
            WITH pontas AS (SELECT test_id_ini AS test_id FROM painel UNION SELECT test_id_fim FROM painel
                            UNION SELECT test_id_ultimo_reteste FROM painel WHERE test_id_ultimo_reteste IS NOT NULL)
            SELECT test_id, rfr_id, rfr_type_code FROM read_parquet({its}) SEMI JOIN pontas USING (test_id)""")
        junta_r2 = ""
        if r2:  # variáveis novas e aviso que some, no painel inteiro (antes do filtro abaixo)
            con.execute(f"""CREATE OR REPLACE TABLE x_r2 AS
                SELECT a.test_id_ini, a.houve_aviso_ini, a.houve_aviso_anterior, s.aviso_sumiu_ini,
                       s.aviso_sumiu_anterior
                FROM ({sql_avisos_r2('painel', 'itens')}) a
                JOIN ({sql_aviso_que_some('painel', 'itens', 'rfr_unidade')}) s USING (test_id_ini)""")
            junta_r2 = " LEFT JOIN x_r2 x USING (test_id_ini)"
        # só o top-500 de 2006–2020, mais os "modelos novos" só no teste: intervalo sem idade
        # não entra
        con.execute(f"""CREATE OR REPLACE TABLE p2 AS
            SELECT * FROM (
                SELECT {cols}, r.faixa, r.posicao IS NULL AS novo, {sql_balde('p.vehicle_id')}::INT AS balde,
                       year(p.test_date_fim)::INT AS ano_fim
                FROM painel p LEFT JOIN ranking r USING (make, model) LEFT JOIN ranking_2025 n USING (make, model)
                     {junta_r2}
                WHERE (r.posicao IS NOT NULL OR n.posicao IS NOT NULL)
                  AND p.idade_ini IS NOT NULL AND p.reprovou_fim IS NOT NULL)
            WHERE NOT novo OR {sql_conjunto('balde', 'ano_fim', _ORIGEM)} = 'teste'""")
        if r2:
            con.execute("DROP TABLE x_r2")
        con.execute(f"CREATE OR REPLACE TABLE longo AS {sql_componentes('painel', 'itens', 'rfr_unidade', 'unidades')}")
        con.execute(f"COPY (SELECT * FROM p2) TO '{raiz / 'painel'}' "
                    "(FORMAT parquet, COMPRESSION zstd, PARTITION_BY (balde), OVERWRITE_OR_IGNORE)")
        lc = ", ".join(f"l.{c}" for c in COLUNAS_LONGO)
        con.execute(f"COPY (SELECT {lc}, p2.balde FROM longo l JOIN p2 USING (test_id_ini)) TO '{raiz / 'longo'}' "
                    "(FORMAT parquet, COMPRESSION zstd, PARTITION_BY (balde), OVERWRITE_OR_IGNORE)")
        n = con.sql("SELECT count(*) FROM p2").fetchone()[0]
        for t in ("painel", "p2", "itens", "longo"):
            con.execute(f"DROP TABLE {t}")
        r = {"baldes": g, "intervalos": n, "segundos": round(time.time() - t0, 1), "pico_rss_gib": pico_rss_gib(),
             "threads": threads, "memoria": memoria, "commit": prov["commit"]}
        for b in g:  # o meta é o último: marca o balde como pronto (atômico)
            grava_json(raiz / "meta" / f"balde={b}.json",
                       {"balde": b, "ate": ate, "insumos": insumos.descreve(), "insumos_sha256": rsha, "top": TOP,
                        **({"variaveis_r2": True, "colunas_r2": list(COLUNAS_CACHE_R2)} if r2 else {}),
                        **({"origem": origem_meta()} if origem_meta() else {}), **prov_agora()})
        registro.setdefault("preparar", []).append(r)
        with open(raiz / "preparar_log.jsonl", "a") as fh:
            fh.write(json.dumps(r) + "\n")
        print(f"preparar {g}: {n} intervalos, {time.time() - t0:.0f} s", flush=True)
    con.close()
    return unidades


# ----------------------------------------------------------------------------------------------------------------------
# leitura do cache em lotes
# ----------------------------------------------------------------------------------------------------------------------
def rss_gib() -> float:
    """Memória residente agora (não o pico), de /proc/self/status."""
    with open("/proc/self/status") as fh:
        for linha in fh:
            if linha.startswith("VmRSS:"):
                return round(int(linha.split()[1]) / 2**20, 2)
    return float("nan")


class AmostraGPU:
    """Pico de memória da GPU (nvidia-smi a cada 0,5 s)"""

    def __init__(self):
        self.base_mib = self._ler()
        self.pico_mib, self._parar = self.base_mib, threading.Event()
        self._t = threading.Thread(target=self._rodar, daemon=True)

    @staticmethod
    def _ler() -> int:
        try:
            r = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, timeout=5)
            return int(r.stdout.split()[0])
        except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
            return 0

    def _rodar(self):
        while not self._parar.is_set():
            self.pico_mib = max(self.pico_mib, self._ler())
            self._parar.wait(0.5)

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *_):
        self._parar.set()
        self._t.join()


class AmostraRSS(AmostraGPU):
    """Pico da memória residente do processo durante um trecho (o ru_maxrss só dá o pico acumulado)."""

    @staticmethod
    def _ler() -> int:
        return int(rss_gib() * 1024)


def arquivos(raiz: Path, tipo: str, baldes) -> list[str]:
    return [str(f) for b in baldes for f in sorted((raiz / tipo / f"balde={b}").glob("*.parquet"))]


def vocab_de(raiz: Path, ranking: Path, unidades: dict[str, bool], con) -> Vocab:
    """Vocabulário fixo, só do treino: make × model e make dos 500 do top-500 de 2006–2020,
    combustíveis (do momento) das linhas do conjunto de treino do cache (baldes 0–69, anos até 2020), resultados P/F/PRS."""
    top = con.sql(f"SELECT make, model FROM read_csv('{ranking}', types={{'make': 'VARCHAR', 'model': 'VARCHAR'}}) "
                  f"WHERE posicao <= {TOP}{_EXCLUSAO.e()} ORDER BY posicao").fetchall()
    combust = [r[0] for r in con.sql(
        f"SELECT DISTINCT fuel_type FROM read_parquet({lista(arquivos(raiz, 'painel', BALDES_AJUSTE))}, "
        f"hive_partitioning=true) WHERE fuel_type IS NOT NULL AND NOT novo "
        f"AND {sql_conjunto('balde', 'ano_fim', _ORIGEM)} = 'treino'{_EXCLUSAO.e()} ORDER BY 1").fetchall()]
    cats = {"make_model": [f"{m}|{o}" for m, o in top], "make": sorted({m for m, _ in top}), "fuel_type": combust,
            "test_result_ini": ["P", "F", "PRS"]}
    return Vocab(cats, sorted(unidades), dict(unidades))


def percentis_km(raiz: Path, threads: int, memoria: str, variaveis: Variaveis | None = None) -> dict:
    """p1 e p99 de cada variável de km, depois de o inválido virar faltante, fixados uma vez nas linhas
    da base - baldes 0–9 (a subcoorte de 10, `SUBCOORTE_BASE`), conjunto de treino, sem os positivos da variante (que
    vêm de fora da subcoorte). `quantile_cont` (interpolação linear), ignorando o faltante. Com `--variaveis-r2`, as
    variáveis são as de KM_INVALIDO | KM_INVALIDO_R2 (o uso médio de vida), na mesma base."""
    v = variaveis or _VARIAVEIS
    km_inv = v.km_invalido
    pf = arquivos(raiz, "painel", baldes_subcoorte(SUBCOORTE_BASE))
    if not pf:
        raise RuntimeError("percentis do km: sem os baldes 0–9 no cache")
    if v.precisa_cache_r2:
        sem = [b for b in baldes_subcoorte(SUBCOORTE_BASE) if (raiz / "meta" / f"balde={b}.json").exists()
               and json.loads((raiz / "meta" / f"balde={b}.json").read_text()).get("variaveis_r2") is not True]
        if sem:
            raise RuntimeError(f"percentis do km: baldes {sem} sem as colunas da configuração final (prepare com --variaveis-r2)")
    con = duckdb.connect()
    con.execute(f"SET threads={threads}; SET memory_limit='{memoria}';")
    q = ", ".join(f"quantile_cont({sql_km_derivado(c)}, {list(PERCENTIS_KM)}) AS {c}, "
                  f"count({sql_km_derivado(c)}) AS n_{c}, count(*) FILTER ({km_inv[c]}) AS inv_{c}"
                  for c in km_inv)
    r = con.sql(f"""SELECT count(*) AS linhas, {q} FROM read_parquet({lista(pf)}, hive_partitioning=true)
                    WHERE {sql_conjunto('balde', 'ano_fim', _ORIGEM)} = 'treino' AND NOT novo{_EXCLUSAO.e()}""").fetchone()
    con.close()
    nomes = ["linhas"] + [x for c in km_inv for x in (c, f"n_{c}", f"inv_{c}")]
    d = dict(zip(nomes, r))
    out = {"percentis": list(PERCENTIS_KM), "baldes": [0, SUBCOORTE_BASE - 1], "conjunto": "treino",
           "linhas_da_base": int(d["linhas"]), "limites": {}, "validos_na_base": {}, "invalidos_na_base": {}}
    for c in km_inv:
        lo, hi = d[c] or (None, None)
        if lo is None or not np.isfinite(lo) or not np.isfinite(hi):
            raise RuntimeError(f"percentis do km: {c} sem valor válido na base")
        out["limites"][c] = [float(lo), float(hi)]
        out["validos_na_base"][c] = int(d[f"n_{c}"])
        out["invalidos_na_base"][c] = int(d[f"inv_{c}"])
    return out


class Leitor:
    """Lê do cache os intervalos de alguns baldes e conjuntos e monta um `Lote` (categorias e unidades já em código)."""

    def __init__(self, raiz: Path, vocab: Vocab, threads: int, memoria: str, insumos_sha: str, km: dict | None = None,
                 variaveis: Variaveis | None = None):
        """`km` = saída de `percentis_km` (os limites da winsorização); sem ela, calcula-os agora, da base do cache.
        `variaveis` (padrão: as da linha de comando, `_VARIAVEIS`) dá as colunas de `Lote.num` e como cada uma entra."""
        self.raiz, self.vocab, self.insumos_sha = raiz, vocab, insumos_sha
        self.variaveis = variaveis or _VARIAVEIS
        self.km = km if km is not None else percentis_km(raiz, threads, memoria, self.variaveis)
        faltam = set(self.variaveis.km_invalido) - set(self.km["limites"])
        if faltam:
            raise RuntimeError(f"percentis do km sem {sorted(faltam)}: calcule-os com as mesmas variáveis do leitor")
        self.commits: dict[int, str] = {}  # balde → commit do cache, dos baldes já conferidos e usados
        self.con = duckdb.connect()
        self.con.execute(f"SET threads={threads}; SET memory_limit='{memoria}'; SET preserve_insertion_order=false; "
                         f"SET temp_directory='{PROCESSED / 'duckdb_tmp'}';")
        for nome, valores in vocab.categorias.items():
            self.con.execute(f"CREATE TABLE v_{nome} (valor VARCHAR, codigo INTEGER)")
            self.con.executemany(f"INSERT INTO v_{nome} VALUES (?, ?)", [(v, i) for i, v in enumerate(valores)])
        self.con.execute("CREATE TABLE v_unidade (unidade VARCHAR, ui INTEGER, cruza BOOLEAN)")
        self.con.executemany("INSERT INTO v_unidade VALUES (?, ?, ?)",
                             [(u, i, vocab.cruza[u]) for i, u in enumerate(vocab.unidades)])
        self.segundos, self.linhas = 0.0, 0

    def proveniencia(self) -> dict:
        """Commits dos baldes do cache usados até aqui e o sha dos insumos (vai para o resumo e para cada decisão)."""
        return {"cache_commits": sorted(set(self.commits.values())), "cache_baldes_usados": len(self.commits),
                "insumos_sha256": self.insumos_sha}

    def carregar(self, baldes, conjuntos, so_positivos_de: str | None = None, novos: bool = False) -> Lote | None:
        """Intervalos dos `baldes` nos `conjuntos`; com `so_positivos_de`, só os positivos dessa unidade que existem nas
        duas pontas (os que a variante soma à subcoorte). `novos`: inclui o estrato "modelos novos"
        (só existe no teste), marcado em `Lote.novo`."""
        t0 = time.time()
        for b in baldes:  # o Leitor recusa cache cuja proveniência não bate com o código atual (cache_valido)
            if b not in self.commits and (self.raiz / "painel" / f"balde={b}").exists():
                ok, motivo = cache_valido(self.raiz, b, self.insumos_sha, self.variaveis.precisa_cache_r2)
                if not ok:
                    raise RuntimeError(f"cache inválido no balde {b}: {motivo} (rode a etapa preparar)")
                self.commits[b] = json.loads((self.raiz / "meta" / f"balde={b}.json").read_text())["commit"]
        pf, lf = arquivos(self.raiz, "painel", baldes), arquivos(self.raiz, "longo", baldes)
        if not pf:
            return None
        conj = ", ".join(f"'{c}'" for c in conjuntos)
        extra = ""
        if so_positivos_de is not None:
            u = so_positivos_de
            extra = (f"AND test_id_ini IN (SELECT test_id_ini FROM read_parquet({lista(lf)}, hive_partitioning=true) "
                     f"WHERE unidade = '{u}' AND falhou_fim) "
                     f"AND {sql_existe_nas_duas_pontas(self.vocab.cruza[u])}")
        self.con.execute(f"""CREATE OR REPLACE TEMP TABLE sel AS
            SELECT (row_number() OVER (ORDER BY vehicle_id, test_id_ini)) - 1 AS r, *
            FROM read_parquet({lista(pf)}, hive_partitioning=true)
            WHERE {sql_conjunto('balde', 'ano_fim', _ORIGEM)} IN ({conj}) {'' if novos else 'AND NOT novo'} {extra}{_EXCLUSAO.e()}""")
        n = self.con.sql("SELECT count(*) FROM sel").fetchone()[0]
        if n == 0:
            return None
        # km inválido → faltante, depois winsorizado nos percentis fixados na base; na configuração final, as
        # colunas e a forma de cada uma vêm de `Variaveis` (sem as flags, exatamente NUMERICAS como antes)
        lim = self.km["limites"]
        nums = [self.variaveis.sql_numerica(c, lim) for c in self.variaveis.numericas]
        # nulo vira NaN aqui: o fetchnumpy entrega nulo como array mascarado, e np.asarray perderia a máscara
        cats = {"make_model": "s.make || '|' || s.model", "make": "s.make", "fuel_type": "s.fuel_type",
                "test_result_ini": "s.test_result_ini"}
        joins = " ".join(f"LEFT JOIN v_{k} ON v_{k}.valor = {e}" for k, e in cats.items())
        t = self.con.sql(f"""
            SELECT s.vehicle_id, s.balde::SMALLINT AS balde, coalesce(s.faixa = '{FAIXA_MENOR}', false) AS faixa_menor,
                   s.novo,
                   s.taxonomia_ini = 'diretiva' AS ini_dir, s.taxonomia_fim = 'diretiva' AS fim_dir,
                   s.reprovou_fim::TINYINT AS y,
                   {", ".join(f"coalesce(({e})::FLOAT, 'nan'::FLOAT) AS n{i}" for i, e in enumerate(nums))},
                   {", ".join(f"coalesce(v_{k}.codigo, -1) AS c_{k}" for k in cats)}
            FROM sel s {joins} ORDER BY s.r""").fetchnumpy()
        num = np.column_stack([np.asarray(t[f"n{i}"], dtype=np.float32) for i in range(len(nums))])
        cat = np.column_stack([np.asarray(t[f"c_{k}"], dtype=np.int32) for k in cats])
        est = ", ".join(f"coalesce(l.{e}, false) AS {e}" for e in ESTADOS_PREDITORES + ("falhou_fim",))
        lg = self.con.sql(f"""
            SELECT s.r, v.ui, {est}
            FROM read_parquet({lista(lf)}, hive_partitioning=true) l
            JOIN sel s USING (test_id_ini) JOIN v_unidade v USING (unidade)""").fetchnumpy()
        comp, y_unid = componentes_esparsos(n, np.asarray(lg["r"]), np.asarray(lg["ui"]),
                                            {e: np.asarray(lg[e]) for e in ESTADOS_PREDITORES + ("falhou_fim",)},
                                            len(self.vocab.unidades))
        lote = Lote(np.asarray(t["vehicle_id"], dtype=np.int64), np.asarray(t["balde"], dtype=np.int16),
                    np.asarray(t["faixa_menor"], dtype=bool), np.asarray(t["ini_dir"], dtype=bool),
                    np.asarray(t["fim_dir"], dtype=bool), num, cat, comp, np.asarray(t["y"], dtype=np.int8), y_unid,
                    np.asarray(t["novo"], dtype=bool))
        self.segundos += time.time() - t0
        self.linhas += n
        return lote


class Entradas:
    """Matrizes de um lote para cada candidato, guardadas por (tipo, chave da máscara) para servir a vários alvos."""

    def __init__(self, lote: Lote, prep_spline: Preparo, prep_linear: Preparo, ctx: "Contexto"):
        self.lote, self.ps, self.pl, self.ctx = lote, prep_spline, prep_linear, ctx
        self._x: dict = {}
        self._alvo: str | None = None

    def _comp(self, alvo: str):
        """Colunas de componente: a forma larga inteira (padrão) ou o recuo do alvo."""
        if self.ctx.componentes == "todas":
            return None
        ui = None if alvo == "global" else self.ctx.vocab.unidades.index(alvo)
        return componentes_recuo(self.lote.comp, len(self.ctx.vocab.unidades), ui)

    def X(self, tipo: str, rows: np.ndarray, chave: str | None = None, alvo: str = "global"):
        a = "todas" if self.ctx.componentes == "todas" else alvo
        if a != self._alvo and self.ctx.componentes != "todas":
            self._x.clear()  # no recuo a matriz é por alvo: não acumula
        self._alvo = a
        if chave is not None and (tipo, chave) in self._x:
            return self._x[(tipo, chave)]
        if tipo not in self._x:
            comp = self._comp(alvo)
            if tipo == "log":
                self._x[tipo] = self.ps.transform(self.lote, comp)
            elif tipo == "lm":
                self._x[tipo] = self.pl.transform(self.lote, comp)
            else:
                self._x[tipo] = matriz_xgb(self.lote, comp)[0]
        X = self._x[tipo]
        X = X if len(rows) == X.shape[0] else X[rows]
        if chave is not None:
            self._x[(tipo, chave)] = X
        return X

    def D(self, rows: np.ndarray, chave: str, modelo: XGBoost, alvo: str = "global"):
        X = self.X("xgb", rows, chave, alvo)  # limpa o cache se o alvo mudou no recuo
        k = ("dm", chave)
        if k not in self._x:
            self._x[k] = modelo.dmatrix(X)
        return self._x[k]


def nota_componentes(modo: str) -> str:
    return ("forma larga: 107 unidades × 6 estados" if modo == "todas" else
            "RECUO usado: 6 estados da própria unidade + nº de unidades com falha e com aviso na inspeção que abre "
            "")


@dataclass
class Contexto:
    vocab: Vocab
    componentes: str = "todas"  # "todas" ou "recuo"


def mascara(lote: Lote, nome: str, vocab: Vocab) -> tuple[np.ndarray, np.ndarray, str]:
    """(linhas em que o alvo existe nas duas pontas, y nessas linhas, chave da máscara)."""
    m, y = alvo(lote, nome, vocab)
    chave = "todos" if nome == "global" or vocab.cruza[nome] else "dir2"
    rows = np.flatnonzero(m)
    return rows, y[rows], chave


@dataclass
class Modelo:
    cand: str  # piso, nulo, logistica, landmark, xgboost
    var: bool
    k: int
    log_w: float
    obj: object
    linhas: int
    positivos: int
    segundos: float
    extra: dict = field(default_factory=dict)
    sha: str | None = None  # sha256 do arquivo do checkpoint (None = não guardado)

    @property
    def chave(self) -> str:
        return f"{self.cand}{'_var' if self.var else ''}_k{self.k}"

    @property
    def candidato(self) -> str:
        return f"{self.cand}{'_var' if self.var else ''}"


def dir_modelos(raiz: Path) -> Path:
    """Checkpoints dos modelos: <cache>/modelos/painel_ate<ano>/ (padrão data/processed/qp1_base/modelos/...)."""
    return PROCESSED / "modelos" / Path(raiz).name


class Checkpoints:
    """O que a execução já calculou para cada alvo, em disco, para retomar depois de uma interrupção.

    Pasta `raiz`/<alvo>/: cada modelo treinado (<chave>.ubj do XGBoost, formato nativo; <chave>.joblib do piso, nulo,
    logística e landmark), inclusive os da curva de aprendizado e da escolha de k; o plano da variante
    (variante.json: o que coube na memória, decidido uma vez); a validação interna (validacao.json) e a recalibração
    (recalibracao.json, o (a, b) de cada candidato). O preparo (Preparo da spline e o linear) fica em _preparo/.

    Cada artefato tem um meta JSON (proveniência de `metadados` + `configuracao`), gravado por último e de forma atômica.
    Ele só vale se a configuração é a da execução e o código é compatível (`codigo_compativel`); o modelo, se além disso
    o sha256 do arquivo bate com o do meta. Validação e recalibração só valem para os mesmos modelos (sha de cada um).
    Senão, o passo se refaz e o artefato se regrava. Nada aqui muda o que se calcula: o modelo carregado é o mesmo objeto
    que o ajuste devolveu.
    """

    def __init__(self, raiz: Path, cfg_modelo: dict, cfg_alvo: dict):
        self.raiz = Path(raiz)
        self.cfg_modelo, self.cfg_alvo = normaliza(cfg_modelo), normaliza(cfg_alvo)
        self.carregados, self.gravados = 0, 0
        self.recusados: list[dict] = []

    def dir(self, alvo: str) -> Path:
        return self.raiz / alvo

    def apagar(self, alvo: str) -> None:
        shutil.rmtree(self.dir(alvo), ignore_errors=True)

    def _meta(self, f: Path, cfg: dict) -> dict | None:
        if not f.exists():
            return None
        try:
            m = json.loads(f.read_text())
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            m, motivo = None, "meta ilegível"
        else:
            ok, motivo = (False, "configuração diferente") if m.get("configuracao") != cfg else codigo_compativel(m)
            if ok:
                return m
        self.recusados.append({"arquivo": str(f), "motivo": motivo})
        print(f"  checkpoint recusado ({motivo}): {f}", flush=True)
        return None

    def _grava_obj(self, d: Path, nome: str, obj, info: dict, cfg: dict) -> str:
        d.mkdir(parents=True, exist_ok=True)
        if isinstance(obj, XGBoost):
            final, tmp = d / f"{nome}.ubj", _tmp(d / nome, ".ubj")  # o XGBoost escolhe o formato pela extensão
            info = {**info, "xgboost": {"base_score": obj.base_score, "rodadas_usadas": obj.rodadas_usadas,
                                        "tipos": obj.tipos, "rodadas": obj.rodadas, "parada": obj.parada,
                                        # só com a grade (configuração final): sem ela, o meta é o de antes
                                        **({"params": obj.params} if getattr(obj, "params", None) else {})}}
        else:
            final, tmp = d / f"{nome}.joblib", _tmp(d / nome, ".joblib")
        try:
            if isinstance(obj, XGBoost):
                obj.b.save_model(str(tmp))
            else:
                import joblib
                joblib.dump(obj, tmp)
            _fsync(tmp)
            os.replace(tmp, final)
        finally:
            tmp.unlink(missing_ok=True)
        sha = sha256(final)
        grava_json(d / f"{nome}.json", {**info, "arquivo": final.name, "sha256_arquivo": sha, "configuracao": cfg,
                                        **prov_agora()})
        self.gravados += 1
        return sha

    def _carrega_obj(self, d: Path, nome: str, cfg: dict):
        m = self._meta(d / f"{nome}.json", cfg)
        if m is None:
            return None
        f = d / m["arquivo"]
        if not f.exists() or sha256(f) != m.get("sha256_arquivo"):
            self.recusados.append({"arquivo": str(f), "motivo": "arquivo ausente ou sha256 diferente do meta"})
            print(f"  checkpoint recusado (arquivo ausente ou sha256 diferente do meta): {f}", flush=True)
            return None
        if "xgboost" in m:
            import xgboost as xgb
            x = m["xgboost"]
            obj = XGBoost(x["rodadas"], x["parada"], x.get("params"))
            obj.b = xgb.Booster()
            obj.b.load_model(str(f))
            obj.b.set_param({"device": XGBoost.PARAMS["device"]})  # prevê no mesmo dispositivo do treino
            obj.base_score, obj.rodadas_usadas, obj.tipos = x["base_score"], x["rodadas_usadas"], x["tipos"]
        else:
            import joblib
            obj = joblib.load(f)
        self.carregados += 1
        return obj, m

    def carregar_modelo(self, alvo: str, chave: str) -> Modelo | None:
        r = self._carrega_obj(self.dir(alvo), chave, self.cfg_modelo)
        if r is None:
            return None
        obj, m = r
        return Modelo(m["cand"], m["var"], m["k"], m["log_w"], obj, m["linhas"], m["positivos"], m["segundos"],
                      m["extra"], sha=m["sha256_arquivo"])

    def salvar_modelo(self, alvo: str, mod: Modelo) -> None:
        info = {"alvo": alvo, "chave": mod.chave, "cand": mod.cand, "var": mod.var, "k": mod.k, "log_w": mod.log_w,
                "linhas": mod.linhas, "positivos": mod.positivos, "segundos": mod.segundos, "extra": mod.extra}
        mod.sha = self._grava_obj(self.dir(alvo), mod.chave, mod.obj, info, self.cfg_modelo)

    def carregar_preparo(self, nome: str):
        r = self._carrega_obj(self.raiz / "_preparo", nome, self.cfg_modelo)
        return None if r is None else r[0]

    def salvar_preparo(self, nome: str, obj) -> None:
        self._grava_obj(self.raiz / "_preparo", nome, obj, {"preparo": nome}, self.cfg_modelo)

    def ler(self, alvo: str, nome: str) -> dict | None:
        m = self._meta(self.dir(alvo) / f"{nome}.json", self.cfg_alvo)
        return None if m is None else m["dados"]

    def gravar(self, alvo: str, nome: str, dados: dict) -> None:
        grava_json(self.dir(alvo) / f"{nome}.json", {"dados": dados, "configuracao": self.cfg_alvo, **prov_agora()})


def prever(mod: Modelo, ent: Entradas, rows: np.ndarray, chave: str, alvo_: str) -> np.ndarray:
    """Log-odds na escala da população (a variante já leva log w)."""
    idade = ent.lote.idade[rows]
    if mod.cand == "piso":
        eta = mod.obj.eta(idade)
    elif mod.cand == "nulo":
        eta = mod.obj.eta(len(rows))
    elif mod.cand == "logistica":
        eta = mod.obj.eta(ent.X("log", rows, chave, alvo_))
    elif mod.cand == "landmark":
        eta = mod.obj.eta(ent.X("lm", rows, chave, alvo_), idade)
    else:
        eta = mod.obj.eta(ent.D(rows, chave, mod.obj, alvo_))
    return corrige_log_odds(eta, float(np.exp(mod.log_w))) if mod.var else eta


# ----------------------------------------------------------------------------------------------------------------------
# 2 · contar: a verificação logo depois do sorteio, no painel
# ----------------------------------------------------------------------------------------------------------------------
def contar(raiz: Path, vocab: Vocab, k_base: int, threads: int, memoria: str, saida: Path) -> dict:
    """Intervalos e falhas por alvo × conjunto × faixa, com as marcas "sem modelo" e "sem avaliação confiável".

    Regra do critério: o conjunto sai do ano da inspeção que fecha; a unidade conta só onde existe nas duas pontas.
    Recortes do treino: a subcoorte da base (baldes 0..k_base−1) e os baldes 0–69 (de onde a variante tira positivos).
    Regiões: "todos" e "faixa_101_500" (só o top-500 de 2006–2020) e "modelos_novos" (o estrato descritivo do teste,
    não entra nas marcas).
    """
    con = duckdb.connect()
    con.execute(f"SET threads={threads}; SET memory_limit='{memoria}';")
    con.execute("CREATE TABLE u (unidade VARCHAR, cruza BOOLEAN)")
    con.executemany("INSERT INTO u VALUES (?, ?)", list(vocab.cruza.items()))
    pf, lf = lista(arquivos(raiz, "painel", range(100))), lista(arquivos(raiz, "longo", range(100)))
    con.execute(f"""CREATE TABLE p AS
        SELECT test_id_ini, balde, coalesce(faixa = '{FAIXA_MENOR}', false) AS faixa_menor, novo, reprovou_fim,
               taxonomia_ini = 'diretiva' AND taxonomia_fim = 'diretiva' AS dir2,
               {sql_conjunto('balde', 'ano_fim', _ORIGEM)} AS conjunto
        FROM read_parquet({pf}, hive_partitioning=true){' WHERE ' + _EXCLUSAO.cond() if _EXCLUSAO.ativa() else ''}""")
    den = con.sql("""SELECT conjunto, balde, faixa_menor, novo, count(*) AS n, count(*) FILTER (dir2) AS n_dir2,
                            count(*) FILTER (reprovou_fim) AS pos_global
                     FROM p GROUP BY ALL""").fetchall()
    pos = con.sql(f"""SELECT l.unidade, p.conjunto, p.balde, p.faixa_menor, p.novo, count(*) AS pos
                      FROM read_parquet({lf}, hive_partitioning=true) l JOIN p USING (test_id_ini) JOIN u USING (unidade)
                      WHERE l.falhou_fim AND (u.cruza OR p.dir2) GROUP BY ALL""").fetchall()
    con.close()
    recortes = {"treino_subcoorte": lambda c, b: c == "treino" and b < k_base,
                "treino_0_69": lambda c, b: c == "treino",
                "validacao_interna": lambda c, b: c == "validacao_interna",
                "calibracao": lambda c, b: c == "calibracao", "teste": lambda c, b: c == "teste"}
    linhas = []
    pos_por: dict = {}
    for unid, c, b, f, nv, n in pos:
        pos_por[(unid, c, b, f, nv)] = n
    alvos = ["global"] + vocab.unidades
    contado = {c for c, *_ in den}
    for a in alvos:
        for rec, cond in recortes.items():
            c_rec = rec.split("_")[0] if rec.startswith("treino") else rec
            for regiao, fsel, nsel in (("todos", (False, True), False), ("faixa_101_500", (True,), False),
                                       ("modelos_novos", (False, True), True)):
                n = p_ = 0
                for c, b, f, nv, nn, nd, pg in den:
                    if not cond(c, b) or f not in fsel or nv != nsel:
                        continue
                    if a == "global":
                        n, p_ = n + nn, p_ + pg
                    else:
                        n += nn if vocab.cruza[a] else nd
                        p_ += pos_por.get((a, c, b, f, nv), 0)
                linhas.append({"alvo": a, "recorte": rec, "regiao": regiao, "contado": c_rec in contado,
                               "intervalos": n if c_rec in contado else None,
                               "falhas": p_ if c_rec in contado else None})
    marcas_ = {}
    for a in alvos:
        get = {(r["recorte"], r["regiao"]): r["falhas"] for r in linhas if r["alvo"] == a}
        mk = cmp.marcas(get[("treino_subcoorte", "todos")], get[("treino_0_69", "todos")], get[("teste", "todos")])
        mf = cmp.marcas(get[("treino_subcoorte", "faixa_101_500")], get[("treino_0_69", "faixa_101_500")],
                        get[("teste", "faixa_101_500")])
        if a == "global":
            # o alvo global não tem variante: sem positivo na base, não há modelo. Difere da leitura literal do item 4 da
            # ("sem positivo nos baldes 0–69"), sem efeito prático: o global tem milhões de positivos na base.
            mk["sem_modelo"] = mk["base_sem_positivo"]
        marcas_[a] = {**mk, "faixa_sem_avaliacao_confiavel": mf["sem_avaliacao_confiavel"]}
    campos = ["alvo", "recorte", "regiao", "contado", "intervalos", "falhas"]
    grava_csv(saida / "contagens.csv", campos, linhas)
    for a in alvos:
        grava_csv(saida / "contagens" / f"contagens_{a}.csv", campos + list(marcas_[a]),
                  ({**r, **marcas_[a]} for r in linhas if r["alvo"] == a))
    # m conta as unidades com avaliação confiável e com modelo
    m_conf = [a for a in vocab.unidades
              if marcas_[a]["sem_avaliacao_confiavel"] is False and marcas_[a]["sem_modelo"] is False]
    return {"marcas": marcas_, "linhas": linhas, "m_bonferroni": len(m_conf) if "teste" in contado else None,
            "conjuntos_contados": sorted(contado)}


def contar_exclusao(raiz: Path, k_base: int, threads: int, memoria: str) -> dict:
    """Linhas (intervalos) e falhas do alvo global que a `--excluir-modelos` tira, por recorte (os de `contar`) e por
    região (top-500 de 2006–2020 e "modelos novos"), lidas do cache inteiro, sem o filtro. Só contagens."""
    if not _EXCLUSAO.ativa():
        return {}
    con = duckdb.connect()
    con.execute(f"SET threads={threads}; SET memory_limit='{memoria}';")
    pf = lista(arquivos(raiz, "painel", range(100)))
    r = con.sql(f"""SELECT {sql_conjunto('balde', 'ano_fim', _ORIGEM)} AS conjunto, balde < {k_base} AS sub, novo,
                           NOT ({_EXCLUSAO.cond()}) AS sai, count(*) AS n, count(*) FILTER (reprovou_fim) AS f
                    FROM read_parquet({pf}, hive_partitioning=true) GROUP BY ALL""").fetchall()
    con.close()
    recortes = {"treino_subcoorte": lambda c, s: c == "treino" and s, "treino_0_69": lambda c, s: c == "treino",
                "validacao_interna": lambda c, s: c == "validacao_interna",
                "calibracao": lambda c, s: c == "calibracao", "teste": lambda c, s: c == "teste"}
    out = {}
    for rec, cond in recortes.items():
        for regiao, nsel in (("top500_2006_2020", False), ("modelos_novos", True)):
            sel = [x for x in r if cond(x[0], x[1]) and bool(x[2]) == nsel]
            antes, sai = sum(x[4] for x in sel), sum(x[4] for x in sel if x[3])
            if not antes:
                continue
            out[f"{rec}|{regiao}"] = {"intervalos_antes": antes, "intervalos_removidos": sai,
                                      "parcela_removida": round(sai / antes, 6),
                                      "falhas_globais_antes": sum(x[5] for x in sel),
                                      "falhas_globais_removidas": sum(x[5] for x in sel if x[3])}
    return out


# ----------------------------------------------------------------------------------------------------------------------
# 3 · ajustar
# ----------------------------------------------------------------------------------------------------------------------
def ajustar_alvo(nome: str, base: Lote, ent: Entradas, es: tuple[Entradas, Lote] | None, leitor: Leitor,
                 vocab: Vocab, a, registro: dict, ck: Checkpoints | None = None) -> list[Modelo]:
    """Todos os modelos de um alvo: base em cada ponto da curva e variante (só subsistema).

    Com `ck`, cada modelo já guardado (meta compatível) é carregado em vez de reajustado, e cada modelo ajustado é
    guardado logo depois do ajuste; o plano da variante (o que coube na memória) se decide uma vez e se guarda, para a
    retomada ajustar exatamente os mesmos modelos. Antes de cada ajuste, atende à parada calma (PARAR).
    """
    K = max(a.subcoortes)
    otim = otimizador_de(a)
    rows_all, y_all, chave = mascara(base, nome, vocab)
    modelos: list[Modelo] = []
    if es is not None:
        es_rows, es_y, _ = mascara(es[1], nome, vocab)
    tipos = matriz_xgb(base.sub(np.arange(1)), None if ent.ctx.componentes == "todas" else componentes_recuo(
        base.comp[:1], len(vocab.unidades), None if nome == "global" else vocab.unidades.index(nome)))[1]
    ex: dict = {}  # lote dos positivos de fora da subcoorte (variante), lido só se algum modelo da variante falta

    def valida():
        return (es[0].X("xgb", es_rows, None, nome), es_y) if es is not None else None

    def carregado(cand, var, k) -> bool:
        mod = ck.carregar_modelo(nome, f"{cand}{'_var' if var else ''}_k{k}") if ck is not None else None
        if mod is not None:
            modelos.append(mod)
            print(f"  {nome} {mod.chave}: do checkpoint", flush=True)
            if cand in ("logistica", "landmark"):
                registra_otimizador(registro, nome, mod, do_checkpoint=True)
        return mod is not None

    def roda(cand, var, k, log_w, rows_b, extra_rows, fit):
        if getattr(a, "so_tempo", False) and cand not in SO_TEMPO:  # ensaio de tempo: só logística e landmark
            return
        y = np.concatenate([y_all_map[rows_b], ex["y_extra_map"][extra_rows]]) if var else y_all_map[rows_b]
        # o piso e o nulo ajustam mesmo sem positivo (taxa zero; a recalibração os leva à de 2021–22)
        if cand not in ("piso", "nulo") and (y.sum() == 0 or y.sum() == len(y)):
            registro.setdefault("sem_ajuste", []).append({"alvo": nome, "modelo": f"{cand}_k{k}", "motivo": "uma classe"})
            return
        rotulo = f"{cand}{'_var' if var else ''}_k{k}"
        checa_parada(f"{nome}, antes de ajustar {rotulo}")
        passo(nome, f"ajustar {rotulo}")
        t0 = time.time()
        gc.collect()
        rss0 = rss_gib()
        gpu = AmostraGPU() if cand == "xgboost" else None
        with AmostraRSS() as mem:
            if gpu:
                with gpu:
                    obj = fit(y)
            else:
                obj = fit(y)
        mod = Modelo(cand, var, k, log_w, obj, len(y), int(y.sum()), round(time.time() - t0, 2),
                     {"rss_gib_antes": rss0, "pico_rss_gib_no_ajuste": round(mem.pico_mib / 1024, 2),
                      "rss_gib_depois": rss_gib(), "pico_rss_gib": pico_rss_gib()})
        if gpu:
            mod.extra["gpu_do_treino_mib"] = gpu.pico_mib - gpu.base_mib
        if cand == "xgboost":
            mod.extra["rodadas"] = obj.rodadas_usadas
        if cand in ("logistica", "landmark"):  # como o otimizador parou: também no landmark, por faixa
            mod.extra.update(obj.resumo_convergencia())
            registra_otimizador(registro, nome, mod)
        if ck is not None:
            ck.salvar_modelo(nome, mod)
        modelos.append(mod)
        print(f"  {nome} {mod.chave}: {len(y)} linhas, {mod.segundos:.0f} s, rss {rss_gib()} GiB", flush=True)

    y_all_map = np.zeros(len(base), dtype=np.int8)
    y_all_map[rows_all] = y_all
    for k in sorted(a.subcoortes):
        rows = rows_all[base.balde[rows_all] < k]
        if not carregado("piso", False, k):
            roda("piso", False, k, 0.0, rows, None, lambda y, r=rows: Piso().fit(base.idade[r], y))
        if k == K and not carregado("nulo", False, k):
            roda("nulo", False, k, 0.0, rows, None, lambda y: Nulo().fit(y))
        if not carregado("logistica", False, k):
            roda("logistica", False, k, 0.0, rows, None,
                 lambda y, r=rows: Logistica(otim).fit(ent.X("log", r, None, nome), y))
        if not carregado("landmark", False, k):
            roda("landmark", False, k, 0.0, rows, None,
                 lambda y, r=rows: Landmark(a.faixas_idade, otim).fit(ent.X("lm", r, None, nome), base.idade[r], y))
        if not carregado("xgboost", False, k):
            roda("xgboost", False, k, 0.0, rows, None,
                 lambda y, r=rows: XGBoost(a.rodadas, a.parada, params_xgb(a)).fit(ent.X("xgb", r, None, nome), y, tipos,
                                                                                   valida(), 0.0))
        gc.collect()
    if nome == "global" or not a.variante:  # no alvo global, só a base
        return modelos
    # variante: subcoorte + positivos do alvo nos baldes 0–69 fora dela
    k_min = min(a.subcoortes)

    def extra_lote() -> Lote | None:
        if "lote" not in ex:
            passo(nome, "ler os positivos de fora da subcoorte (variante)")
            extra = leitor.carregar(range(k_min, BALDES_AJUSTE.stop), ["treino"], so_positivos_de=nome)
            ex["lote"] = extra
            if extra is not None:
                er_all, y_extra, _ = mascara(extra, nome, vocab)
                if len(er_all) != len(extra) or y_extra.min() != 1:
                    raise RuntimeError(f"{nome}: a seleção de positivos trouxe negativo ou intervalo fora das duas pontas")
                y_extra_map = np.zeros(len(extra), dtype=np.int8)
                y_extra_map[er_all] = y_extra
                ex.update(er_all=er_all, y_extra_map=y_extra_map)
        return ex["lote"]

    # o plano (o que cabe na memória) depende da memória residente na hora: decide-se uma vez e se guarda, para que a
    # retomada ajuste os mesmos modelos que a execução contínua
    plano = ck.ler(nome, "variante") if ck is not None else None
    if plano is None:
        extra = extra_lote()
        infos = []
        if extra is not None:
            bytes_linha = base.nbytes() / len(base)
            for k in sorted(a.subcoortes):
                rows = rows_all[base.balde[rows_all] < k]
                er = np.flatnonzero(extra.balde[ex["er_all"]] >= k)
                linhas = len(rows) + len(er)
                # a estimativa soma a parte fixa (a memória residente agora) ao acréscimo por linha
                est = rss_gib() + linhas * bytes_linha * FATOR_MEMORIA / 2**30
                if otim.float64:  # a cópia em float64 dos valores da matriz, durante o ajuste (tcc.candidatos)
                    nnz = int(np.diff(base.comp.indptr)[rows].sum() + np.diff(extra.comp.indptr)[ex["er_all"][er]].sum())
                    # configuração final: mais numéricas e a interação idade × km somam valores por linha fora das componentes
                    nf = nnz_fora_componentes_max(len(_VARIAVEIS.numericas), _VARIAVEIS.interacao_idade_km)
                    est += extra_float64_gib(linhas, nnz) if _VARIAVEIS.padrao() else extra_float64_gib(linhas, nnz, nf)
                pos = int(y_all_map[rows].sum() + len(er))
                neg = int(len(rows) - y_all_map[rows].sum())
                infos.append({"alvo": nome, "k": k, "w": peso_selecao(k), "linhas": linhas, "positivos": pos,
                              "negativos": neg, "razao_1_para": round(neg / max(1, pos), 3),
                              "estimativa_gib": round(est, 2), "cabe": bool(est <= a.limite_variante_gib)})
        plano = {"sem_positivos_de_fora": extra is None, "infos": infos}
        if ck is not None:
            ck.gravar(nome, "variante", plano)
    if plano["sem_positivos_de_fora"]:
        registro.setdefault("variante_sem_positivos_de_fora", []).append(nome)
        return modelos
    for info in plano["infos"]:
        registro.setdefault("variante", []).append(info)
        if not info["cabe"]:
            registro.setdefault("variante_nao_coube", []).append(info)
    cabe = [i["k"] for i in plano["infos"] if i["cabe"]]
    # logística e landmark na maior subcoorte que cabe; boosting em toda subcoorte que cabe
    k_lin = max(cabe) if cabe else None
    for k in cabe:
        w = peso_selecao(k)
        cands = ["xgboost"] + (["logistica", "landmark"] if k == k_lin else [])
        for cand in cands:
            if carregado(cand, True, k):
                continue
            extra = extra_lote()
            er_all = ex["er_all"]
            rows = rows_all[base.balde[rows_all] < k]
            er = np.flatnonzero(extra.balde[er_all] >= k)

            def vx(t, m=None, r=rows, e=er, ea=er_all, lt=extra):
                """Matriz da amostra da variante (subcoorte + positivos de fora), ou só as linhas `m` dela."""
                rb, re_ = (r, ea[e]) if m is None else (r[m[:len(r)]], ea[e][m[len(r):]])
                sub_e = lt.sub(re_)  # o lote de fora não guarda matriz: monta só as linhas pedidas e empilha
                Xe = Entradas(sub_e, ent.ps, ent.pl, ent.ctx).X(t, np.arange(len(sub_e)), None, nome)
                return sp.vstack([ent.X(t, rb, None, nome), Xe], format="csr")
            idade = np.concatenate([base.idade[rows], extra.idade[er_all[er]]])
            if cand == "logistica":
                roda(cand, True, k, np.log(w), rows, er_all[er], lambda y: Logistica(otim).fit(vx("log"), y))
            elif cand == "landmark":
                roda(cand, True, k, np.log(w), rows, er_all[er],
                     lambda y, i=idade: Landmark(a.faixas_idade, otim).fit(None, i, y, montar=lambda m: vx("lm", m)))
            else:
                roda(cand, True, k, np.log(w), rows, er_all[er],
                     lambda y: XGBoost(a.rodadas, a.parada, params_xgb(a)).fit(vx("xgb"), y, tipos, valida(), np.log(w)))
            gc.collect()
    return modelos


# --so-tempo: os candidatos que o otimizador configurável ajusta; os outros não se ajustam no ensaio de tempo
SO_TEMPO = ("logistica", "landmark")
# colunas do so_tempo/so_tempo_<alvo>.csv: só medição (tempo, memória), contagens e a parada do otimizador
CAMPOS_SO_TEMPO = ["alvo", "modelo", "candidato", "variante", "k", "linhas_treino", "positivos_treino", "segundos_ajuste",
                   "rss_gib_antes", "pico_rss_gib_no_ajuste", "rss_gib_depois", "pico_rss_gib", "n_iter", "otim_dtype",
                   "otim_tol", "otim_max_iter", "otim_motivo_parada", "otim_aviso_convergencia", "otim_gradiente_max_abs",
                   "otim_gradiente_abaixo_da_tol", "otim_por_faixa"]


def escrever_so_tempo(modelos: dict[str, list[Modelo]], saida: Path) -> None:
    """so_tempo/so_tempo_<alvo>.csv: uma linha por ajuste, só com as colunas de CAMPOS_SO_TEMPO."""
    for nome, mods in modelos.items():
        rows = [{"alvo": nome, "modelo": m.chave, "candidato": m.candidato, "variante": m.var, "k": m.k,
                 "linhas_treino": m.linhas, "positivos_treino": m.positivos, "segundos_ajuste": m.segundos,
                 **{c: m.extra.get(c) for c in CAMPOS_SO_TEMPO[8:]}} for m in mods]
        grava_csv(saida / "so_tempo" / f"so_tempo_{nome}.csv", CAMPOS_SO_TEMPO, rows)


# acréscimo de memória da variante ≈ linhas × bytes por linha do lote × este fator: 6 × ~92 B ≈ 0,55 GiB por milhão de
# linhas, o acréscimo medido no ensaio (logística da variante de s20174); escolha própria
FATOR_MEMORIA = 6


def otimizador_de(a) -> Otimizador:
    """O otimizador da logística e do landmark pedido na linha de comando; sem as flags, o da configuração base."""
    p = Otimizador()
    return Otimizador(float64=bool(getattr(a, "otimizador_float64", p.float64)),
                      tol=float(getattr(a, "otimizador_tol", p.tol)),
                      max_iter=int(getattr(a, "otimizador_max_iter", p.max_iter)))


def registra_otimizador(registro: dict, nome: str, mod: Modelo, do_checkpoint: bool = False) -> None:
    """Uma linha por ajuste da logística e do landmark no resumo da execução: como o otimizador parou."""
    campos = {k: v for k, v in mod.extra.items() if k == "n_iter" or (k.startswith("otim_") and k != "otim_por_faixa")}
    registro.setdefault("otimizador_por_ajuste", []).append({"alvo": nome, "modelo": mod.chave, **campos,
                                                             **({"do_checkpoint": True} if do_checkpoint else {})})
    if not do_checkpoint and (campos.get("otim_aviso_convergencia") or campos.get("otim_gradiente_abaixo_da_tol") is False):
        print(f"  AVISO {nome} {mod.chave}: o otimizador parou por {campos.get('otim_motivo_parada')} com gradiente "
              f"máximo {campos.get('otim_gradiente_max_abs')} (tol {campos.get('otim_tol')})", flush=True)


# ----------------------------------------------------------------------------------------------------------------------
# --grade-boosting (configuração final): 6 configurações do XGBoost, escolhida SÓ na validação interna
# ----------------------------------------------------------------------------------------------------------------------
def params_xgb(a) -> dict | None:
    """max_depth e learning_rate do XGBoost de todos os alvos: a escolha da grade, ou None (os da configuração base)."""
    return getattr(a, "params_xgb", None) or None


def baldes_escolha_grade(a) -> list[int]:
    """Baldes da validação interna (70–79, anos de treino) que a parada antecipada não usa: onde a grade se compara."""
    return [b for b in BALDES_VALIDACAO_INTERNA if b not in set(a.baldes_parada)]


def config_grade(a) -> dict:
    """A grade declarada (entra na configuração dos checkpoints e das decisões); a escolha sai dela e dos dados."""
    return {"grade": [dict(c) for c in GRADE_XGBOOST], "padrao": dict(PADRAO_XGBOOST), "alvo": "global",
            "subcoorte": max(a.subcoortes), "rodadas": rodadas_grade(a), "parada": a.parada,
            "baldes_parada": list(a.baldes_parada), "baldes_escolha": baldes_escolha_grade(a), "metrica": "brier",
            "margem_dskill": a.grade_margem, "bootstrap": a.bootstrap, "semente": a.semente, "nivel": 0.95,
            "regra": "menor Brier nos baldes de escolha; fica se supera o padrão (8; 0,1): limite inferior do IC 95 % "
                     "normal (bootstrap de veículos) de Δskill = (BS_padrão − BS) / BS_piso, BS_piso em cada réplica, "
                     "acima da margem; senão o padrão; congelada para todos os alvos"}


def rodadas_grade(a) -> int:
    """Teto de rodadas dos ajustes da grade (--grade-rodadas; padrão: o de --rodadas). O valor de referência é 2000."""
    return int(getattr(a, "grade_rodadas", None) or a.rodadas)


def grade_boosting(ent: "Entradas", es: tuple["Entradas", Lote] | None, leitor: Leitor, vocab: Vocab, a,
                   ck: Checkpoints | None = None, saida: Path | None = None, registro: dict | None = None) -> dict:
    """Ajusta as 6 configurações de GRADE_XGBOOST no alvo global, na base (a subcoorte de `max(a.subcoortes)` baldes,
    o mesmo `ent` dos alvos), com a parada antecipada nos `a.baldes_parada` (balde 70), e as compara nos outros
    baldes da validação interna (71–79, anos até 2020) pela medida da validação interna: Brier, piso ajustado na mesma base e IC
    do Δskill por bootstrap de veículos (`a.bootstrap` réplicas, `a.semente`; `tcc.candidatos.escolhe_da_grade`).
    Nada de calibração nem de teste é lido. Cada modelo da grade vai ao
    checkpoint (<modelos>/_grade/) e a escolha também; a retomada reaproveita os dois. Grava
    <saída>/grade_boosting/grade_boosting.json (as 6 validações, o piso, a escolha e a regra)."""
    registro = registro if registro is not None else {}
    cfg = config_grade(a)
    pronta = ck.ler("_grade", "escolha") if ck is not None else None
    if pronta is None:
        if not cfg["baldes_escolha"]:
            raise ValueError("grade do boosting: nenhum balde da validação interna fora da parada antecipada")
        if es is None:
            raise RuntimeError("grade do boosting: sem a validação interna da parada antecipada (--baldes-parada)")
        base = ent.lote
        K = max(a.subcoortes)
        rows, y, _ = mascara(base, "global", vocab)
        comp1 = None if ent.ctx.componentes == "todas" else componentes_recuo(base.comp[:1], len(vocab.unidades), None)
        tipos = matriz_xgb(base.sub(np.arange(1)), comp1)[1]
        es_rows, es_y, _ = mascara(es[1], "global", vocab)
        valid = (es[0].X("xgb", es_rows, None, "global"), es_y)
        X = ent.X("xgb", rows, None, "global")
        d_grade = ck.dir("_grade") if ck is not None else None
        modelos: dict[str, XGBoost] = {}
        for c in GRADE_XGBOOST:
            rot = rotulo_grade(c)
            nome = f"xgboost_{rot}_k{K}"
            r = ck._carrega_obj(d_grade, nome, ck.cfg_modelo) if ck is not None else None
            if r is not None:
                modelos[rot] = r[0]
                print(f"  grade {rot}: do checkpoint", flush=True)
                continue
            checa_parada(f"grade do boosting, antes de ajustar {rot}")
            passo("global", f"grade do boosting: ajustar {rot}")
            t0 = time.time()
            obj = XGBoost(rodadas_grade(a), a.parada, c).fit(X, y, tipos, valid, 0.0)
            info = {"grade": dict(c), "linhas": len(y), "positivos": int(y.sum()), "segundos": round(time.time() - t0, 2),
                    "rodadas_usadas": obj.rodadas_usadas}
            if ck is not None:
                ck._grava_obj(d_grade, nome, obj, info, ck.cfg_modelo)
            registro.setdefault("grade_boosting_ajustes", []).append({"rotulo": rot, **info})
            modelos[rot] = obj
            print(f"  grade {rot}: {len(y)} linhas, {info['segundos']:.0f} s, {obj.rodadas_usadas} rodadas", flush=True)
        del X, valid
        piso = Piso().fit(base.idade[rows], y)
        nomes = [rotulo_grade(c) for c in GRADE_XGBOOST] + ["piso"]
        somas = {n: cmp.Soma() for n in nomes}
        por_veiculo_s, por_veiculo_n = [], []  # o carro fica num balde só: agregar balde a balde é agregar no todo
        for b in cfg["baldes_escolha"]:
            checa_parada(f"grade do boosting, validação interna, antes do balde {b}")
            lote = leitor.carregar([b], ["validacao_interna"])
            if lote is None:
                continue
            eb = Entradas(lote, ent.ps, ent.pl, ent.ctx)
            rb, yb, chb = mascara(lote, "global", vocab)
            dm = modelos[nomes[0]].dmatrix(eb.X("xgb", rb, chb, "global"))
            ps = {rot: cmp.sigmoide(m.eta(dm)) for rot, m in modelos.items()}
            ps["piso"] = cmp.sigmoide(piso.eta(lote.idade[rb]))
            for n in nomes:
                somas[n].add(yb, ps[n])
            _, s_v, n_v = cmp.agrega_por_veiculo(lote.vehicle_id[rb], np.column_stack([(ps[n] - yb) ** 2 for n in nomes]))
            por_veiculo_s.append(s_v)
            por_veiculo_n.append(n_v)
            del eb, lote, dm, ps
            gc.collect()
        val = {n: s.resumo() for n, s in somas.items()}
        s_v, n_v = np.vstack(por_veiculo_s), np.concatenate(por_veiculo_n)
        bsv = s_v.sum(axis=0) / n_v.sum()
        reps = cmp.bootstrap_brier(s_v, n_v, a.bootstrap, semente=a.semente)
        pronta = {**escolhe_da_grade(nomes, bsv, reps, a.grade_margem), "validacao": val, "veiculos": int(len(n_v)),
                  "rodadas_usadas": {rot: m.rodadas_usadas for rot, m in modelos.items()}, "configuracao_da_grade": cfg}
        if ck is not None:
            ck.gravar("_grade", "escolha", pronta)
        del modelos
        gc.collect()
    else:
        print("grade do boosting: escolha do checkpoint", flush=True)
    if saida is not None:
        grava_json(saida / "grade_boosting" / "grade_boosting.json", {**pronta, **prov_agora()})
    print(f"grade do boosting: fica {pronta['rotulo_escolhido']} (menor Brier: {pronta['melhor_brier']}; "
          f"margem {pronta['margem']})", flush=True)
    return pronta


def validar(modelos: dict[str, list[Modelo]], leitor: Leitor, vocab: Vocab, prep: tuple[Preparo, Preparo],
            baldes, registro: dict) -> dict:
    """Validação interna (baldes 70–79, anos de treino): log-loss e Brier de cada modelo, balde a balde.

    `registro["validacao"]` acumula entre chamadas (uma por grupo de alvos). Antes de cada balde, atende ao PARAR.
    """
    somas: dict = {}
    t_prev = 0.0
    n_prev = 0
    for b in baldes:
        checa_parada(f"validação interna de {list(modelos)}, antes do balde {b}")
        lote = leitor.carregar([b], ["validacao_interna"])
        if lote is None:
            continue
        ent = Entradas(lote, *prep)
        t0 = time.time()
        for nome, mods in modelos.items():
            rows, y, chave = mascara(lote, nome, vocab)
            for mod in mods:
                somas.setdefault((nome, mod.chave), cmp.Soma()).add(y, cmp.sigmoide(prever(mod, ent, rows, chave, nome)))
                n_prev += len(rows)
        t_prev += time.time() - t0
        print(f"validação balde {b}: {len(lote)} linhas, rss {rss_gib()} GiB", flush=True)
        del ent, lote
        gc.collect()
    r = registro.setdefault("validacao", {"segundos_previsao": 0.0, "linhas_x_modelos": 0})
    r["segundos_previsao"] = round(r["segundos_previsao"] + t_prev, 1)
    r["linhas_x_modelos"] += n_prev
    return {k: s.resumo() for k, s in somas.items()}


def escrever_validacao(modelos: dict[str, list[Modelo]], val: dict, saida: Path, a) -> dict:
    """CSVs por alvo: validação interna de cada modelo, curva de aprendizado e escolha da subcoorte do boosting."""
    escolhas = {}
    (saida / "validacao").mkdir(parents=True, exist_ok=True)
    for nome, mods in modelos.items():
        rows = []
        for m in mods:
            r = val.get((nome, m.chave), {})
            rows.append({"alvo": nome, "modelo": m.chave, "candidato": m.candidato, "variante": m.var, "k": m.k,
                         "w": round(np.exp(m.log_w), 6) if m.var else None, "linhas_treino": m.linhas,
                         "positivos_treino": m.positivos, "segundos_ajuste": m.segundos, **m.extra,
                         **{f"val_{c}": v for c, v in r.items()}})
        campos = sorted({c for r in rows for c in r}, key=lambda c: list(rows[0]).index(c) if c in rows[0] else 99)
        grava_csv(saida / "validacao" / f"validacao_{nome}.csv", campos, rows)
        # subcoorte do boosting = menor log-loss corrigida na validação interna
        xv = [r for r in rows if r["candidato"] == "xgboost_var" and "val_log_loss" in r]
        if xv:
            melhor = min(xv, key=lambda r: r["val_log_loss"])
            escolhas[nome] = {"k": melhor["k"], "val_log_loss": melhor["val_log_loss"],
                              "candidatos": {r["k"]: r["val_log_loss"] for r in xv}}
            # um arquivo por alvo: uma execução não apaga a de outro alvo
            grava_json(saida / "escolha_k" / f"escolha_k_{nome}.json", escolhas[nome])
    return escolhas


# ----------------------------------------------------------------------------------------------------------------------
# 4 · avaliar (fase completa): recalibração em 2021–22, teste em 2023–25, bootstrap e decisão
# ----------------------------------------------------------------------------------------------------------------------
def selecionados(mods: list[Modelo], K: int, escolha: dict | None) -> list[Modelo]:
    """Os modelos que competem: base em K baldes; variante logística e landmark na maior subcoorte que coube (só há
    uma); boosting na subcoorte escolhida na validação interna."""
    out = {}
    for m in mods:
        if m.cand == "nulo" or (not m.var and m.k == K) or (m.var and m.cand != "xgboost"):
            out[m.candidato] = m
        elif m.var and m.cand == "xgboost" and escolha and m.k == escolha["k"]:
            out[m.candidato] = m
    return [out[c] for c in ["nulo"] + list(cmp.ORDEM) if c in out]


def avaliar(modelos: dict[str, list[Modelo]], escolhas: dict, cont: dict, leitor: Leitor, vocab: Vocab,
            prep: tuple[Preparo, Preparo], a, saida: Path, registro: dict, ck: Checkpoints | None = None,
            prov: dict | None = None) -> list[dict]:
    """Recalibração em 2021–22, teste em 2023–25, métricas, bootstrap e decisão, por grupo de `a.grupo_alvos` alvos.

    Com `ck`, a recalibração de cada alvo (o (a, b) de cada candidato) se guarda logo depois da passada de 2021–22 e, na
    retomada, se carrega se os modelos são os mesmos (sha); então a passada de calibração só lê o que falta. `prov`: a
    proveniência gravada em cada decisão (padrão: a do leitor). Antes de cada balde lido, atende ao PARAR.
    """
    K = max(a.subcoortes)
    sel = {n: selecionados(ms, K, escolhas.get(n)) for n, ms in modelos.items()}
    m_bonf = cont["m_bonferroni"]
    decisoes = []
    nomes = list(sel)
    for g in range(0, len(nomes), a.grupo_alvos):
        grupo = nomes[g:g + a.grupo_alvos]
        recal: dict = {}
        shas = {n: {m.candidato: m.sha for m in sel[n]} for n in grupo}
        for n in grupo:
            r = ck.ler(n, "recalibracao") if ck is not None and all(shas[n].values()) else None
            if r is not None and r["modelos"] == shas[n]:
                recal[n] = {c: tuple(v) for c, v in r["recal"].items()}
                print(f"  {n}: recalibração do checkpoint", flush=True)
        falta = [n for n in grupo if n not in recal]
        if falta:
            passo(falta, f"recalibração ({anos(_ORIGEM.calibracao)})")
            # calibração: log-odds de cada modelo em todos os intervalos de 2021–22 dos baldes 0–79
            cal = {n: {"y": [], **{m.candidato: [] for m in sel[n]}} for n in falta}
            for b in BALDES_CALIBRACAO:
                checa_parada(f"recalibração de {falta}, antes do balde {b}")
                lote = leitor.carregar([b], ["calibracao"])
                if lote is None:
                    continue
                ent = Entradas(lote, *prep)
                for n in falta:
                    rows, y, chave = mascara(lote, n, vocab)
                    cal[n]["y"].append(y)
                    for m in sel[n]:
                        cal[n][m.candidato].append(prever(m, ent, rows, chave, n).astype(np.float32))
                del ent, lote
                gc.collect()
            for n in falta:
                y = np.concatenate(cal[n].pop("y"))
                recal[n] = {c: cmp.recalibra_ajusta(np.concatenate(v), y) for c, v in cal[n].items()}
                if ck is not None and all(shas[n].values()):
                    ck.gravar(n, "recalibracao", {"modelos": shas[n], "recal": {c: list(v) for c, v in recal[n].items()}})
            del cal
            gc.collect()
        # teste: baldes 80–99, 2023–25, nunca reamostrado
        passo(grupo, f"teste ({anos(_ORIGEM.teste)})")
        tst = {n: {"y": [], "vid": [], "faixa": [], "idade": [], "novo": [], "marca": [],
                   **{m.candidato: [] for m in sel[n]}} for n in grupo}
        for b in BALDES_TESTE:  # com o estrato "modelos novos", marcado; só descreve
            checa_parada(f"teste de {grupo}, antes do balde {b}")
            lote = leitor.carregar([b], ["teste"], novos=True)
            if lote is None:
                continue
            ent = Entradas(lote, *prep)
            for n in grupo:
                rows, y, chave = mascara(lote, n, vocab)
                t = tst[n]
                t["y"].append(y), t["vid"].append(lote.vehicle_id[rows]), t["faixa"].append(lote.faixa_menor[rows])
                t["idade"].append(lote.idade[rows]), t["novo"].append(lote.novo[rows])
                t["marca"].append(lote.marca_conhecida[rows])
                for m in sel[n]:
                    t[m.candidato].append(cmp.recalibra_aplica(prever(m, ent, rows, chave, n), *recal[n][m.candidato])
                                          .astype(np.float32))
            del ent, lote
            gc.collect()
        for n in grupo:
            passo(n, "bootstrap e decisão")
            t = {k: np.concatenate(v) for k, v in tst[n].items()}
            decisoes.append(metricas_e_decisao(n, t, [m.candidato for m in sel[n]], recal[n], cont, m_bonf, a, saida,
                                               {**(prov if prov is not None else leitor.proveniencia()),
                                                "componentes": prep[2].componentes,
                                                "componentes_nota": nota_componentes(prep[2].componentes),
                                                "faixas_idade": list(a.faixas_idade)}))
        del tst
        gc.collect()
    return decisoes


def metricas_e_decisao(nome: str, t: dict, cands: list[str], recal: dict, cont: dict, m_bonf, a, saida: Path,
                       prov: dict | None = None) -> dict:
    y = t["y"].astype(float)
    comp = [c for c in cmp.ORDEM if c in cands]
    nivel = 0.95 if nome == "global" else cmp.nivel_bonferroni(max(1, m_bonf or 1))
    linhas_m, linhas_c, linhas_ic = [], [], []
    regioes = {}
    novo = t.get("novo", np.zeros(len(y), bool)).astype(bool)
    marca = t.get("marca", np.ones(len(y), bool)).astype(bool)
    # "todos" e a faixa 101–500 decidem (só o top-500 de 2006–2020); o estrato "modelos novos" só descreve, sem IC
    #, com a marca conhecida e a marca nova à parte
    recortes = (("todos", ~novo, True), ("faixa_101_500", t["faixa"].astype(bool) & ~novo, True),
                ("modelos_novos", novo, False), ("modelos_novos_marca_conhecida", novo & marca, False),
                ("modelos_novos_marca_nova", novo & ~marca, False))
    for regiao, msk, decisivo in recortes:
        if not msk.any():
            continue
        yr = y[msk]
        bs = {c: cmp.brier(yr, t[c][msk]) for c in cands}
        for c in cands:
            linhas_m.append({"alvo": nome, "regiao": regiao, "candidato": c, "n": int(msk.sum()),
                             "falhas": int(yr.sum()), "brier": bs[c], "log_loss": cmp.log_loss(yr, t[c][msk]),
                             "brier_escalonado_piso": cmp.escalonado(bs[c], bs["piso"]),
                             "brier_escalonado_nulo": cmp.escalonado(bs[c], bs["nulo"]),
                             "recal_a": recal[c][0], "recal_b": recal[c][1]})
            for r in cmp.calibracao_por_faixa(t["idade"][msk], yr, t[c][msk], a.faixas_idade):
                linhas_c.append({"alvo": nome, "regiao": regiao, "candidato": c, **r})
        if not decisivo:
            continue
        sq = np.column_stack([(t[c][msk] - yr) ** 2 for c in comp])
        _, s, nv = cmp.agrega_por_veiculo(t["vid"][msk], sq)
        reps = cmp.bootstrap_brier(s, nv, a.bootstrap, semente=a.semente)
        bsv = np.array([bs[c] for c in comp])
        regioes[regiao] = (bsv, reps)
        # estimativa e IC de Δskill de todos os pares, e quem supera quem pela margem
        linhas_ic += [{"alvo": nome, "regiao": regiao, **par} for par in cmp.pares(comp, bsv, reps, nivel)]
    for nomearq, linhas in (("metricas", linhas_m), ("calibracao", linhas_c), ("ic", linhas_ic)):
        grava_csv(saida / nomearq / f"{nomearq}_{nome}.csv", list(linhas[0]), linhas)
    mk = cont["marcas"][nome]
    # com menos de 200 falhas no teste na faixa 101–500, a faixa não decide neste alvo
    d = cmp.decide(comp, regioes, nivel, faixa_confiavel=mk["faixa_sem_avaliacao_confiavel"] is False)
    dec = {"alvo": nome, **mk, **d, "candidatos": ";".join(comp), "m_bonferroni": m_bonf,
           **({"m_bonferroni_contado": cont["m_bonferroni_contado"]} if "m_bonferroni_contado" in cont else {}),
           **(prov or {}), **prov_agora()}
    # a decisão é a última saída do alvo e a marca de pronto (`decisao_pronta`): atômica, depois de todas as outras
    grava_json(saida / "decisao" / f"decisao_{nome}.json", dec)
    return dec


def decisao_pronta(saida: Path, nome: str, cfg_decisao: dict) -> tuple[bool, str]:
    """O alvo está pronto se decisao/decisao_<alvo>.json existe, se lê e é homogênea com a execução atual: mesma
    configuração (`configuracoes`: componentes, faixas de idade, subcoortes, semente, bootstrap, insumos, ...) e código
    compatível (`codigo_compativel`: mesmo commit, ou um do qual src/ e scripts/ não mudaram)."""
    f = saida / "decisao" / f"decisao_{nome}.json"
    if not f.exists():
        return False, "sem decisão"
    try:
        d = json.loads(f.read_text())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False, "decisão ilegível"
    if d.get("alvo") != nome:
        return False, "decisão de outro alvo"
    if normaliza(d.get("configuracao")) != normaliza(cfg_decisao):
        return False, "configuração diferente"
    return codigo_compativel(d)


def tira_decisao(saida: Path, nome: str) -> Path | None:
    """Tira a decisão de um alvo que vai ser refeito de decisao/ (onde o `consolidar` lê) para decisao/substituidas/,
    com a hora no nome: fica o rastro, e uma interrupção no meio do refazer não deixa a decisão velha valendo."""
    f = saida / "decisao" / f"decisao_{nome}.json"
    if not f.exists():
        return None
    destino = saida / "decisao" / "substituidas" / f"decisao_{nome}.{time.strftime('%Y%m%dT%H%M%S')}.json"
    destino.parent.mkdir(parents=True, exist_ok=True)
    os.replace(f, destino)
    return destino


def configuracoes(a, raiz: Path, insumos_sha: str, km: dict, m_bonferroni) -> tuple[dict, dict, dict]:
    """(modelo, alvo, decisão): o que tem de ser igual para reaproveitar um modelo guardado, um passo do alvo
    (plano da variante, validação, recalibração) ou a decisão pronta. Cada nível contém o anterior."""
    uv_lock = ROOT / "uv.lock"
    modelo = {"cache": Path(raiz).name, "insumos_sha256": insumos_sha, "winsorizacao_km": km["limites"],
              "uv_lock_sha256": sha256(uv_lock) if uv_lock.exists() else None,
              "componentes": a.componentes, "faixas_idade": list(a.faixas_idade), "subcoortes": sorted(a.subcoortes),
              "variante": a.variante, "rodadas": a.rodadas, "parada": a.parada, "baldes_parada": list(a.baldes_parada)}
    # o otimizador só entra quando difere do da configuração base: no padrão, a configuração tem as mesmas chaves de antes
    # (essas chaves têm de estar nos checkpoints); cada modelo grava o seu (otim_*)
    if otimizador_de(a) != Otimizador():
        modelo["otimizador"] = otimizador_de(a).config()
    if _EXCLUSAO.ativa():  # idem: só com --excluir-modelos (o universo, o vocabulário e os modelos mudam)
        modelo["exclusao_modelos_sha256"] = _EXCLUSAO.sha256
    if not _VARIAVEIS.padrao():  # idem: só com as flags de variáveis da configuração final
        modelo["variaveis"] = _VARIAVEIS.config()
    if getattr(a, "grade_boosting", False):  # idem: a grade declarada (a escolha sai dela e dos dados, e se grava)
        modelo["grade_boosting"] = config_grade(a)
    if origem_meta():  # idem: só numa origem que não a principal (os conjuntos e os rankings mudam)
        modelo["origem"] = origem_meta()
    alvo_ = {**modelo, "limite_variante_gib": a.limite_variante_gib}
    decisao = {**alvo_, "bootstrap": a.bootstrap, "semente": a.semente, "m_bonferroni": m_bonferroni,
               "margem_dskill": cmp.MARGEM}
    return normaliza(modelo), normaliza(alvo_), normaliza(decisao)


def consolidar(saida: Path) -> dict:
    """Junta as decisões gravadas por alvo (de todas as execuções) em decisao.csv e no resumo consolidado."""
    decs = [json.loads(f.read_text()) for f in sorted((saida / "decisao").glob("decisao_*.json"))]
    if not decs:
        return {}
    campos = list(dict.fromkeys(c for d in decs for c in d))
    plano = lambda v: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v  # noqa: E731
    grava_csv(saida / "decisao.csv", campos, [{k: plano(v) for k, v in d.items()} for d in decs])
    conf = [d for d in decs if d["alvo"] != "global" and d.get("sem_avaliacao_confiavel") is False
            and d.get("sem_modelo") is False]
    commits = sorted({d.get("commit") for d in decs})
    # as decisões juntadas têm de vir da mesma configuração: valores encontrados por campo, e a marca de heterogeneidade
    homog = {c: sorted({json.dumps(d.get(c), ensure_ascii=False) for d in decs})
             for c in ("componentes", "faixas_idade", "insumos_sha256", "codigo_nao_commitado", "configuracao")}
    heterogeneo = any(len(v) > 1 for v in homog.values())
    nao_commit = [d["alvo"] for d in decs if d.get("codigo_nao_commitado") is not False]
    if heterogeneo or nao_commit:
        print(f"AVISO consolidar: decisões heterogêneas {homog}; com código não commitado: {nao_commit}", flush=True)
    return {"alvos_decididos": len(decs), "homogeneidade": homog, "heterogeneo": heterogeneo,
            "decisoes_com_codigo_nao_commitado": nao_commit, "decisao_global": next((d for d in decs if d["alvo"] == "global"), None),
            "vitorias_por_tecnica_nos_subsistemas_confiaveis": {
                t: sum(d["tecnica_escolhida"] == t for d in conf) for t in ("piso", "logistica", "landmark", "xgboost")},
            "subsistemas_confiaveis_decididos": len(conf), "commits_das_decisoes": commits,
            "execucoes": sorted(f.name for f in (saida / "execucoes").glob("resumo_*.json"))}


# ----------------------------------------------------------------------------------------------------------------------
# extrapolação (fase ensaio)
# ----------------------------------------------------------------------------------------------------------------------
def extrapolar(raiz: Path, vocab: Vocab, cont: dict, modelos: dict[str, list[Modelo]], registro: dict, a,
               alvos_a: list[str], alvos_b: list[str]) -> dict:
    """[INFERÊNCIA, linear nas linhas] tempo e memória da fase completa a partir do ensaio (subcoorte de 1 balde)."""
    import pandas as pd
    K_full = SUBCOORTE_BASE
    cnt = {(r["alvo"], r["recorte"], r["regiao"]): r for r in cont["linhas"]}
    con = duckdb.connect()
    pf = lista(arquivos(raiz, "painel", range(100)))
    por_balde = dict(con.sql(f"""SELECT balde, count(*) FROM read_parquet({pf}, hive_partitioning=true)
                                 WHERE ano_fim <= {TREINO_ATE}{_EXCLUSAO.e()} GROUP BY 1""").fetchall())
    dir2_por_balde = dict(con.sql(f"""SELECT balde, count(*) FROM read_parquet({pf}, hive_partitioning=true)
        WHERE ano_fim <= {TREINO_ATE} AND taxonomia_ini = 'diretiva' AND taxonomia_fim = 'diretiva'{_EXCLUSAO.e()}
        GROUP BY 1""").fetchall())
    # veículos por intervalo em 3 anos (análogo do teste, 2023–25): 2018–2020 dos baldes de validação
    vpi = con.sql(f"""SELECT count(DISTINCT vehicle_id) / count(*) FROM read_parquet({pf}, hive_partitioning=true)
                      WHERE ano_fim BETWEEN 2018 AND 2020 AND balde BETWEEN 70 AND 79{_EXCLUSAO.e()}""").fetchone()[0]
    con.close()
    # intervalos de calibração e teste ≈ inspeções do recorte top-500 por partição (faixas.csv; por inspeção)
    fx = pd.read_csv(ROOT / "reports" / "recorte_e_particoes" / "faixas.csv")
    fx = fx[fx["faixa"] != FAIXA_RESTO].groupby("particao")["inspecoes"].sum()
    n_cal, n_teste = float(fx["calibracao"]), float(fx["teste"])
    # preparar: tempo por balde no ensaio (anos até 2020) × razão de inspeções 2006–2025 / 2006–2020
    log = [json.loads(x) for x in open(raiz / "preparar_log.jsonl")]
    s_balde = sum(r["segundos"] for r in log) / sum(len(r["baldes"]) for r in log)
    tempo = pd.read_csv(ROOT / "reports" / "balanceamento" / "completo" / "tempo.csv")
    r_anos = tempo["inspecoes"].sum() / tempo.loc[tempo["ano"] <= TREINO_ATE, "inspecoes"].sum()
    t_preparar = s_balde * 100 * r_anos
    # ajuste: segundos por linha de cada candidato, medidos com 1 balde
    spl: dict = {}
    for mods in modelos.values():
        for m in mods:
            spl.setdefault(m.candidato, []).append(m.segundos / m.linhas)
    spl = {c: float(np.median(v)) for c, v in spl.items()}
    # memória: o pico do ensaio escalado pela razão entre a maior amostra de ajuste da fase completa e a do ensaio (por cima:
    # a parte fixa - vocabulário, validação de um balde - também é escalada)
    # memória = parte fixa + acréscimo por linha do ajuste. Acréscimo: o maior (pico no ajuste − RSS antes) / linhas
    # entre os ajustes de mais de 1 M de linhas. Parte fixa: o RSS antes desse ajuste, com a subcoorte da base
    # crescendo de 1 para 10 baldes.
    todos = [m for ms in modelos.values() for m in ms if m.linhas > 1_000_000]
    inc = lambda m: (m.extra["pico_rss_gib_no_ajuste"] - m.extra["rss_gib_antes"]) / m.linhas  # noqa: E731
    pior = max(todos, key=inc)
    gib_por_linha = inc(pior)
    fixo = pior.extra["rss_gib_antes"] + registro["base"]["mib"] / 1024 * (K_full / max(a.subcoortes) - 1)
    lin_b = lambda k: sum(por_balde.get(b, 0) for b in range(k))  # noqa: E731
    lin_b2 = lambda k: sum(dir2_por_balde.get(b, 0) for b in range(k))  # noqa: E731
    n_val = sum(por_balde.get(b, 0) for b in BALDES_VALIDACAO_INTERNA)
    # previsão: segundos por (linha × modelo), medidos na validação interna do ensaio
    s_prev = registro["validacao"]["segundos_previsao"] / max(1, registro["validacao"]["linhas_x_modelos"])
    s_ler = leitor_s_por_linha = registro["leitura"]["segundos"] / max(1, registro["leitura"]["linhas"])
    # bootstrap: segundos por réplica por veículo (sintético, mesmo código)
    rng = np.random.default_rng(0)
    V = 2_000_000
    s = rng.random((V, 8))
    t0 = time.time()
    cmp.bootstrap_brier(s, np.ones(V), 5)
    s_rep_v = (time.time() - t0) / 5 / V

    def cenario(alvos: list[str]) -> dict:
        t_aj, t_pred_val, t_pred_ct, t_boot, max_lin = 0.0, 0.0, 0.0, 0.0, 0
        n_mods_val = 0
        for nome in alvos:
            dir2 = nome != "global" and not vocab.cruza[nome]
            lb = lin_b2 if dir2 else lin_b
            # base: curva 1, 2, 5, 10 baldes × (piso, logística, landmark, xgboost) + nulo
            for c in ("piso", "logistica", "landmark", "xgboost"):
                t_aj += spl.get(c, 0) * sum(lb(k) for k in SUBCOORTES)
            n_mods_val += 4 * len(SUBCOORTES) + 1
            if nome != "global":
                pos_fora = (cnt[(nome, "treino_0_69", "todos")]["falhas"] or 0) - \
                           (cnt[(nome, "treino_subcoorte", "todos")]["falhas"] or 0)
                frac = lambda k: (70 - k) / (70 - 1)  # noqa: E731 - positivos fora da subcoorte de k baldes
                for k in SUBCOORTES:
                    lin = lb(k) + pos_fora * frac(k)
                    t_aj += spl.get("xgboost_var", 0) * lin
                    if k == K_full:
                        t_aj += (spl.get("logistica_var", 0) + spl.get("landmark_var", 0)) * lin
                    max_lin = max(max_lin, lin)
                n_mods_val += len(SUBCOORTES) + 2
            max_lin = max(max_lin, lb(K_full))
            t_pred_val += s_prev * n_val * (4 * len(SUBCOORTES) + 1 + (0 if nome == "global" else len(SUBCOORTES) + 2))
            n_sel = 5 if nome == "global" else 8
            t_pred_ct += s_prev * (n_cal + n_teste) * n_sel
            t_boot += s_rep_v * n_teste * vpi * a.bootstrap * 2
        # um grupo de `--grupo-alvos` alvos por vez: validação interna, calibração e teste se leem uma vez por grupo
        grupos = -(-len(alvos) // a.grupo_alvos)
        t_ler = s_ler * (lin_b(K_full) + grupos * (n_val + n_cal + n_teste))
        total = t_preparar + t_aj + t_pred_val + t_pred_ct + t_boot + t_ler
        return {"alvos": len(alvos), "horas_total": round(total / 3600, 1),
                "horas": {"preparar_100_baldes_2006_2025": round(t_preparar / 3600, 2), "ajuste": round(t_aj / 3600, 1),
                          "previsao_validacao_interna": round(t_pred_val / 3600, 1),
                          "previsao_calibracao_e_teste": round(t_pred_ct / 3600, 1),
                          "bootstrap": round(t_boot / 3600, 1), "leitura_do_cache": round(t_ler / 3600, 1)},
                "maior_amostra_de_ajuste": int(max_lin),
                "pico_rss_gib_estimado": round(fixo + gib_por_linha * max_lin, 1)}

    return {"nota": "[INFERÊNCIA] extrapolação linear nas linhas a partir do ensaio com subcoorte de 1 balde; "
                    "calibração e teste estimados pelas inspeções do top-500 por partição (faixas.csv; sem o "
                    "filtro de --excluir-modelos, então por cima quando há exclusão)",
            "insumos": {"segundos_preparar_por_balde_ate_2020": round(s_balde, 1), "razao_inspecoes_2006_2025_sobre_ate_2020":
                        round(float(r_anos), 3), "segundos_ajuste_por_linha": spl,
                        "rss_gib_acrescimo_por_milhao_de_linhas": round(gib_por_linha * 1e6, 3),
                        "rss_gib_parte_fixa_estimada": round(fixo, 2), "ajuste_de_referencia": pior.chave,
                        "linhas_ajuste_de_referencia": pior.linhas, "pico_rss_gib_processo_ensaio": pico_rss_gib(),
                        "linhas_treino_subcoorte_10_baldes": lin_b(K_full), "linhas_validacao_interna": n_val,
                        "intervalos_calibracao_estimados": n_cal, "intervalos_teste_estimados": n_teste,
                        "veiculos_por_intervalo_em_3_anos": float(vpi), "segundos_previsao_por_linha_modelo": s_prev,
                        "segundos_leitura_por_linha": leitor_s_por_linha,
                        "segundos_bootstrap_por_replica_por_veiculo": s_rep_v, "replicas": a.bootstrap,
                        "grupo_alvos": a.grupo_alvos},
            "a_global_mais_top20": cenario(alvos_a), "b_todos_os_alvos": cenario(alvos_b)}


# ----------------------------------------------------------------------------------------------------------------------
# um grupo de alvos por vez (padrão 10): ajustar, validação interna, avaliar; pula os prontos, retoma dos checkpoints
# ----------------------------------------------------------------------------------------------------------------------
def prepara(ck: Checkpoints | None, base: Lote, vocab: Vocab) -> tuple[Preparo, Preparo]:
    """Preparo da logística (com spline) e do landmark (linear), ajustados na base; do checkpoint, se houver. Com
    --interacao-idade-km, só o da logística leva a interação."""
    out = []
    for nome, spline in (("preparo_spline", True), ("preparo_linear", False)):
        p = ck.carregar_preparo(nome) if ck is not None else None
        if p is None:
            p = (Preparo(vocab, spline=spline, interacao_idade_km=True) if spline and _VARIAVEIS.interacao_idade_km
                 else Preparo(vocab, spline=spline)).fit(base)
            if ck is not None:
                ck.salvar_preparo(nome, p)
        out.append(p)
    return out[0], out[1]


def validar_alvos(mods: dict[str, list[Modelo]], ck: Checkpoints | None, leitor: Leitor, vocab: Vocab, prep,
                  registro: dict, reaproveita: bool = True) -> dict:
    """`validar` só nos alvos sem validação guardada para os mesmos modelos (sha); guarda a de cada alvo depois.

    `reaproveita=False` (ensaio): sempre mede, porque a extrapolação usa o tempo de previsão medido aqui."""
    val, falta, shas = {}, {}, {}
    for nome, ms in mods.items():
        shas[nome] = {m.chave: m.sha for m in ms}
        v = ck.ler(nome, "validacao") if reaproveita and ck is not None and all(shas[nome].values()) else None
        if v is not None and v["modelos"] == shas[nome]:
            val.update({(nome, c): r for c, r in v["val"].items()})
            print(f"  {nome}: validação interna do checkpoint", flush=True)
        else:
            falta[nome] = ms
    if falta:
        passo(list(falta), "validação interna (baldes 70–79)")
        novo = validar(falta, leitor, vocab, prep, BALDES_VALIDACAO_INTERNA, registro)
        val.update(novo)
        for nome in falta:
            if ck is not None and all(shas[nome].values()):
                ck.gravar(nome, "validacao", {"modelos": shas[nome],
                                              "val": {c: r for (n, c), r in novo.items() if n == nome}})
    return val


def rodar(a, raiz: Path, saida: Path, vocab: Vocab, alvos: list[str], cont: dict, insumos_sha: str, cache_prov: dict,
          registro: dict, resumo: dict) -> tuple[dict[str, list[Modelo]], dict]:
    """Ajuste, validação interna e (fase completa) avaliação, um grupo de `a.grupo_alvos` alvos por vez (padrão: 10).

    Na fase completa com a etapa avaliar, pula o alvo cuja decisão já existe e é homogênea com esta execução
    (`decisao_pronta`); `a.refazer_alvos` apaga antes a decisão e os checkpoints dos alvos pedidos. Os modelos, o plano
    da variante, a validação e a recalibração vêm do checkpoint quando o meta bate (`Checkpoints`). O resultado é o
    mesmo de uma execução contínua: cada alvo só usa os seus modelos, e a mesma semente dá as mesmas réplicas.
    Devolve (modelos sem o objeto treinado, só para o registro e a extrapolação; escolhas de k).
    """
    so_tempo = bool(getattr(a, "so_tempo", False))  # ensaio de tempo: só ajuste, sem checkpoint nem avaliação
    completa = a.fase == "completa" and "avaliar" in a.etapas and not so_tempo
    K = max(a.subcoortes)
    km = percentis_km(raiz, a.threads, a.memoria)  # fixados uma vez, reusados em todo lote
    resumo["winsorizacao_km"] = km
    cfg_m, cfg_a, cfg_d = configuracoes(a, raiz, insumos_sha, km, cont["m_bonferroni"])
    ck = None if so_tempo else Checkpoints(Path(a.modelos) if getattr(a, "modelos", None) else dir_modelos(raiz),
                                           cfg_m, cfg_a)
    for n in [*alvos, "_preparo"] if ck is not None else []:  # só as pastas desta execução
        limpa_temporarios(ck.dir(n))
    if getattr(a, "refazer_alvos", False) and ck is not None:
        for n in alvos:
            tira_decisao(saida, n)
            ck.apagar(n)
        print(f"--refazer-alvos: decisões e checkpoints de {len(alvos)} alvo(s) apagados; para retomar uma interrupção "
              "desta execução, rode o mesmo comando SEM --refazer-alvos", flush=True)
    prontos, pendentes, refeitos = [], [], {}
    for n in alvos:
        if cont["marcas"][n]["sem_modelo"]:
            registro.setdefault("sem_modelo", []).append(n)
            prontos.append(n)
            continue
        ok, motivo = decisao_pronta(saida, n, cfg_d) if completa else (False, "sem a etapa avaliar")
        (prontos if ok else pendentes).append(n)
        if not ok and motivo not in ("sem decisão", "sem a etapa avaliar"):
            refeitos[n] = motivo
            tira_decisao(saida, n)  # antes de refazer: o consolidar nunca junta a decisão velha às métricas novas
    registro["alvos_pulados_prontos"] = [n for n in prontos if not cont["marcas"][n]["sem_modelo"]]
    registro["alvos_com_decisao_refeita"] = refeitos

    def progresso(**kw):
        _ESTADO.grava(alvos_total=len(alvos), alvos_prontos=len(prontos), prontos=list(prontos),
                      pendentes=[n for n in alvos if n not in prontos], **kw)

    print(f"progresso: {len(prontos)}/{len(alvos)} alvos prontos (pulados: {len(registro['alvos_pulados_prontos'])}, "
          f"sem modelo: {len(registro.get('sem_modelo', []))}); a fazer: {len(pendentes)}"
          + (f", a começar por {pendentes[0]}" if pendentes else ""), flush=True)
    if refeitos:
        print(f"decisões existentes não homogêneas com esta execução, refeitas: {refeitos}", flush=True)
    progresso(rodando=None)
    modelos_meta: dict[str, list[Modelo]] = {}
    escolhas: dict = {}
    if not pendentes:
        return modelos_meta, escolhas
    leitor = Leitor(raiz, vocab, a.threads, a.memoria, insumos_sha, km)
    et = registro["etapas"]
    try:
        passo(None, "ler a subcoorte da base e o preparo")
        base = leitor.carregar(baldes_subcoorte(K), ["treino"])
        registro["base"] = {"linhas": len(base), "mib": round(base.nbytes() / 2**20, 1), "rss_gib": rss_gib()}
        prep = (*prepara(ck, base, vocab), Contexto(vocab, a.componentes))
        ent = Entradas(base, *prep)
        # a parada antecipada do boosting lê a validação interna; o ensaio de tempo não ajusta boosting nem a lê
        es_l = None if so_tempo else leitor.carregar(a.baldes_parada, ["validacao_interna"])
        es = (Entradas(es_l, *prep), es_l) if es_l is not None else None
        prov = {**cache_prov, "configuracao": cfg_d}
        if getattr(a, "grade_boosting", False) and not so_tempo:  # antes de qualquer alvo: a escolha vale para todos
            g = grade_boosting(ent, es, leitor, vocab, a, ck, saida, registro)
            a.params_xgb = g["escolhido"]
            resumo["grade_boosting"] = g
            prov["xgboost_params"] = g["escolhido"]
        G = max(1, a.grupo_alvos)
        for g in range(0, len(pendentes), G):
            grupo = pendentes[g:g + G]
            print(f"[{len(prontos)}/{len(alvos)} prontos] agora: {', '.join(grupo)}", flush=True)
            mods: dict[str, list[Modelo]] = {}
            t0 = time.time()
            for nome in grupo:
                checa_parada(f"antes do alvo {nome}")
                passo(nome, "ajustar")
                t1 = time.time()
                mods[nome] = ajustar_alvo(nome, base, ent, es, leitor, vocab, a, registro, ck)
                registro.setdefault("segundos_por_alvo", {})[nome] = round(time.time() - t1, 1)
            et["ajustar"] = round(et.get("ajustar", 0) + time.time() - t0, 1)
            if so_tempo:  # nada de validação interna, calibração nem teste: só o que o ajuste mediu
                escrever_so_tempo(mods, saida)
                for nome in grupo:
                    for m in mods[nome]:
                        m.obj = None
                    modelos_meta[nome] = mods[nome]
                del mods
                gc.collect()
                progresso(rodando=None)
                continue
            t0 = time.time()
            val = validar_alvos(mods, ck, leitor, vocab, prep, registro, reaproveita=a.fase == "completa")
            et["validacao_interna"] = round(et.get("validacao_interna", 0) + time.time() - t0, 1)
            escolhas.update(escrever_validacao(mods, val, saida, a))
            if completa:
                t0 = time.time()
                # o grupo inteiro numa passada (len(grupo) <= G); grava decisao/decisao_<alvo>.json de cada alvo
                avaliar(mods, escolhas, cont, leitor, vocab, prep, a, saida, registro, ck, prov)
                et["avaliar"] = round(et.get("avaliar", 0) + time.time() - t0, 1)
                prontos.extend(grupo)
            for nome in grupo:
                for m in mods[nome]:
                    m.obj = None  # libera a memória; o modelo está no checkpoint
                modelos_meta[nome] = mods[nome]
            del mods
            gc.collect()
            progresso(rodando=None)
    finally:
        registro["leitura"] = {"segundos": round(leitor.segundos, 1), "linhas": leitor.linhas}
        registro["cache_usado"] = leitor.proveniencia()
        registro["checkpoints"] = ({"pasta": str(ck.raiz), "carregados": ck.carregados, "gravados": ck.gravados,
                                    "recusados": ck.recusados} if ck is not None else
                                   {"pasta": None, "nota": "--so-tempo: nenhum checkpoint lido nem gravado"})
    return modelos_meta, escolhas


def comando_de_retomada(argv: list[str]) -> str:
    """O mesmo comando, sem --refazer-alvos (que apaga o que esta execução já fez)."""
    args = [t for t in argv[1:] if t != "--refazer-alvos"]
    return shlex.join(["uv", "run", "--extra", "boost", "python", "scripts/qp1_comparacao.py", *args])


def _sobrepoe(p: Path, q: Path) -> bool:
    """p e q são a mesma pasta, ou uma está dentro da outra."""
    p, q = Path(p).resolve(), Path(q).resolve()
    return p == q or q in p.parents or p in q.parents


def confere_isolamento(a, saida: Path) -> None:
    """Com --saida diferente da padrão, nada da configuração base se lê nem se sobrescreve: a saída (e com ela o PARAR, o
    estado.json, as decisões que se pulam por prontas) fica fora de reports/qp1_base, e os checkpoints têm de vir
    de um `--modelos` próprio, fora dos checkpoints da configuração base (<cache da configuração base>/modelos). O --so-tempo e uma
    execução sem a etapa ajustar não usam checkpoints. Na saída padrão, nada muda."""
    padrao = REPORTS / "ensaio" if a.fase == "ensaio" else REPORTS
    novas = [f for f, v in (("--excluir-modelos", getattr(a, "excluir_modelos", None)),
                            ("--so-tempo", getattr(a, "so_tempo", False)),
                            ("--variaveis-r2", getattr(a, "variaveis_r2", False)),
                            ("--aviso-que-some", getattr(a, "aviso_que_some", "nenhum") != "nenhum"),
                            ("--interacao-idade-km", getattr(a, "interacao_idade_km", False)),
                            ("--grade-boosting", getattr(a, "grade_boosting", False)),
                            ("--origem", getattr(a, "origem", PRINCIPAL.nome) != PRINCIPAL.nome),
                            ("--m-bonferroni", getattr(a, "m_bonferroni", None) is not None)) if v]
    if Path(saida).resolve() == padrao.resolve():
        if novas:  # com as flags da configuração final, a saída e os checkpoints da configuração base seriam refeitos no lugar
            sys.exit(f"{', '.join(novas)}: exige --saida própria (e --modelos próprio), fora da configuração base")
        return
    # o cache da configuração base só se lê: preparar sobre ele (que regrava unidades.json e, com --refazer-cache, os baldes)
    # fica recusado fora da saída padrão; para um cache novo, --cache numa pasta própria
    if "preparar" in getattr(a, "etapas", []) and _sobrepoe(PROCESSED, PROCESSED_PADRAO):
        sys.exit(f"etapa preparar com --saida própria sobre o cache da configuração base ({PROCESSED_PADRAO}): use --cache "
                 "numa pasta própria (ex.: data/processed/qp1_prelim)")
    if _sobrepoe(saida, REPORTS):
        sys.exit(f"--saida {saida}: coincide com a pasta da configuração base ({REPORTS}), fica dentro dela ou a contém; "
                 "use uma pasta própria (ex.: reports/qp1_prelim)")
    if getattr(a, "so_tempo", False) or "ajustar" not in getattr(a, "etapas", ["ajustar"]):
        return  # sem ajuste (só preparar e contar) ou no ensaio de tempo, nenhum checkpoint se lê nem se grava
    if not getattr(a, "modelos", None):
        sys.exit("--saida própria exige --modelos próprio: sem ele, os checkpoints seriam os da configuração base")
    protegidos = [PROCESSED_PADRAO / "modelos"] + ([PROCESSED / "modelos"] if PROCESSED.name == PROCESSED_PADRAO.name
                                                    else [])
    for p in protegidos:
        if _sobrepoe(a.modelos, p):
            sys.exit(f"--modelos {a.modelos}: coincide com os checkpoints da configuração base ({p}), fica dentro deles ou os "
                     "contém; use uma pasta própria")


# ----------------------------------------------------------------------------------------------------------------------
def resolver_alvos(pedidos: list[str], vocab: Vocab) -> list[str]:
    out: list[str] = []
    for p in pedidos:
        if p == "top20":
            linhas = sorted(ler_csv(SUBSISTEMAS_RECORTE), key=lambda r: -int(r["falhas"]))[:20]
            novos = [f"s{r['subsistema_id']}" for r in linhas]
        elif p == "todos":  # ordem de execução: global e top-20 primeiro
            novos = ["global"] + resolver_alvos(["top20"], vocab) + vocab.unidades
        else:
            novos = [p]
        for n in novos:
            if n != "global" and n not in vocab.unidades:
                sys.exit(f"alvo {n} não é unidade de tcc.painel")
            if n not in out:
                out.append(n)
    return out


def main() -> int:
    global _ESTADO
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--fase", choices=["ensaio", "completa"], required=True)
    ap.add_argument("--etapas", nargs="+", default=["preparar", "contar", "ajustar", "avaliar"])
    ap.add_argument("--alvos", nargs="+",
                    help="'global', unidades (s<id>, g<i>), 'top20' (20 subsistemas com mais falhas) ou 'todos' "
                         "(padrão da fase completa; global e top-20 primeiro); no ensaio, global top20")
    ap.add_argument("--refazer-alvos", action="store_true",
                    help="apaga a decisão e os checkpoints dos alvos pedidos e os refaz, mesmo prontos e homogêneos; "
                         "para retomar uma interrupção, rode depois o mesmo comando sem esta flag")
    ap.add_argument("--subcoortes", type=int, nargs="+", default=list(SUBCOORTES),
                    help="pontos da curva e subcoortes do boosting; a maior é a base (padrão: 1 2 5 10)")
    ap.add_argument("--sem-variante", dest="variante", action="store_false")
    ap.add_argument("--faixas-idade", type=float, nargs="+", default=[0, 5, 10, 15, 20],
                    help="cortes das faixas de idade do landmark e da calibração por faixa ("
                         "0–4, 5–9, 10–14, 15–19, 20+)")
    ap.add_argument("--componentes", choices=["todas", "recuo"], default="todas",
                    help="variáveis de componente: a forma larga inteira ou o recuo, só se ela não "
                         "couber na memória (6 estados da própria unidade + nº de unidades com falha e com aviso)")
    ap.add_argument("--refazer-cache", action="store_true",
                    help="apaga e refaz os baldes do cache cuja proveniência não bate com o código atual")
    ap.add_argument("--baldes-parada", type=int, nargs="+", default=[70],
                    help="baldes da validação interna usados na parada antecipada do boosting")
    ap.add_argument("--rodadas", type=int, default=1000)
    ap.add_argument("--parada", type=int, default=25)
    ap.add_argument("--bootstrap", type=int, default=1000)
    ap.add_argument("--semente", type=int, default=20261006)
    ap.add_argument("--grupo-alvos", type=int, default=10,
                    help="alvos por passada (validação interna, calibração e teste); 1 = um alvo por vez")
    ap.add_argument("--limite-variante-gib", type=float, default=40.0)
    ap.add_argument("--otimizador-float64", action="store_true",
                    help="logística e landmark (base e variante) ajustados com a matriz em float64 (padrão: float32, "
                         "como na configuração base; os valores da matriz dobram durante o ajuste)")
    ap.add_argument("--otimizador-tol", type=float, default=Otimizador().tol,
                    help="tolerância do gradiente do L-BFGS na logística e no landmark (padrão: 1e-4, a da configuração base)")
    ap.add_argument("--otimizador-max-iter", type=int, default=Otimizador().max_iter,
                    help="limite de iterações do L-BFGS na logística e no landmark (padrão: 500, o da configuração base)")
    ap.add_argument("--origem", choices=list(ORIGENS), default=PRINCIPAL.nome,
                    help="corte no tempo: os anos de treino, recalibração e teste (tcc.validacao.ORIGENS); "
                         "padrão: a principal, a da configuração base")
    ap.add_argument("--m-bonferroni", type=int,
                    help="fixa o m de Bonferroni dos alvos por unidade (padrão: contado nesta execução); "
                         "na sensibilidade à origem, 92, o da configuração base; o contado vai junto (m_bonferroni_contado)")
    ap.add_argument("--ranking", type=Path,
                    help="top-500 de 2006–2020 da QP1 (scripts/ranking_modelos.py); padrão: o da configuração base, "
                         "ou o da origem (reports/qp1_origens/<origem>/ranking_modelos/)")
    ap.add_argument("--ranking-2025", type=Path,
                    help="top-500 de 2006–2025: só define o estrato \"modelos novos\" do teste; padrão como --ranking")
    ap.add_argument("--grafias", type=Path, default=REPORTS / "grafias",
                    help="tabelas fechadas de grafia (scripts/tabela_de_grafias.py")
    ap.add_argument("--dados", type=Path, default=DADOS, help="raiz do MOT em Parquet (results/, items/), só leitura")
    ap.add_argument("--cache", type=Path, default=PROCESSED, help="onde fica o painel por balde (painel_ate<ano>/)")
    ap.add_argument("--modelos", type=Path,
                    help="checkpoints dos modelos (padrão: <cache>/modelos/painel_ate<ano>/; obrigatório com --saida "
                         "própria)")
    ap.add_argument("--saida", type=Path,
                    help="pasta de todas as saídas (padrão: reports/qp1_base, no ensaio reports/qp1_base/ensaio); "
                         "outra pasta exige --modelos próprio e não pode ficar dentro da configuração base")
    ap.add_argument("--excluir-modelos", type=Path,
                    help="CSV com colunas make e model (grafia unificada, a chave do top-500 de 2006–2020): pares que "
                         "saem do universo da QP1 em todo conjunto e no estrato \"modelos novos\" (filtro na leitura)")
    ap.add_argument("--so-tempo", action="store_true",
                    help="ensaio de tempo (fase completa): só ajusta logística e landmark e grava tempo, memória e a "
                         "parada do otimizador; sem checkpoints, validação interna, calibração nem teste")
    ap.add_argument("--variaveis-r2", action="store_true",
                    help="configuração final: o preparo grava as variáveis novas no cache e elas entram como preditoras "
                         "na logística, no landmark e no boosting; o uso médio de vida é winsorizado com percentis da base")
    ap.add_argument("--aviso-que-some", choices=list(FORMAS_AVISO_QUE_SOME), default="nenhum",
                    help="configuração final: 'variavel' = indicador de sumiço do aviso de t−1 para t; 'recomeco' = a "
                         "janela t−1, t−2 zera a partir do sumiço; exige o cache de --variaveis-r2")
    ap.add_argument("--interacao-idade-km", action="store_true",
                    help="configuração final: idade em spline × km na logística (não no landmark nem no boosting)")
    ap.add_argument("--grade-boosting", action="store_true",
                    help="configuração final: 6 configurações do XGBoost (profundidade 4, 6, 8 × taxa 0,05, "
                         "0,1) no alvo global, escolhida só na validação interna; vale para todos os alvos")
    ap.add_argument("--grade-margem", type=float,
                    help="com --grade-boosting (obrigatória, sem padrão): o limite inferior do IC de "
                         "Δskill sobre (8; 0,1) tem de passar dela (bootstrap de veículos, --bootstrap e --semente)")
    ap.add_argument("--grade-rodadas", type=int,
                    help="com --grade-boosting: teto de rodadas dos 6 ajustes da grade (padrão: o de --rodadas; "
                         "o valor de referência é 2000); não muda o teto dos alvos")
    ap.add_argument("--baldes-preparar", type=int, nargs="+", help="padrão: 0–79 no ensaio, 0–99 na completa")
    ap.add_argument("--grupo", type=int, default=5, help="baldes por consulta ao montar o painel")
    ap.add_argument("--threads", type=int, default=12)
    ap.add_argument("--memoria", default="20GB")
    a = ap.parse_args()
    t_inicio = time.time()
    configura_caminhos(a.dados, a.cache)
    configura_origem(ORIGENS[a.origem])
    if a.m_bonferroni is not None and a.m_bonferroni < 1:
        sys.exit("--m-bonferroni tem de ser >= 1")
    if _ORIGEM == PRINCIPAL:  # os padrões de sempre
        a.ranking = a.ranking or REPORTS / "ranking_modelos" / "top500_2006_2020.csv"
        a.ranking_2025 = a.ranking_2025 or REPORTS / "ranking_modelos" / "top500_2006_2025.csv"
    else:  # só na completa, com cache próprio e os rankings da própria origem
        if a.fase != "completa":
            sys.exit("--origem: só na fase completa")
        if _sobrepoe(a.cache, PROCESSED_PADRAO):
            sys.exit(f"--origem {a.origem}: exige --cache próprio, fora do cache da configuração base ({PROCESSED_PADRAO})")
        r_tr, r_fim = ranking_da_origem(_ORIGEM)
        a.ranking, a.ranking_2025 = a.ranking or r_tr, a.ranking_2025 or r_fim
        confere_ranking_da_origem(a.ranking, a.ranking_2025, _ORIGEM)
    insumos = Insumos(a.ranking, a.ranking_2025, a.grafias)
    ate = TREINO_ATE if a.fase == "ensaio" else 2025
    raiz = dir_cache(ate)
    saida = Path(a.saida) if a.saida else (REPORTS / "ensaio" if a.fase == "ensaio" else REPORTS)
    confere_isolamento(a, saida)
    if a.so_tempo and a.fase != "completa":
        sys.exit("--so-tempo: só na fase completa (lê só o treino do cache de 2006–2025; nada de validação nem teste)")
    if a.excluir_modelos:
        configura_exclusao(ler_exclusao(a.excluir_modelos, a.ranking, a.ranking_2025))
    configura_variaveis(Variaveis(a.variaveis_r2, a.aviso_que_some, a.interacao_idade_km))
    if a.grade_boosting and a.grade_margem is None:
        sys.exit("--grade-boosting exige --grade-margem (não há padrão)")
    if (a.grade_margem is not None or a.grade_rodadas is not None) and not a.grade_boosting:
        sys.exit("--grade-margem e --grade-rodadas só com --grade-boosting")
    if a.grade_boosting and not baldes_escolha_grade(a):
        sys.exit("--grade-boosting: nenhum balde da validação interna (70–79) fora de --baldes-parada")
    saida.mkdir(parents=True, exist_ok=True)
    for k in a.subcoortes:
        baldes_subcoorte(k)
    if a.grupo_alvos < 1:
        sys.exit("--grupo-alvos tem de ser >= 1")
    if a.fase == "completa" and max(a.subcoortes) != SUBCOORTE_BASE:
        sys.exit(f"fase completa: a base é a subcoorte de {SUBCOORTE_BASE} baldes")
    if a.alvos is None:
        a.alvos = ["todos"] if a.fase == "completa" else ["global", "top20"]
    baldes = a.baldes_preparar or (list(range(BALDES_CALIBRACAO.stop)) if a.fase == "ensaio" else list(range(100)))
    if a.fase == "ensaio" and (any(b in BALDES_TESTE for b in baldes) or "avaliar" in a.etapas):
        sys.exit("ensaio: nada de teste nem de calibração (avaliar só na fase completa)")

    # interromper e retomar: PARAR (parada calma), Ctrl+C e SIGTERM, estado.json, temporários de um processo morto
    configura_parada(saida / "PARAR")
    if _PARAR.exists():
        _PARAR.unlink()
        print(f"AVISO: {_PARAR} de uma execução anterior apagado", flush=True)
    limpa_temporarios(saida, excluir=() if a.fase == "ensaio" else ("ensaio",))
    comando = comando_de_retomada(sys.argv)
    _ESTADO = Estado(saida / "estado.json", comando)
    _ESTADO.grava(situacao="rodando", fase=a.fase)
    signal.signal(signal.SIGTERM, _sinal)
    if prov_inicial()["codigo_nao_commitado"] is not False:
        print("AVISO: código não commitado em src/ ou scripts/: nada que esta execução gravar (decisões, checkpoints) "
              "será reaproveitado ao retomar", flush=True)

    registro: dict = {"etapas": {}}
    resumo: dict = {"fase": a.fase, "subcoortes": a.subcoortes, "faixas_idade": a.faixas_idade,
                    "componentes": a.componentes, "componentes_nota": nota_componentes(a.componentes),
                    "insumos": insumos.descreve(), "margem_dskill": cmp.MARGEM, "grupo_alvos": a.grupo_alvos,
                    "otimizador": otimizador_de(a).config()}
    if origem_meta():  # só numa origem que não a principal
        resumo["origem"] = origem_meta()
    if a.so_tempo:  # as chaves novas só aparecem com as flags novas: sem elas, o resumo é o de antes
        resumo["so_tempo"] = {"candidatos": list(SO_TEMPO), "nota": "ensaio de tempo: só ajuste; nenhuma métrica, "
                              "nenhum checkpoint, nada de validação interna, calibração ou teste"}
    if _EXCLUSAO.ativa():
        resumo["exclusao_modelos"] = _EXCLUSAO.descreve()
    if not _VARIAVEIS.padrao():
        resumo["variaveis"] = {**_VARIAVEIS.config(), "numericas": list(_VARIAVEIS.numericas),
                               "km_winsorizadas": list(_VARIAVEIS.km_invalido)}
    modelos: dict[str, list[Modelo]] = {}
    escolhas: dict = {}
    resumo_cache = None
    situacao, codigo = "terminado", 0
    try:
        t0 = time.time()
        if "preparar" in a.etapas:
            preparar(baldes, ate, insumos, a.grupo, a.threads, a.memoria, registro, a.refazer_cache,
                     r2=_VARIAVEIS.precisa_cache_r2)
        registro["etapas"]["preparar"] = round(time.time() - t0, 1)
        # qualquer combinação de etapas; com as variáveis da configuração final, todo balde tem de ter as colunas delas
        resumo_cache = conferir_cache(raiz, insumos.sha256(), _VARIAVEIS.precisa_cache_r2)
        unidades = json.loads((raiz / "unidades.json").read_text())
        vocab = vocab_de(raiz, a.ranking, unidades, duckdb.connect())
        alvos = resolver_alvos(a.alvos, vocab)
        passo(None, "contar")
        t0 = time.time()
        cont = contar(raiz, vocab, max(a.subcoortes), a.threads, a.memoria, saida)
        registro["etapas"]["contar"] = round(time.time() - t0, 1)
        if a.m_bonferroni is not None:  # o m fixo (o da configuração base); o contado fica gravado
            cont["m_bonferroni_contado"], cont["m_bonferroni"] = cont["m_bonferroni"], a.m_bonferroni
            resumo["m_bonferroni_contado"] = cont["m_bonferroni_contado"]
        if _EXCLUSAO.ativa():  # o que a lista tirou, por recorte (contagens do cache inteiro, sem o filtro)
            resumo["exclusao_modelos"]["linhas_removidas"] = contar_exclusao(raiz, max(a.subcoortes), a.threads,
                                                                             a.memoria)
            grava_json(saida / "exclusao_modelos.json", resumo["exclusao_modelos"], indent=2)
        resumo.update({"alvos": alvos, "conjuntos_contados": cont["conjuntos_contados"],
                       "m_bonferroni": cont["m_bonferroni"], "marcas": {n: cont["marcas"][n] for n in alvos}})
        if "ajustar" in a.etapas:
            cache_prov = {"cache_commits": resumo_cache["commits_dos_baldes"],
                          "cache_baldes_no_cache": resumo_cache["baldes_no_cache"],
                          "insumos_sha256": resumo_cache["insumos_sha256"]}
            modelos, escolhas = rodar(a, raiz, saida, vocab, alvos, cont, insumos.sha256(), cache_prov, registro,
                                      resumo)
            if a.fase == "ensaio":
                alvos_a = resolver_alvos(["global", "top20"], vocab)
                alvos_b = [n for n in resolver_alvos(["todos"], vocab) if not cont["marcas"][n]["sem_modelo"]]
                resumo["extrapolacao"] = extrapolar(raiz, vocab, cont, modelos, registro, a, alvos_a, alvos_b)
    except Parada as e:
        situacao, codigo = f"parado pelo arquivo PARAR ({e})", SAIDA_PARADA
        _PARAR.unlink(missing_ok=True)
    except CodigoMudou as e:
        situacao, codigo = f"recusado: {e}; commite ou desfaça a mudança e rode de novo", SAIDA_CODIGO_MUDOU
    except (KeyboardInterrupt, *([duckdb.InterruptException] if hasattr(duckdb, "InterruptException") else [])) as e:
        sig = getattr(e, "signum", signal.SIGINT)
        situacao, codigo = f"interrompido ({signal.Signals(sig).name})", 128 + int(sig)
    except BaseException as e:
        _ESTADO.grava(situacao=f"erro: {type(e).__name__}: {e}")
        raise
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # a finalização é curta e atômica: não deixa o 2º Ctrl+C cortá-la
    uv_lock = ROOT / "uv.lock"
    resumo.update({"situacao": situacao, "escolha_k_boosting": escolhas, "registro": registro, "cache": resumo_cache,
                   "cache_usado": registro.get("cache_usado"),
                   "uv_lock_sha256": sha256(uv_lock) if uv_lock.exists() else None,
                   "segundos_total": round(time.time() - t_inicio, 1), "pico_rss_gib": pico_rss_gib(),
                   "nota": ("ensaio de execução: só anos até 2020 e validação interna; nenhuma métrica de calibração "
                            "ou de teste; nada aqui escolhe técnica") if a.fase == "ensaio" else
                           ("ensaio de tempo (--so-tempo): só o ajuste da logística e do landmark; nenhuma métrica"
                            if a.so_tempo else "execução do critério"),
                   "insumos_sha256": insumos.sha256(), **prov_inicial(),
                   "gerado_em": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())})
    # cada execução grava o seu resumo em execucoes/ (nenhuma apaga a anterior); a fase completa consolida as decisões
    # de todas as execuções em decisao.csv e resumo.json; o ensaio é uma execução só e grava também resumo.json
    carimbo = resumo["gerado_em"].replace(":", "").replace("+", "_")
    texto = json.dumps(resumo, indent=2, ensure_ascii=False, default=str)
    grava_atomico(saida / "execucoes" / f"resumo_{carimbo}.json", texto)
    log = raiz / "preparar_log.jsonl"
    if log.exists():  # o log do preparo vai junto, nas duas fases
        grava_atomico(saida / "preparar_log.jsonl", log.read_bytes())
    if a.fase == "ensaio":
        if codigo == 0:  # um ensaio interrompido não substitui o resumo do ensaio
            grava_atomico(saida / "resumo.json", texto)
    elif a.so_tempo:
        pass  # o ensaio de tempo não decide nada: fica só o resumo da execução (execucoes/) e so_tempo/
    else:
        cons = {**consolidar(saida), **({"exclusao_modelos": resumo["exclusao_modelos"]} if _EXCLUSAO.ativa() else {}),
                **({"origem": origem_meta()} if origem_meta() else {}), **prov_inicial(), "gerado_em": resumo["gerado_em"]}
        grava_json(saida / "resumo.json", cons, indent=2)
    _ESTADO.grava(situacao=situacao, codigo_de_saida=codigo, rodando=None)
    print(json.dumps({k: resumo[k] for k in ("situacao", "segundos_total", "pico_rss_gib")}, indent=1, ensure_ascii=False))
    if codigo:
        cab = {SAIDA_PARADA: "PARADA CALMA", SAIDA_CODIGO_MUDOU: "CÓDIGO MUDOU"}.get(codigo, "INTERROMPIDO")
        print(f"\n{cab}: {situacao}. O que já estava pronto ficou salvo (escrita atômica); o passo em andamento se "
              f"refaz.\nProgresso em {saida / 'estado.json'}. Para retomar:\n  {comando}", flush=True)
    return codigo


if __name__ == "__main__":
    sys.exit(main())
