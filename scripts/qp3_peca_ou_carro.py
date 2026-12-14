#!/usr/bin/env python3
"""
QP3: quando um modelo falha acima do esperado num subsistema, a culpa é da peça ou do carro?

A conta exige código commitado e as gerações de scripts/qp3_geracoes.py.

Etapas (cada uma pula o que já está pronto com a mesma configuração e código compatível):
  1. anexo    por grupo de 5 baldes, do MOT (data/interim/mot/results, só leitura; não lê os itens), com o mesmo
              `tcc.painel.sql_painel` do preparo do cache (atributos e primeiro uso do momento): por intervalo, `seq` e
              `dias`; por carro, se é da coorte vista desde o 1º MOT, se o 1º MOT é da árvore da Diretiva (desde 20/05/2018),
              o ano dele, os dias do primeiro uso até ele e o ano do primeiro uso (a geração). Ligado ao cache por
              `test_id_ini` e conferido linha a linha (ano que fecha, km e idade na abertura), como o anexo da QP2.
  2. agregar  por grupo de 5 baldes, sobre o cache da configuração final (painel e longo de `scripts/qp1_comparacao.py`) e o anexo:
              A = intervalos com km válido por (par, ano do primeiro uso, estrato); O = primeiras falhas e D = intervalos
              depois da primeira falha por (par, ano do primeiro uso, unidade, estrato). Todos os pares e todas as unidades do
              cache: nem a tabela de gerações nem a margem entram aqui, então mudar uma delas não refaz esta etapa nem a 1.
  3. células  N = A - D, r_c, E, O, R, X, a célula medida, os dois testes, Benjamini-Hochberg e o IC, em duas leituras: por
              geração (a célula é o par na mãe da geração do carro) e por modelo inteiro (a célula é o par).
  4. grupos   a tabela de classes, a resposta, as robustezes, o controle negativo e os descritivos.

Definições:
  - coorte desde o 1º MOT: primeiro uso >= 01/04/2003 e idade <= 3,5 anos no 1º NT observado (coorte desde o
    primeiro MOT). Universo: par make × model com grafias unificadas
    do top-500 de 2006-2025 que está no mapa de plataformas (dados_curados/plataformas/mapa_plataformas.csv), sem os 67 pares
    de vans (dados_curados/vans/excluir_modelos.csv). Baldes 0-79, nunca 80-99 (os carros do teste da QP1).
  - falha = item F ou P da unidade (`falhou_*` do cache; o alvo da QP1). Por (carro, unidade) o risco vai até a primeira
    falha. A cadeia do carro são os intervalos 1, 2, ... (`seq` do anexo) que estão no cache; "já falhou" se calcula nela
    inteira, antes de tirar os intervalos com km inválido.
  - intervalo zero: abre no primeiro uso (idade 0, km 0), fecha no 1º MOT; a falha é a do 1º MOT (`falhou_ini`
    do intervalo 1).
  - estrato: idade na abertura (anos completos) × km na abertura (faixas de 10 mil mi; 200 mil+) × ano que fecha × duração
    (até 15 meses; mais). Intervalo com km inválido na abertura (ausente, ou sentinela candidata, a regra da QP1,
    `tcc.candidatos.KM_INVALIDO`) sai de O e de E.
  - r_cs = primeiras falhas / intervalos em risco da unidade c no estrato s, com todos os pares do universo e todos os carros;
    E = soma de r_cs nos intervalos em risco da célula; O = primeiras falhas; R = soma O / soma E nas outras unidades da mesma
    célula; X = O / (E × R). Célula medida se E × R >= 20.
  - célula, leitura por geração: o par com geração vai, pelo ano do primeiro uso do carro, à mãe da
    geração (reports/qp3/geracoes/por_ano.csv); gerações do mesmo modelo na mesma mãe são uma célula só; o ano de mães
    diferentes ou fora das gerações sai; "sem nome" e o par sem geração ficam como células sem grupo ("inteiro").
    Leitura por modelo inteiro: a célula é o par; pertença única (o par com geração com uma só base nomeada) e múltipla (o par em
    todas as suas, dadas na tabela de gerações ou, sem ela, as do mapa de plataformas).
  - testes exatos de Poisson, O ~ Poisson(X × E × R) com R fixo: "acima" rejeita X <= 1 + δ (p = P(O >= o)); "não acima"
    rejeita X >= 1 + δ (p = P(O <= o)); cada família com Benjamini-Hochberg a 5 % nas células medidas da leitura, válido sob
    dependência positiva (Benjamini & Yekutieli 2001); o resto é "incerto". IC de X ao lado: Ulm (1990).
  - classe do grupo (plataforma P, unidade c), com os k >= 2 membros de P medidos em c: a tabela da QP3 (`classe_grupo`), com o
    número de marcas ao lado; resposta entre os grupos com excesso (`resposta`).
  - robustez que decide: o grupo da leitura por geração que muda de classe numa leitura por modelo inteiro
    (única ou múltipla) vira instável, sai da resposta e é listado (`robustez`). A robustez (b), por banda, não se aplica com a mãe
    vermelha e com geração (`--banda vermelha`, o padrão).
  - controle negativo: fração "peça" nas unidades sem ligação (SEM_LIGACAO) contra a das ligadas (LIGADAS),
    as ambíguas fora; com a primeira >= a segunda, a frase vira "a plataforma marca algo além da peça".
  - unidades: a resposta usa as que cruzam 2018; as que não cruzam vão num bloco à parte, só nos carros com
    1º MOT desde 20/05/2018 (R nas outras unidades do bloco), fora da resposta.
  Nível sub: não roda aqui; vem depois da mãe.

Descritivos, que não decidem nada:
  (i) abaixo do esperado ("peça que dura mais"): os mesmos testes contra 1/(1 + δ), BH à parte, a mesma
      tabela de classes, espelhada;
  (ii) exemplos por regra fixa: em cada classe, sem os instáveis, os 2 grupos de maior exposição mais 1 sorteado entre os
      demais com a semente --semente (padrão 20261006, a da QP1), rotulados como ilustração;
  (iii) a tabela de δ = 0,10 e 0,50; (iv) R = 1, quanto do "carro" é fragilidade geral do par;
  (v) a partição da variância de log X além do ruído, dentro e entre os grupos (`particao_variancia`).

Escolhas do código (a leitura mais literal onde nada mais é dito):
  1. r_c, E, O, R, X, as células e o BH usam os pares do universo com ou sem plataforma ("com todos os pares");
     só os grupos dependem da leitura e da pertença. O r_c usa também os carros que saem da leitura por
     geração (sobreposição, fora das gerações): ele é a taxa da frota, não do grupo.
  2. o cache só guarda nos baldes 0-79 o top-500 de 2006-2020 (os "modelos novos" só existem nos baldes do
     teste da QP1): os pares do universo fora dele ficam sem dado e são contados (`pares_do_universo_sem_linha_no_cache`).
  3. a cadeia para na primeira lacuna de `seq` (intervalo fora do cache: par do momento fora do top-500, idade nula); carro
     sem o intervalo 1 no cache sai; carro com um episódio só não tem intervalo no painel e fica sem intervalo zero. Cada
     intervalo conta no par do próprio intervalo (atributos do momento). Perto do fim do dado, o carro só tem intervalo se
     voltou cedo, o que depende do resultado do 1º MOT: o intervalo zero só entra em O e E se o 1º MOT está a 456 dias ou
     mais da última inspeção do grupo de baldes (`zero_observavel`); a falha nele segue contando para "já falhou".
  4. a coorte e o ano da geração usam o primeiro uso do momento (o da 1ª inspeção), para casar com a idade do cache, e não o
     reconciliado de outra fonte.
  5. idade em anos completos; "até 15 meses" = dias <= 456 (15 × 365,25 / 12); faixa de km = floor(km / 10.000), 20 = 200 mil+.
  6. intervalo zero: idade 0, km 0, ano que fecha = ano do 1º MOT, duração = dias do primeiro uso ao 1º MOT; nunca tem km
     inválido. Km inválido só pelo km da abertura, o único que entra no estrato.
  7. R usa as outras unidades analisadas da célula, inclusive as do controle; sem E nas outras, a célula não é medida. IC de
     95 % bilateral; nos testes, R entra como fixo.
  8. robustez: grupo que não se forma numa leitura por modelo inteiro (menos de 2 membros medidos) não "muda de classe": fica
     "sem conferência" e listado (--ausente-na-robustez estavel; "instavel" é a leitura conservadora).
  9. resposta: "predomina a peça" pede peça > 0 e "predomina o carro" pede carro > 0 (com peça = carro = 0, "os dois pesam");
     sem grupo com excesso, "nenhum grupo com excesso".
 10. controle negativo: não informativo (a frase não muda) se um dos lados não tem grupo com excesso ou se as duas frações são
     zero. As unidades do controle ficam na resposta (nada as tira).
 11. exemplos: exposição = soma de N dos membros medidos do grupo; desempate pela plataforma e pela unidade.
 12. a família do BH são todas as células medidas da leitura, inclusive as de par sem plataforma e as do controle.
 13. o intervalo zero tem o estrato de idade 0 e km 0, o mesmo de um intervalo comum que abre antes de 1 ano com menos de
     10 mil mi (regime anual): a leitura literal da regra do intervalo zero.

Guarda dos baldes: toda leitura do cache e do anexo passa por `arquivos_c`, e a do MOT por `confere_baldes`, que recusam balde
fora dos permitidos (0-79 na conta, 0-4 no ensaio) e qualquer um dos 80-99.

Ensaio (--ensaio): só os baldes 0-4, as etapas 1 e 2, e grava só tempo, memória e contagens (carros,
intervalos, linhas), mais a extrapolação para os 16 grupos; nenhum r, E, X, teste ou classe. As contagens A, O e D do ensaio
vão para <trabalho>/_ensaio e são apagadas no fim (a conta não reaproveita nada visto no ensaio); o anexo, que não
tem falha nenhuma, fica e serve à conta. Rodar o ensaio antes da conta; ele não precisa da tabela de gerações.

Saída de outra configuração: a conta recusa gravar numa --saida cuja resposta.json é de outra configuração (margem, mapa
ou gerações); cada configuração vai para a sua pasta.

Interromper e retomar: arquivo <saida>/PARAR (parada calma entre grupos de baldes, sai com 3), Ctrl+C (130), SIGTERM (143). O
anexo e as contagens de cada grupo ficam prontos quando o meta de cada um é gravado (por último); o mesmo comando retoma.

Custo [INFERÊNCIA], sem ensaio: o anexo lê os resultados do MOT de 5 baldes por vez, como o da QP2 (o preparo do cache, com os
itens, levou ~145 s e ~20 GiB por grupo de 5); a agregação lê o painel e o longo do cache por grupo. 16 grupos: ~30-50 min de
anexo e ~15-40 min de agregação; a etapa final soma ~16 tabelas pequenas, quatro vezes (duas leituras × principal e bloco),
mais a tabela de δ e a de R = 1. Total de 1 a 2 h numa noite, com pico perto de --memoria (padrão 16GB) mais ~2 GiB do Python;
nunca junto com a QP1. O ensaio mede isso.

Uso (ensaio, primeiro):
  uv run --extra boost python scripts/qp3_peca_ou_carro.py --ensaio
Uso (conta, depois de scripts/qp3_geracoes.py):
  uv run --extra boost python scripts/qp3_peca_ou_carro.py
Saída: --saida (padrão reports/qp3/peca_ou_carro/): universo.json, contagens.json, resposta.json, celulas_{geracao,modelo}.csv,
       grupos_geracao.csv, grupos_modelo_{unica,multipla}.csv, abaixo_geracao.csv, exemplos_geracao.csv, os mesmos com o
       prefixo bloco_2018_, execucoes/, estado.json; no --ensaio, só ensaio/execucoes/ e ensaio/estado.json. Anexo e
       contagens parciais em data/processed/qp3/ (--anexo, --trabalho).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shlex
import signal
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy.stats import chi2, poisson

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import qp1_comparacao as cq  # noqa: E402
from qp1_discriminacao import raiz_dados  # noqa: E402
from tcc.balanceamento import INICIO_POR_AMOSTRA, sql_inspecoes  # noqa: E402
from tcc.candidatos import KM_INVALIDO  # noqa: E402
from tcc.painel import INICIO_TAXONOMIA_DIRETIVA, sql_painel  # noqa: E402
from tcc.proveniencia import _git, metadados  # noqa: E402
from tcc.validacao import BALDES_TESTE, sql_balde  # noqa: E402
from qp3_geracoes import INTEIRO, SEM_NOME, chave as chave_plataforma  # noqa: E402

BALDES_C = range(0, 80)  # nunca 80-99: os carros do teste da QP1
BALDES_ENSAIO = range(0, 5)
PRIMEIRO_USO_MINIMO = "2003-04-01"  # início da coorte desde o primeiro MOT (escolha própria)
LIMITE_IDADE_1O_MOT = 3.5
KM_FAIXA = 10_000  # faixas de 10 mil mi
KM_FAIXA_TOPO = 20  # a faixa 20 junta 200 mil mi ou mais
DIAS_15_MESES = 456  # escolha do código: 15 × 365,25 / 12 = 456,6 dias
MINIMO_ER = 20.0  # célula medida se E × R >= 20 (escolha própria)
Q_BH = 0.05
NIVEL_IC = 0.95
DELTA = 0.25  # escolha própria
DELTAS_DESCRITIVOS = (0.10, 0.50)  # só descritivos
SEMENTE = 20261006  # a da QP1
ESTRATO = ("idade", "km_faixa", "ano_fim", "dur")
DEP_CACHE = ["src", "scripts/qp1_comparacao.py", "scripts/crosswalk_2018.py"]  # o código de que o cache depende
DEP_ANEXO = ["src", "scripts/qp3_peca_ou_carro.py"]
GERACOES = ROOT / "reports" / "qp3" / "geracoes"  # scripts/qp3_geracoes.py
VANS = "dados_curados/vans/excluir_modelos.csv"


def mapa_padrao(raiz: Path) -> Path:
    """O mapa par -> plataforma (o padrão de --mapa)."""
    return Path(raiz) / "dados_curados" / "plataformas" / "mapa_plataformas.csv"


PECA, CARRO, MISTO, INDETERMINADO, SEM_EXCESSO = ("peça", "carro", "misto", "indeterminado", "sem excesso")
COM_EXCESSO = (PECA, CARRO, MISTO, INDETERMINADO)
FRASES = {"negativo": "com a plataforma como aproximação, o MOT não separa peça de carro na maioria dos casos",
          "peca": "predomina a peça", "carro": "predomina o carro", "dois": "os dois pesam",
          "nenhum": "nenhum grupo com excesso", "controle": "a plataforma marca algo além da peça (marca, dono, uso)"}
LADOS = {"acima": ("acima", "nao_acima"), "abaixo": ("abaixo", "nao_abaixo")}
# chaves que o ensaio nunca grava: as exatas e os prefixos
SEM_METRICA_EXATAS = ("N", "O", "E", "R", "ER", "X")
SEM_METRICA_PREFIXOS = ("r_", "classe", "decisao", "p_", "ic_", "resposta", "frase", "celulas", "niveis", "grupos_")


# ----------------------------------------------------------------------------------------------------------------------
# guarda dos baldes: o que esta execução pode ler
# ----------------------------------------------------------------------------------------------------------------------
_PERMITIDOS: set[int] = set(BALDES_C)
LIDOS: set[int] = set()  # todo balde de que algum arquivo foi listado (ou o MOT filtrado) para leitura


def configura_baldes(ensaio: bool) -> None:
    """--ensaio: só os baldes 0-4; na conta, 0-79. Os 80-99 nunca."""
    global _PERMITIDOS
    _PERMITIDOS = set(BALDES_ENSAIO if ensaio else BALDES_C)
    LIDOS.clear()


def confere_baldes(baldes) -> list[int]:
    """Os `baldes`, depois de conferir que todos são permitidos (e anotar em LIDOS)."""
    baldes = sorted({int(b) for b in baldes})
    proibidos = [b for b in baldes if b in BALDES_TESTE or b not in _PERMITIDOS]
    if proibidos:
        raise RuntimeError(f"leitura recusada dos baldes {proibidos} (permitidos: {sorted(_PERMITIDOS)}; 80-99 nunca)")
    LIDOS.update(baldes)
    return baldes


def arquivos_c(raiz: Path, tipo: str, baldes) -> list[str]:
    """Os Parquet de `tipo` (painel, longo, anexo) dos `baldes`, depois da guarda."""
    baldes = confere_baldes(baldes)
    fs = [str(f) for b in baldes for f in sorted((Path(raiz) / tipo / f"balde={b}").glob("*.parquet"))]
    if not fs:
        raise RuntimeError(f"nenhum Parquet de {tipo} nos baldes {baldes} em {raiz}")
    return fs


def grupos_de_baldes(baldes, grupo: int) -> list[list[int]]:
    b = sorted(baldes)
    return [b[i:i + grupo] for i in range(0, len(b), grupo)]


def nome_grupo(g: list[int]) -> str:
    return f"grupo={g[0]:02d}-{g[-1]:02d}"


# ----------------------------------------------------------------------------------------------------------------------
# proveniência (o padrão de scripts/qp2_tempo_ou_uso.py)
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


def compativel(meta: dict, dependencias: list[str] = DEP_ANEXO) -> bool:
    """Um artefato gravado se reaproveita se o código que o gravou e o atual estão commitados e não mudaram onde importa."""
    return (prov().get("codigo_nao_commitado") is False and meta.get("codigo_nao_commitado") is False
            and sem_mudanca(meta.get("commit"), dependencias))


def sha_arquivo(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


# ----------------------------------------------------------------------------------------------------------------------
# cache da configuração final
# ----------------------------------------------------------------------------------------------------------------------
def confere_cache(raiz: Path, baldes, insumos_sha: str) -> dict[int, str]:
    """balde -> commit do cache, depois de conferir cada balde: código commitado, mesmos insumos e código de que o cache
    depende (DEP_CACHE) igual ao do HEAD. A QP3 não lê as colunas da configuração final, então não as exige."""
    out = {}
    for b in baldes:
        f = Path(raiz) / "meta" / f"balde={b}.json"
        if not f.exists():
            sys.exit(f"cache sem o balde {b}: {f}")
        m = json.loads(f.read_text())
        if m.get("codigo_nao_commitado") is not False or m.get("insumos_sha256") != insumos_sha:
            sys.exit(f"cache inválido no balde {b}: código não commitado ou insumos diferentes")
        if not sem_mudanca(m.get("commit"), DEP_CACHE):
            sys.exit(f"cache do balde {b}: o código de que ele depende mudou desde {str(m.get('commit'))[:7]}")
        out[b] = m["commit"]
    return out


# ----------------------------------------------------------------------------------------------------------------------
# 1 · anexo: seq, dias e a coorte desde o 1º MOT, do MOT, ligado ao cache por test_id_ini
# ----------------------------------------------------------------------------------------------------------------------
def sql_anexo(painel: str) -> str:
    """Por intervalo da saída de `sql_painel` (carro inteiro): seq e dias; repetidos no carro, a coorte desde o 1º MOT, se o
    1º MOT é da Diretiva, o ano dele, os dias do primeiro uso até ele (o intervalo zero) e se o intervalo zero é observável
    (1º MOT ao menos 15 meses antes da última inspeção do recorte: depois disso, o carro só tem intervalo no painel se voltou
    cedo, o que depende do resultado do 1º MOT); e as colunas da conferência."""
    return f"""
    WITH v AS (
        SELECT vehicle_id, arg_min(first_use_date, seq) AS uso1, arg_min(idade_ini, seq) AS idade1,
               arg_min(test_date_ini, seq) AS data1
        FROM {painel} GROUP BY vehicle_id),
         fim AS (SELECT max(test_date_fim) AS ultima FROM {painel})
    SELECT p.test_id_ini, p.seq::INT AS seq, p.dias::INT AS dias,
           coalesce(v.uso1 >= DATE '{PRIMEIRO_USO_MINIMO}' AND v.idade1 <= {LIMITE_IDADE_1O_MOT}, false) AS coorte,
           coalesce(v.data1 >= DATE '{INICIO_TAXONOMIA_DIRETIVA}', false) AS pos2018,
           year(v.data1)::INT AS ano_1o_mot, date_diff('day', v.uso1, v.data1)::INT AS dias_zero, year(v.uso1)::INT AS ano_uso,
           coalesce(date_diff('day', v.data1, fim.ultima) >= {DIAS_15_MESES}, false) AS zero_observavel,
           year(p.test_date_fim)::INT AS _ano_fim, p.test_mileage_ini AS _test_mileage_ini, p.idade_ini AS _idade_ini
    FROM {painel} p JOIN v USING (vehicle_id) CROSS JOIN fim"""


# conferência linha a linha do anexo contra o cache: coluna do cache -> coluna do anexo que tem de ser igual
CONFERE_LINHA = {"ano_fim": "_ano_fim", "test_mileage_ini": "_test_mileage_ini", "idade_ini": "_idade_ini"}


def sql_divergencias(ex: str) -> str:
    """Por balde: linhas e quantas divergem do cache em cada coluna de CONFERE_LINHA (nulo de um lado só diverge)."""
    cols = ", ".join(f"count(*) FILTER (WHERE c_{c} IS DISTINCT FROM {e}) AS d_{c}" for c, e in CONFERE_LINHA.items())
    return f"SELECT balde, count(*) AS n, {cols} FROM {ex} GROUP BY 1"


def anexo_valido(raiz_a: Path, b: int, commit_cache: str) -> tuple[bool, str]:
    f = Path(raiz_a) / "meta" / f"balde={b}.json"
    if not f.exists() or not (Path(raiz_a) / "anexo" / f"balde={b}").exists():
        return False, "ausente"
    m = json.loads(f.read_text())
    if m.get("codigo_nao_commitado") is not False:
        return False, "gravado com código não commitado"
    if m.get("cache_commit") != commit_cache:
        return False, "de outro cache"
    if m.get("divergencias") != 0:
        return False, "sem a conferência linha a linha contra o cache, ou com divergência"
    if not sem_mudanca(m.get("commit"), DEP_ANEXO):
        return False, f"código mudou desde {str(m.get('commit'))[:7]}"
    return True, "ok"


def preparar_anexo(dados: Path, cache: Path, raiz_a: Path, baldes, commits_cache: dict[int, str], grupo: int,
                   threads: int, memoria: str, registro: dict) -> None:
    """Grava o anexo dos baldes que faltam (ou cujo anexo não vale mais), de `grupo` em `grupo` baldes."""
    import shutil
    falta = [b for b in baldes if not anexo_valido(raiz_a, b, commits_cache[b])[0]]
    registro["anexo_feito"] = falta
    if not falta:
        return
    exige_commitado()
    for d in ("anexo", "meta"):
        (Path(raiz_a) / d).mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute(f"SET threads={threads}; SET memory_limit='{memoria}'; SET preserve_insertion_order=false; "
                f"SET temp_directory='{Path(raiz_a) / 'duckdb_tmp'}';")
    res = cq.lista(cq.particoes(Path(dados) / "results", range(2006, 2026)))
    for g in grupos_de_baldes(falta, grupo):
        cq.checa_parada(f"anexo, antes dos baldes {g}")
        g = confere_baldes(g)
        t0 = time.time()
        for b in g:  # o que sobrou de um preparo interrompido
            shutil.rmtree(Path(raiz_a) / "anexo" / f"balde={b}", ignore_errors=True)
            (Path(raiz_a) / "meta" / f"balde={b}.json").unlink(missing_ok=True)
        fonte = (f"(SELECT * FROM read_parquet({res}, hive_partitioning=true) "
                 f"WHERE {sql_balde('vehicle_id')} IN ({', '.join(map(str, g))}))")
        con.execute(f"CREATE OR REPLACE TABLE insp AS "
                    f"{sql_inspecoes(fonte, INICIO_POR_AMOSTRA['completo'], primeiro_uso='momento')}")
        con.execute(f"CREATE OR REPLACE TABLE painel AS {sql_painel('insp', atributos='momento')}")
        con.execute("DROP TABLE insp")
        pc = cq.lista(arquivos_c(cache, "painel", g))
        cc = ", ".join(f"{c} AS c_{c}" for c in CONFERE_LINHA)
        con.execute(f"""CREATE OR REPLACE TABLE ex AS
            SELECT e.*, c.* EXCLUDE (test_id_ini) FROM ({sql_anexo('painel')}) e
            JOIN (SELECT test_id_ini, balde, {cc} FROM read_parquet({pc}, hive_partitioning=true)) c
            USING (test_id_ini)""")
        con.execute("DROP TABLE painel")
        n_cache = dict(con.sql(f"SELECT balde, count(*) FROM read_parquet({pc}, hive_partitioning=true) "
                               "GROUP BY 1").fetchall())
        conf = {int(r[0]): {"n": int(r[1]), **{c: int(v) for c, v in zip(CONFERE_LINHA, r[2:])}}
                for r in con.sql(sql_divergencias("ex")).fetchall()}
        n_ex = {b: v["n"] for b, v in conf.items()}
        if any(n_cache.get(b, 0) != n_ex.get(b, 0) for b in g):
            sys.exit(f"anexo: linhas do cache sem anexo (cache {n_cache}, anexo {n_ex}); o painel mudou?")
        div = {b: {c: conf.get(b, {}).get(c, 0) for c in CONFERE_LINHA} for b in g}
        if any(sum(d.values()) for d in div.values()):
            sys.exit(f"anexo: diverge do cache linha a linha {div}; nada gravado (o painel mudou?)")
        fora = ", ".join(list(CONFERE_LINHA.values()) + [f"c_{c}" for c in CONFERE_LINHA])
        con.execute(f"COPY (SELECT * EXCLUDE ({fora}) FROM ex) TO '{Path(raiz_a) / 'anexo'}' "
                    "(FORMAT parquet, COMPRESSION zstd, PARTITION_BY (balde), OVERWRITE_OR_IGNORE)")
        con.execute("DROP TABLE ex")
        seg = round(time.time() - t0, 1)
        for b in g:  # o meta por último: marca o balde como pronto
            cq.grava_json(Path(raiz_a) / "meta" / f"balde={b}.json",
                          {"balde": b, "linhas": int(n_ex.get(b, 0)), "cache": str(cache), "cache_commit": commits_cache[b],
                           "divergencias": int(sum(div[b].values())), "divergencias_por_coluna": div[b],
                           "coorte": {"primeiro_uso_minimo": PRIMEIRO_USO_MINIMO, "limite_idade": LIMITE_IDADE_1O_MOT},
                           **prov_agora()})
        registro.setdefault("anexo", []).append({"baldes": g, "segundos": seg, "pico_rss_gib": cq.pico_rss_gib(),
                                                 "threads": threads, "memoria": memoria})
        print(f"anexo {g}: {seg} s", flush=True)
    con.close()


def confere_anexo(raiz_a: Path, baldes, commits_cache: dict[int, str]) -> dict[int, str]:
    out = {}
    for b in baldes:
        ok, motivo = anexo_valido(raiz_a, b, commits_cache[b])
        if not ok:
            sys.exit(f"anexo do balde {b}: {motivo} (rode sem --sem-preparar)")
        out[b] = json.loads((Path(raiz_a) / "meta" / f"balde={b}.json").read_text())["commit"]
    return out


# ----------------------------------------------------------------------------------------------------------------------
# 2 · agregar: as contagens A, O e D de um grupo de baldes
# ----------------------------------------------------------------------------------------------------------------------
def sql_cadeia(pc: str, an: str) -> str:
    """Os intervalos dos carros da coorte, com o estrato, só até a primeira lacuna de `seq` (o 1 tem de estar)."""
    return f"""
    SELECT p.vehicle_id, a.seq, p.test_id_ini, p.make, p.model,
           floor(p.idade_ini)::INT AS idade,
           CASE WHEN p.test_mileage_ini IS NULL OR {KM_INVALIDO['test_mileage_ini']} THEN NULL
                ELSE least(floor(p.test_mileage_ini / {KM_FAIXA}), {KM_FAIXA_TOPO})::INT END AS km_faixa,
           p.ano_fim::INT AS ano_fim, (a.dias > {DIAS_15_MESES})::INT AS dur,
           a.pos2018, a.ano_1o_mot, (a.dias_zero > {DIAS_15_MESES})::INT AS dur_zero, a.zero_observavel, a.ano_uso
    FROM read_parquet({pc}, hive_partitioning=true) p
    JOIN read_parquet({an}, hive_partitioning=true) a USING (test_id_ini)
    WHERE a.coorte AND NOT coalesce(p.novo, false)
    QUALIFY row_number() OVER (PARTITION BY p.vehicle_id ORDER BY a.seq) = a.seq"""


# j = 0 é o intervalo zero (fecha no 1º MOT); j = seq é o intervalo que abre no MOT j e fecha no seguinte. O zero não
# observável fica na cadeia (a falha no 1º MOT conta para "já falhou"), mas sai de O e de E, como o de km inválido.
SQL_INTERVALOS = """
    SELECT vehicle_id, 0 AS j, make, model, ano_uso, 0 AS idade, 0 AS km_faixa, ano_1o_mot AS ano_fim, dur_zero AS dur,
           zero_observavel AS valido, pos2018
    FROM cad WHERE seq = 1
    UNION ALL
    SELECT vehicle_id, seq AS j, make, model, ano_uso, idade, km_faixa, ano_fim, dur, km_faixa IS NOT NULL AS valido, pos2018
    FROM cad"""


def sql_primeira_falha(lo: str) -> str:
    """(carro, unidade, j da primeira falha) na cadeia inteira; a unidade que não cruza 2018 só nos carros com 1º MOT
    desde 20/05/2018 (`un` tem as unidades e se cruzam)."""
    return f"""
    WITH lc AS (SELECT l.test_id_ini, l.unidade, coalesce(l.falhou_ini, false) AS fi, coalesce(l.falhou_fim, false) AS ff
                FROM read_parquet({lo}, hive_partitioning=true) l SEMI JOIN cad USING (test_id_ini)
                WHERE coalesce(l.falhou_ini, false) OR coalesce(l.falhou_fim, false)),
         ev AS (SELECT c.vehicle_id, lc.unidade, 0 AS j FROM lc JOIN cad c USING (test_id_ini) JOIN un USING (unidade)
                WHERE c.seq = 1 AND lc.fi AND (un.cruza OR c.pos2018)
                UNION ALL
                SELECT c.vehicle_id, lc.unidade, c.seq AS j FROM lc JOIN cad c USING (test_id_ini) JOIN un USING (unidade)
                WHERE lc.ff AND (un.cruza OR c.pos2018))
    SELECT vehicle_id, unidade, min(j) AS f FROM ev GROUP BY 1, 2"""


SQL_A = f"""SELECT make, model, ano_uso, {", ".join(ESTRATO)}, count(*) AS n, count(*) FILTER (WHERE pos2018) AS n_pos2018
            FROM iv WHERE valido GROUP BY ALL"""
SQL_O = f"""SELECT i.make, i.model, i.ano_uso, p.unidade, {", ".join(f"i.{c}" for c in ESTRATO)}, count(*) AS o
            FROM prim p JOIN iv i ON i.vehicle_id = p.vehicle_id AND i.j = p.f WHERE i.valido GROUP BY ALL"""
SQL_D = f"""SELECT i.make, i.model, i.ano_uso, p.unidade, {", ".join(f"i.{c}" for c in ESTRATO)}, count(*) AS d
            FROM prim p JOIN iv i ON i.vehicle_id = p.vehicle_id AND i.j > p.f WHERE i.valido GROUP BY ALL"""


def config_parcial(unidades: dict[str, bool], commits_cache: dict[int, str], commits_anexo: dict[int, str]) -> dict:
    return cq.normaliza({"estrato": list(ESTRATO), "km_faixa": KM_FAIXA, "km_faixa_topo": KM_FAIXA_TOPO,
                         "dias_15_meses": DIAS_15_MESES, "coorte": [PRIMEIRO_USO_MINIMO, LIMITE_IDADE_1O_MOT],
                         "unidades": sorted(unidades.items()), "cache_commits": sorted(set(commits_cache.values())),
                         "anexo_commits": sorted(set(commits_anexo.values()))})


def parcial_valido(destino: Path, cfg: dict) -> bool:
    f = destino / "meta.json"
    if not f.exists() or not all((destino / f"{n}.parquet").exists() for n in "AOD"):
        return False
    m = json.loads(f.read_text())
    return m.get("configuracao") == cfg and compativel(m)


def agregar_grupo(con, cache: Path, anexo: Path, g: list[int], unidades: dict[str, bool], destino: Path,
                  cfg: dict) -> dict:
    """Grava A, O e D do grupo `g` em `destino` e devolve as contagens (o meta, gravado por último, marca o grupo pronto)."""
    t0 = time.time()
    pc = cq.lista(arquivos_c(cache, "painel", g))
    lo = cq.lista(arquivos_c(cache, "longo", g))
    an = cq.lista(arquivos_c(anexo, "anexo", g))
    destino.mkdir(parents=True, exist_ok=True)
    (destino / "meta.json").unlink(missing_ok=True)
    con.execute("CREATE OR REPLACE TEMP TABLE un (unidade VARCHAR, cruza BOOLEAN)")
    con.executemany("INSERT INTO un VALUES (?, ?)", sorted(unidades.items()))
    n_cache, n_ligadas, n_coorte, c_coorte = con.sql(f"""
        SELECT (SELECT count(*) FROM read_parquet({pc}, hive_partitioning=true)), count(*),
               count(*) FILTER (WHERE a.coorte), count(DISTINCT p.vehicle_id) FILTER (WHERE a.coorte)
        FROM read_parquet({pc}, hive_partitioning=true) p
        JOIN read_parquet({an}, hive_partitioning=true) a USING (test_id_ini)""").fetchone()
    if n_cache != n_ligadas:
        sys.exit(f"agregar {g}: {n_cache - n_ligadas} linha(s) do cache sem anexo; refaça o anexo")
    con.execute(f"CREATE OR REPLACE TEMP TABLE cad AS {sql_cadeia(pc, an)}")
    con.execute(f"CREATE OR REPLACE TEMP TABLE iv AS {SQL_INTERVALOS}")
    con.execute(f"CREATE OR REPLACE TEMP TABLE prim AS {sql_primeira_falha(lo)}")
    for nome, sql in (("A", SQL_A), ("O", SQL_O), ("D", SQL_D)):
        con.execute(f"COPY ({sql}) TO '{destino / f'{nome}.parquet'}' (FORMAT parquet, COMPRESSION zstd)")
    cad = con.sql("SELECT count(*), count(DISTINCT vehicle_id), count(*) FILTER (WHERE km_faixa IS NULL), "
                  "count(DISTINCT vehicle_id) FILTER (WHERE pos2018) FROM cad").fetchone()
    n_prim = con.sql("SELECT count(*) FROM prim").fetchone()[0]
    for t in ("cad", "iv", "prim"):
        con.execute(f"DROP TABLE {t}")
    cont = {"baldes": g, "linhas_cache": int(n_cache), "intervalos_coorte": int(n_coorte), "carros_coorte": int(c_coorte),
            "intervalos_na_cadeia": int(cad[0]), "carros_com_cadeia": int(cad[1]),
            "intervalos_cortados_por_lacuna": int(n_coorte - cad[0]), "carros_sem_o_intervalo_1": int(c_coorte - cad[1]),
            "intervalos_km_invalido": int(cad[2]), "intervalos_zero": int(cad[1]), "carros_1o_mot_desde_2018": int(cad[3]),
            "primeiras_falhas_carro_unidade": int(n_prim), "segundos": round(time.time() - t0, 1),
            "pico_rss_gib": cq.pico_rss_gib()}
    cq.grava_json(destino / "meta.json", {"configuracao": cfg, "contagens": cont, **prov_agora()}, indent=2)
    return cont


def agregar(cache: Path, anexo: Path, trabalho: Path, baldes, grupo: int, unidades: dict[str, bool], cfg: dict,
            threads: int, memoria: str, registro: dict) -> list[dict]:
    """Todos os grupos de baldes; pula o grupo pronto com a mesma configuração e código compatível."""
    out = []
    con = None
    for g in grupos_de_baldes(baldes, grupo):
        destino = Path(trabalho) / nome_grupo(g)
        if parcial_valido(destino, cfg):
            out.append(json.loads((destino / "meta.json").read_text())["contagens"])
            continue
        cq.checa_parada(f"agregar, antes dos baldes {g}")
        exige_commitado()
        if con is None:
            con = duckdb.connect()
            con.execute(f"SET threads={threads}; SET memory_limit='{memoria}'; SET preserve_insertion_order=false; "
                        f"SET temp_directory='{Path(trabalho) / 'duckdb_tmp'}';")
        c = agregar_grupo(con, cache, anexo, g, unidades, destino, cfg)
        registro.setdefault("agregar", []).append({k: c[k] for k in ("baldes", "segundos", "pico_rss_gib")})
        print(f"agregar {g}: {c['segundos']} s", flush=True)
        out.append(c)
    if con is not None:
        con.close()
    return out


def soma_contagens(conts: list[dict]) -> dict:
    chaves = [k for k in (conts[0] if conts else {}) if k not in ("baldes", "segundos", "pico_rss_gib")]
    return {k: int(sum(c[k] for c in conts)) for k in chaves}


# ----------------------------------------------------------------------------------------------------------------------
# 3 · células: N, O, E por (par, unidade), e a medida
# ----------------------------------------------------------------------------------------------------------------------
def sql_membro(t: str) -> str:
    """A tabela de contagens `t` com a coluna `membro`: "inteiro" para o par fora de `cur` (sem geração, ou a leitura por modelo
    inteiro, com `cur` vazio); para o par com geração, o membro de `ger` no ano do primeiro uso (a mãe da geração, "sem nome" ou
    "inteiro"); ano sem membro (sobreposição de mães diferentes, fora das gerações) fica nulo e sai."""
    return f"""SELECT x.*, CASE WHEN c.make IS NULL THEN '{INTEIRO}' ELSE nullif(g.membro, '') END AS membro,
                      CASE WHEN c.make IS NOT NULL THEN coalesce(g.motivo, 'ano fora da tabela') END AS motivo
               FROM {t} x LEFT JOIN cur c USING (make, model) LEFT JOIN ger g USING (make, model, ano_uso)"""


def sql_celulas_base(fa: str, fo: str, fd: str) -> str:
    """N, O e E por (par, membro, unidade), com r_c por estrato sobre todos os pares de `uni` e todos os carros (inclusive os que
    saem por não ter membro); `un` tem as unidades analisadas. N = A - D (A: n para quem cruza 2018, n_pos2018 para quem não
    cruza); E = soma de A × r - soma de D × r."""
    s = ", ".join(ESTRATO)
    j = " AND ".join(f"r.{c} = x.{c}" for c in ESTRATO)
    return f"""
    WITH a AS (SELECT make, model, ano_uso, {s}, sum(n) AS n, sum(n_pos2018) AS n_pos FROM read_parquet({fa})
               SEMI JOIN uni USING (make, model) GROUP BY ALL),
         o AS (SELECT make, model, ano_uso, unidade, {s}, sum(o) AS o FROM read_parquet({fo})
               SEMI JOIN uni USING (make, model) SEMI JOIN un USING (unidade) GROUP BY ALL),
         d AS (SELECT make, model, ano_uso, unidade, {s}, sum(d) AS d FROM read_parquet({fd})
               SEMI JOIN uni USING (make, model) SEMI JOIN un USING (unidade) GROUP BY ALL),
         a_s AS (SELECT {s}, sum(n) AS n, sum(n_pos) AS n_pos FROM a GROUP BY ALL),
         o_s AS (SELECT unidade, {s}, sum(o) AS o FROM o GROUP BY ALL),
         d_s AS (SELECT unidade, {s}, sum(d) AS d FROM d GROUP BY ALL),
         r AS (SELECT un.unidade, un.cruza, {", ".join(f"x.{c}" for c in ESTRATO)},
                      coalesce(oo.o, 0)::DOUBLE
                          / nullif((CASE WHEN un.cruza THEN x.n ELSE x.n_pos END) - coalesce(dd.d, 0), 0) AS r
               FROM a_s x CROSS JOIN un
               LEFT JOIN o_s oo ON oo.unidade = un.unidade AND {" AND ".join(f"oo.{c} = x.{c}" for c in ESTRATO)}
               LEFT JOIN d_s dd ON dd.unidade = un.unidade AND {" AND ".join(f"dd.{c} = x.{c}" for c in ESTRATO)}),
         am AS ({sql_membro("a")}), om AS ({sql_membro("o")}), dm AS ({sql_membro("d")}),
         t1 AS (SELECT x.make, x.model, x.membro, r.unidade, sum(CASE WHEN r.cruza THEN x.n ELSE x.n_pos END) AS na,
                       sum((CASE WHEN r.cruza THEN x.n ELSE x.n_pos END) * coalesce(r.r, 0)) AS ea
                FROM am x JOIN r ON {j} WHERE x.membro IS NOT NULL GROUP BY ALL),
         t2 AS (SELECT x.make, x.model, x.membro, x.unidade, sum(x.d) AS nd, sum(x.d * coalesce(r.r, 0)) AS ed
                FROM dm x JOIN r ON r.unidade = x.unidade AND {j} WHERE x.membro IS NOT NULL GROUP BY ALL),
         t3 AS (SELECT make, model, membro, unidade, sum(o) AS o FROM om WHERE membro IS NOT NULL GROUP BY ALL)
    SELECT t1.make, t1.model, t1.membro, t1.unidade, (t1.na - coalesce(t2.nd, 0))::BIGINT AS N,
           coalesce(t3.o, 0)::BIGINT AS O, (t1.ea - coalesce(t2.ed, 0))::DOUBLE AS E
    FROM t1 LEFT JOIN t2 USING (make, model, membro, unidade) LEFT JOIN t3 USING (make, model, membro, unidade)
    WHERE t1.na - coalesce(t2.nd, 0) > 0  -- célula sem exposição (no bloco de 2018: membro sem carro de 1º MOT desde 2018)
    ORDER BY 1, 2, 3, 4"""


def celulas_base(trabalho: Path, grupos: list[list[int]], universo: set[tuple[str, str]], unidades: dict[str, bool],
                 threads: int, memoria: str, geracao: pd.DataFrame | None = None) -> pd.DataFrame:
    """N, O, E por (par do universo, membro, unidade analisada), da soma das contagens de todos os grupos. `geracao` (colunas
    make, model, ano_uso, membro; a saída por_ano.csv de scripts/qp3_geracoes.py) dá a leitura por geração; sem ela, a do
    modelo inteiro (membro "inteiro" em todo par). attrs: os pares com linha e os intervalos que saem por não ter membro."""
    pastas = [Path(trabalho) / nome_grupo(g) for g in grupos]
    con = duckdb.connect()
    con.execute(f"SET threads={threads}; SET memory_limit='{memoria}'; SET preserve_insertion_order=false;")
    con.execute("CREATE TEMP TABLE uni (make VARCHAR, model VARCHAR)")
    con.executemany("INSERT INTO uni VALUES (?, ?)", sorted(universo))
    con.execute("CREATE TEMP TABLE un (unidade VARCHAR, cruza BOOLEAN)")
    con.executemany("INSERT INTO un VALUES (?, ?)", sorted(unidades.items()))
    ger = (geracao if geracao is not None else pd.DataFrame(columns=["make", "model", "ano_uso", "membro", "motivo"]))
    if "motivo" not in ger:
        ger = ger.assign(motivo="")
    ger = ger[["make", "model", "ano_uso", "membro", "motivo"]].astype({"ano_uso": "int64"}).fillna({"membro": "", "motivo": ""})
    con.execute("CREATE TEMP TABLE ger (make VARCHAR, model VARCHAR, ano_uso INTEGER, membro VARCHAR, motivo VARCHAR)")
    con.execute("CREATE TEMP TABLE cur (make VARCHAR, model VARCHAR)")
    if len(ger):
        con.executemany("INSERT INTO ger VALUES (?, ?, ?, ?, ?)", ger.itertuples(index=False, name=None))
        con.executemany("INSERT INTO cur VALUES (?, ?)", sorted(set(zip(ger["make"], ger["model"]))))
    fa, fo, fd = (cq.lista([str(p / f"{n}.parquet") for p in pastas]) for n in "AOD")
    df = con.sql(sql_celulas_base(fa, fo, fd)).df()
    pares_com_linha = {tuple(r) for r in con.sql(f"SELECT DISTINCT make, model FROM read_parquet({fa})").fetchall()}
    saem = con.sql(f"""SELECT motivo, sum(n)::BIGINT, count(DISTINCT (make, model)) FROM ({sql_membro(
        f"(SELECT * FROM read_parquet({fa}) SEMI JOIN uni USING (make, model))")}) WHERE membro IS NULL GROUP BY 1 ORDER BY 1""")
    df.attrs["intervalos_sem_membro"] = {str(m): {"intervalos": int(n), "pares": int(k)} for m, n, k in saem.fetchall()}
    con.close()
    df.attrs["pares_com_linha"] = pares_com_linha
    return df


def benjamini_hochberg(p, q: float = Q_BH) -> np.ndarray:
    """Rejeições de Benjamini & Hochberg (1995) a `q`: o maior k com p_(k) <= k q / m, e todos os p até ele."""
    p = np.asarray(p, dtype=float)
    rej = np.zeros(len(p), dtype=bool)
    if len(p) == 0:
        return rej
    ordem = np.argsort(p, kind="mergesort")
    ok = p[ordem] <= q * np.arange(1, len(p) + 1) / len(p)
    if ok.any():
        rej[ordem[:np.flatnonzero(ok).max() + 1]] = True
    return rej


def ic_ulm(o, er, nivel: float = NIVEL_IC) -> tuple[np.ndarray, np.ndarray]:
    """IC exato de X = O / (E × R) pela relação Poisson-qui-quadrado (Ulm 1990)."""
    o, er = np.asarray(o, dtype=float), np.asarray(er, dtype=float)
    a = (1 - nivel) / 2
    lo = np.where(o > 0, chi2.ppf(a, 2 * np.maximum(o, 1)) / 2, 0.0)
    hi = chi2.ppf(1 - a, 2 * (o + 1)) / 2
    with np.errstate(divide="ignore", invalid="ignore"):
        return lo / er, hi / er


def p_ao_menos(o, mu) -> np.ndarray:
    """P(O >= o) com O ~ Poisson(mu)."""
    return poisson.sf(np.asarray(o) - 1, mu)


def p_no_maximo(o, mu) -> np.ndarray:
    """P(O <= o) com O ~ Poisson(mu)."""
    return poisson.cdf(np.asarray(o), mu)


def medir(base: pd.DataFrame, delta: float, r_um: bool = False) -> pd.DataFrame:
    """R (outras unidades da mesma célula de par e membro), X, a célula medida, os testes contra 1 + δ e contra 1/(1 + δ), BH
    (Benjamini & Hochberg 1995; vale sob dependência positiva, Benjamini & Yekutieli 2001, 10.1214/aos/1013699998) e o IC.
    `r_um`: R = 1 (descritivo da QP3: quanto do "carro" é fragilidade geral do par)."""
    df = base.copy()
    if "membro" not in df:
        df["membro"] = INTEIRO
    par = ["make", "model", "membro"]
    tot = df.groupby(par)[["O", "E"]].transform("sum")
    num, den = (tot["O"] - df["O"]).astype(float), (tot["E"] - df["E"]).astype(float)
    df["R"] = np.where(den > 1e-12, num / den.where(den > 1e-12, 1.0), np.nan)
    if r_um:
        df["R"] = 1.0
    df["ER"] = df["E"] * df["R"]
    with np.errstate(divide="ignore", invalid="ignore"):
        df["X"] = np.where(df["ER"] > 0, df["O"] / df["ER"], np.nan)
    df["medida"] = (df["ER"] >= MINIMO_ER).fillna(False).astype(bool)
    df["ic_inf"], df["ic_sup"] = ic_ulm(df["O"], df["ER"])
    m = df["medida"].to_numpy()
    o, er = df["O"].to_numpy(), df["ER"].to_numpy()
    for lado, limiar in (("acima", 1 + delta), ("abaixo", 1 / (1 + delta))):
        pos, neg = LADOS[lado]
        mu = np.where(m, limiar * np.nan_to_num(er), 1.0)
        # acima: rejeita X <= 1 + δ (O grande); abaixo: rejeita X >= 1/(1 + δ) (O pequeno); "não" é o lado oposto
        p_pos = p_ao_menos(o, mu) if lado == "acima" else p_no_maximo(o, mu)
        p_neg = p_no_maximo(o, mu) if lado == "acima" else p_ao_menos(o, mu)
        df[f"p_{pos}"] = np.where(m, p_pos, np.nan)
        df[f"p_{neg}"] = np.where(m, p_neg, np.nan)
        rp, rn = np.zeros(len(df), bool), np.zeros(len(df), bool)
        rp[m], rn[m] = benjamini_hochberg(p_pos[m]), benjamini_hochberg(p_neg[m])
        dec = np.where(rp, pos, np.where(rn, neg, "incerto")).astype(object)
        dec[~m] = None
        df["decisao" if lado == "acima" else "decisao_abaixo"] = dec
    df.attrs["delta"] = delta
    return df


def resumo_celulas(cel: pd.DataFrame, geracao: bool = False) -> dict:
    """Contagens da medida e a conferência da padronização indireta (soma de E = soma de O em cada unidade, no modelo inteiro;
    na leitura por geração a diferença é a parcela dos carros que saíram, que entram no r_c e não nas células)."""
    pu = cel.groupby("unidade")[["O", "E"]].sum()
    dif = (pu["E"] - pu["O"]).abs() / pu["O"].clip(lower=1)
    m = cel[cel["medida"]]
    pares = cel[["make", "model"]].drop_duplicates()
    return {"celulas": int(len(cel)), "celulas_medidas": int(len(m)), "pares": int(len(pares)),
            "membros": {str(k): int(v) for k, v in Counter(
                "inteiro" if x == INTEIRO else "sem nome" if x == SEM_NOME else "mae" for x in
                cel[["make", "model", "membro"]].drop_duplicates()["membro"]).items()},
            "unidades": int(cel["unidade"].nunique()),
            "decisao": {str(k): int(v) for k, v in m["decisao"].value_counts().items()},
            "decisao_abaixo": {str(k): int(v) for k, v in m["decisao_abaixo"].value_counts().items()},
            "conferencia_soma_E_igual_soma_O": {"maior_diferenca_relativa": float(dif.max()) if len(dif) else 0.0,
                                                "nota": ("leitura por geração: a diferença é a parcela dos carros que "
                                                         "saíram (sobreposição, fora das gerações), que entram no r_c e não "
                                                         "nas células" if geracao else
                                                         "padronização indireta com r de todos os pares: por unidade, "
                                                         "soma de E = soma de O")}}


# ----------------------------------------------------------------------------------------------------------------------
# mapa par -> plataforma (a leitura do mapa de plataformas) e lista do controle negativo
# ----------------------------------------------------------------------------------------------------------------------
@dataclass
class Mapa:
    universo: set[tuple[str, str]]
    mae: dict[tuple[str, str], set[str]]
    sub: dict[tuple[str, str], set[str]]
    id_mae_unica: set[tuple[str, str]]  # título idêntico ("identidade") + mãe única na época (banda amarela)
    faixa: dict[tuple[str, str], str]  # 1-100 ou 101-500, o estrato da banda (pela melhor posição dos pares brutos)
    resumo: dict


def separar(s: str) -> set[str]:
    return {x.strip() for x in (s or "").split("|") if x.strip()}


def ler_mapa(mapa: Path, grafias: Path, ranking_2025: Path, vans: Path) -> Mapa:
    """O universo e as plataformas da época de cada par unificado.

    Colunas lidas do mapa (as do mapa de plataformas): make, model, inspecoes, tipo_de_match, c_mae_amb, w_mae, maes_wikipedia_era,
    maes_dbpedia, subs_estritas_era. Mãe: a da Wikipédia na época; a da DBpedia só se a Wikipédia não deu nenhuma."""
    mk = {r["make"]: r["make_final"] for r in cq.ler_csv(Path(grafias) / "make.csv")}
    mm = {(r["make"], r["model"]): (r["make_final"], r["model_final"]) for r in cq.ler_csv(Path(grafias) / "make_model.csv")}
    lv = cq.ler_csv(vans)
    pares_vans = {(r["make"].upper(), r["model"].upper()) for r in lv}
    mae: dict = defaultdict(set)
    sub: dict = defaultdict(set)
    em_b: dict = defaultdict(lambda: True)  # todo par bruto que colapsa no final é "identidade" com uma só mãe na época
    brutos: dict = defaultdict(int)
    posicao: dict = {}
    for r in cq.ler_csv(mapa):
        bruto = (r["make"].strip().upper(), r["model"].strip().upper())
        final = mm.get(bruto) or (mk.get(bruto[0], bruto[0]), bruto[1])
        final = (final[0].upper(), final[1].upper())
        brutos[final] += 1
        posicao[final] = min(posicao.get(final, 10**9), int(r["posicao"]))
        if int(r["c_mae_amb"] or 0) > 0:
            mae[final] |= separar(r["maes_wikipedia_era"] if int(r["w_mae"] or 0) > 0 else r["maes_dbpedia"])
        sub[final] |= separar(r["subs_estritas_era"])
        em_b[final] = em_b[final] and r["tipo_de_match"] == "identidade" and int(r["c_mae_amb"] or 0) == 1
    ranking = {(r["make"].upper(), r["model"].upper()) for r in cq.ler_csv(ranking_2025)}
    universo = {p for p in brutos if p in ranking and p not in pares_vans}
    b = {p for p in universo if em_b[p] and len(mae.get(p, ())) == 1}
    resumo = {"mapa": {"arquivo": str(mapa), "sha256": sha_arquivo(mapa)},
              "vans": {"arquivo": str(vans), "sha256": sha_arquivo(vans), "pares_na_lista": len(pares_vans)},
              "pares_no_mapa": int(sum(brutos.values())), "pares_apos_unificar_grafias": len(brutos),
              "pares_no_ranking_2006_2025": len(set(brutos) & ranking), "vans_removidas": len((set(brutos) & ranking)
                                                                                                 - universo),
              "universo_pares": len(universo), "pares_com_mae": sum(1 for p in universo if mae.get(p)),
              "pares_com_sub": sum(1 for p in universo if sub.get(p)), "identidade_e_mae_unica_pares": len(b),
              "pares_por_faixa": dict(Counter(faixa_banda(posicao[p]) for p in universo))}
    return Mapa(universo, {p: set(mae.get(p, ())) for p in universo}, {p: set(sub.get(p, ())) for p in universo}, b,
                {p: faixa_banda(posicao[p]) for p in universo}, resumo)


FAIXAS_BANDA = ("1-100", "101-500")
BANDAS = ("amarela", "verde", "vermelha")


def faixa_banda(posicao: int) -> str:
    """O estrato do modelo pela posição no ranking de inspeções (`faixa`)."""
    return "1-100" if posicao <= 100 else "101-500"


def ler_bandas(texto: str) -> dict[str, str]:
    """--banda: uma banda para as duas faixas ("amarela") ou uma por faixa ("1-100=verde,101-500=amarela")."""
    if "=" not in texto:
        if texto not in BANDAS:
            raise ValueError(f"banda desconhecida: {texto!r} (use {BANDAS} ou 1-100=...,101-500=...)")
        return {f: texto for f in FAIXAS_BANDA}
    out = dict(x.split("=", 1) for x in texto.split(","))
    if set(out) != set(FAIXAS_BANDA) or not set(out.values()) <= set(BANDAS):
        raise ValueError(f"--banda {texto!r}: precisa das duas faixas {FAIXAS_BANDA}, cada uma com uma de {BANDAS}")
    return out


def subconjunto_b(mapa: Mapa, bandas: dict[str, str]) -> tuple[set | None, bool]:
    """(pares da robustez (b), se ela decide). Banda amarela da mãe: a QP3 se repete no subconjunto que ela fixa
    (título idêntico + mãe única) no estrato amarelo; os estratos verde e vermelho (este já com o mapa curado) entram
    inteiros. Sem estrato amarelo, a (b) não decide: na verde ela só se lista; tudo vermelho, não se aplica."""
    amarelas = {f for f, b in bandas.items() if b == "amarela"}
    if amarelas:
        return {p for p in mapa.universo if mapa.faixa[p] not in amarelas or p in mapa.id_mae_unica}, True
    if all(b == "vermelha" for b in bandas.values()):
        return None, False
    return set(mapa.id_mae_unica), False


# controle negativo: listas fixadas antes da conta, entre as unidades que cruzam 2018; as demais ficam fora
SEM_LIGACAO = ("s20233", "s20231", "s20001", "s20208", "s20157", "s20324")
LIGADAS = ("g0", "s20444", "s20446", "s20107", "s20112", "s20126", "s20133", "g3", "s20224", "s20268", "s20274", "g4",
           "s20307", "s20315", "s20316", "s20327", "s20341")


def pertenca_geracao(cel: pd.DataFrame) -> dict[tuple, set[str]]:
    """Leitura por geração: a célula (par, membro) pertence à mãe que é o seu membro; "inteiro" e "sem nome" não formam grupo."""
    chaves = cel[["make", "model", "membro"]].drop_duplicates().itertuples(index=False, name=None)
    return {k: {k[2]} for k in chaves if k[2] not in (INTEIRO, SEM_NOME)}


def pertenca_modelo(mapa: Mapa, curada: dict[tuple, set[str]]) -> dict[tuple, set[str]]:
    """Leitura por modelo inteiro (a robustez): o conjunto curado (com "sem nome" como base distinta)
    para os 189 pares com geração; o mapa de plataformas para os outros. Nomes pela mesma normalização das gerações."""
    out = {}
    for p in mapa.universo:
        s = curada.get(p)
        out[(p[0], p[1], INTEIRO)] = set(s) if s is not None else {chave_plataforma(x) for x in mapa.mae.get(p, ())}
    return out


# ----------------------------------------------------------------------------------------------------------------------
# 4 · grupos, classes e resposta (puras)
# ----------------------------------------------------------------------------------------------------------------------
def membros(pertenca: dict[tuple, set[str]], regra: str, so: set | None = None) -> dict[str, set[tuple]]:
    """plataforma -> células. "unica": só a célula com exatamente uma base, que não seja "sem nome";
    "multipla": a célula em todas as suas plataformas nomeadas."""
    out: dict[str, set] = defaultdict(set)
    for p, s in pertenca.items():
        s = set(s) - {SEM_NOME} if regra == "multipla" else set(s)
        if (so is not None and p not in so) or not s or (regra == "unica" and (len(s) != 1 or SEM_NOME in s)):
            continue
        for plat in s:
            out[plat].add(p)
    return dict(out)


def classe_grupo(n_pos: int, n_neg: int, k: int) -> str:
    """A tabela de classes da QP3, com n_pos pares "acima" e n_neg "não acima" entre os k medidos."""
    if n_pos == 0:
        return SEM_EXCESSO
    if n_pos >= 2 and 2 * n_pos >= k and n_neg == 0:
        return PECA
    if n_pos == 1 and n_neg >= 1:
        return CARRO
    if n_pos >= 2 and n_neg >= 1:
        return MISTO
    return INDETERMINADO


def chave_par(p: tuple) -> str:
    return f"{p[0]}|{p[1]}"


def classificar(memb: dict[str, set], dec: dict[tuple, str], unidades, exposicao: dict, lado: str = "acima") -> list[dict]:
    """Uma linha por grupo (plataforma, unidade) com k >= 2 células medidas, com o número de marcas ao lado.
    `dec[(célula, unidade)]` só nas células medidas; a célula é (make, model, membro)."""
    pos, neg = LADOS[lado]
    out = []
    for plat in sorted(memb):
        for u in sorted(unidades):
            med = sorted(p for p in memb[plat] if (p, u) in dec)
            if len(med) < 2:
                continue
            ds = [dec[(p, u)] for p in med]
            n_pos, n_neg = ds.count(pos), ds.count(neg)
            classe = classe_grupo(n_pos, n_neg, len(med))
            out.append({"plataforma": plat, "unidade": u, "k": len(med), "n_marcas": len({p[0] for p in med}),
                        "membros": ";".join(chave_par(p) for p in med), f"n_{pos}": n_pos, f"n_{neg}": n_neg,
                        "n_incerto": len(med) - n_pos - n_neg, "classe_base": classe, "classe": classe,
                        f"par_{pos}": chave_par(next(p for p in med if dec[(p, u)] == pos)) if classe == CARRO else "",
                        "exposicao": int(sum(exposicao.get((p, u), 0) for p in med))})
    return out


def robustez(principal: list[dict], alternativas: dict[str, list[dict] | None], decidem=None,
             ausente: str = "estavel") -> list[dict]:
    """Junta a classe de cada grupo nas configurações alternativas. Instável = a classe muda numa das que decidem (`decidem`;
    padrão, todas). Grupo que não se forma numa delas fica "sem conferência" ali: com `ausente="estavel"` (a leitura literal de
    "muda de classe") não vira instável; com "instavel", vira. A que não decide só se
    lista; a que é None "não se aplica"."""
    decidem = set(alternativas) if decidem is None else set(decidem)
    idx = {k: {(g["plataforma"], g["unidade"]): g for g in v} for k, v in alternativas.items() if v is not None}
    out = []
    for g in principal:
        g = dict(g)
        troca = []
        for k in sorted(alternativas):
            ga = idx.get(k, {}).get((g["plataforma"], g["unidade"])) if k in idx else None
            g[f"classe_{k}"] = ga["classe_base"] if ga else ("não se aplica" if k not in idx else "sem conferência")
            if k in decidem and ga is not None and ga["classe_base"] != g["classe_base"]:
                troca.append(f"{k}: {ga['classe_base']}")
            elif k in decidem and k in idx and ga is None and ausente == "instavel":
                troca.append(f"{k}: sem conferência")
        g["instavel"] = bool(troca)
        g["motivo_instavel"] = "; ".join(troca)
        out.append(g)
    return out


def contagem(grupos: list[dict]) -> dict:
    """Classes dos grupos estáveis com excesso, mais o total e os instáveis."""
    est = [g for g in grupos if not g.get("instavel") and g["classe"] in COM_EXCESSO]
    c = Counter(g["classe"] for g in est)
    return {**{k: int(c.get(k, 0)) for k in COM_EXCESSO}, "com_excesso": len(est),
            "sem_excesso": sum(1 for g in grupos if not g.get("instavel") and g["classe"] == SEM_EXCESSO),
            "instaveis": sum(1 for g in grupos if g.get("instavel"))}


def frase(c: dict) -> str:
    """A regra da resposta da QP3, sobre a contagem dos grupos estáveis com excesso."""
    n = c["com_excesso"]
    if n == 0:
        return FRASES["nenhum"]
    if c[INDETERMINADO] / n >= 0.5:
        return FRASES["negativo"]
    if c[PECA] >= 2 * c[CARRO] and c[PECA] > 0:
        return FRASES["peca"]
    if c[CARRO] >= 2 * c[PECA] and c[CARRO] > 0:
        return FRASES["carro"]
    return FRASES["dois"]


def resposta(grupos: list[dict]) -> dict:
    """Contagem, frase e quantos grupos "peça" estáveis são de uma marca só (peça e marca não se separam)."""
    c = contagem(grupos)
    uma = sum(1 for g in grupos if not g.get("instavel") and g["classe"] == PECA and g["n_marcas"] == 1)
    return {"contagem": c, "frase": frase(c), "peca_de_uma_marca": uma}


def controle_negativo(grupos: list[dict], sem_ligacao=None, ligadas=None) -> dict:
    """Fração "peça" entre os grupos estáveis com excesso das unidades sem ligação com a plataforma e das ligadas
    (Lipsitch, Tchetgen Tchetgen & Cohen 2010); as ambíguas ficam fora. Não informativo (a frase não muda) se um lado não tem grupo com excesso ou se as duas frações são zero (escolha do código)."""
    sem_ligacao = SEM_LIGACAO if sem_ligacao is None else sem_ligacao
    ligadas = LIGADAS if ligadas is None else ligadas
    lados = {"sem_ligacao": [g for g in grupos if g["unidade"] in set(sem_ligacao)],
             "ligadas": [g for g in grupos if g["unidade"] in set(ligadas)]}
    out: dict = {"sem_ligacao_unidades": list(sem_ligacao), "ligadas_unidades": list(ligadas)}
    for k, gs in lados.items():
        c = contagem(gs)
        out[k] = {"com_excesso": c["com_excesso"], "peca": c[PECA],
                  "fracao_peca": c[PECA] / c["com_excesso"] if c["com_excesso"] else None}
    fc, fl = out["sem_ligacao"]["fracao_peca"], out["ligadas"]["fracao_peca"]
    out["informativo"] = fc is not None and fl is not None and not (fc == 0 and fl == 0)
    out["muda_a_frase"] = bool(out["informativo"] and fc >= fl)
    out["regra"] = "fração 'peça' nas sem ligação >= a das ligadas troca a frase; as ambíguas ficam fora"
    return out


ORDEM_EXEMPLOS = (PECA, CARRO, MISTO, INDETERMINADO)


def exemplos(grupos: list[dict], semente: int = SEMENTE) -> list[dict]:
    """Regra fixa: em cada classe, sem os instáveis, os 2 grupos de maior exposição mais 1 sorteado entre os demais."""
    out = []
    for i, classe in enumerate(ORDEM_EXEMPLOS):
        gs = sorted((g for g in grupos if not g.get("instavel") and g["classe"] == classe),
                    key=lambda g: (-g["exposicao"], g["plataforma"], g["unidade"]))
        escolha = [(g, f"maior_{n + 1}") for n, g in enumerate(gs[:2])]
        if len(gs) > 2:
            rng = np.random.default_rng([semente, i])
            escolha.append((gs[2:][int(rng.integers(len(gs) - 2))], "sorteado"))
        out += [{"regra": r, **g} for g, r in escolha]
    return out


def detalhe_membros(g: dict, cel: dict, lado: str = "acima", geracao: bool = True) -> str:
    """X, IC, O e decisão de cada membro do grupo; na leitura por geração o membro da célula é a própria plataforma."""
    col = "decisao" if lado == "acima" else "decisao_abaixo"
    partes = []
    for chave in g["membros"].split(";"):
        mk, md = chave.split("|", 1)
        c = cel[((mk, md, g["plataforma"] if geracao else INTEIRO), g["unidade"])]
        partes.append(f"{chave}: X={c['X']:.3f} [{c['ic_inf']:.3f}; {c['ic_sup']:.3f}] O={int(c['O'])} {c[col]}")
    return " / ".join(partes)


def ler_grupos(cel: pd.DataFrame, pert: dict, regra: str, unidades, so: set | None = None,
               lado: str = "acima") -> tuple[list[dict], dict]:
    """Os grupos de uma leitura (pertença e regra) sobre as células medidas de `cel`."""
    med = cel[cel["medida"]]
    col = "decisao" if lado == "acima" else "decisao_abaixo"
    dec = {((r.make, r.model, r.membro), r.unidade): getattr(r, col) for r in med.itertuples()}
    expo = {((r.make, r.model, r.membro), r.unidade): int(r.N) for r in cel.itertuples()}
    m = membros(pert, regra, so)
    return classificar(m, dec, unidades, expo, lado), m


def leitura_c(cel_g: pd.DataFrame, cel_m: pd.DataFrame, mapa: Mapa, curada: dict, bandas: dict[str, str],
              ausente: str = "estavel", semente: int = SEMENTE) -> dict:
    """A QP3 no nível mãe: principal = geração; robustez que decide = modelo inteiro nas pertenças única e múltipla; a
    (b), por banda, só com algum estrato amarelo (com a mãe vermelha e com geração, não se aplica)."""
    unidades = sorted(set(cel_g["unidade"]) | set(cel_m["unidade"]))
    pg, pm = pertenca_geracao(cel_g), pertenca_modelo(mapa, curada)
    so_b, b_decide = subconjunto_b(mapa, bandas)
    principal, mg = ler_grupos(cel_g, pg, "unica", unidades)
    alts, confs = {}, {"geracao": mg}
    for k, regra in (("modelo_unica", "unica"), ("modelo_multipla", "multipla")):
        alts[k], confs[k] = ler_grupos(cel_m, pm, regra, unidades)
    alts["b"] = (ler_grupos(cel_m, pm, "unica", unidades, so={(p[0], p[1], INTEIRO) for p in so_b})[0]
                 if so_b is not None else None)
    decidem = {"modelo_unica", "modelo_multipla"} | ({"b"} if b_decide else set())
    grupos = robustez(principal, alts, decidem, ausente)
    resp = resposta(grupos)
    ctrl = controle_negativo(grupos)
    final = FRASES["controle"] if ctrl["muda_a_frase"] else resp["frase"]
    abaixo, _ = ler_grupos(cel_g, pg, "unica", unidades, lado="abaixo")
    modelo = {k: {**resposta(alts[k]), "grupos": len(alts[k])} for k in ("modelo_unica", "modelo_multipla")}
    pl = {k: {"plataformas": len(m), "plataformas_2_ou_mais_membros": sum(1 for v in m.values() if len(v) >= 2),
              "pares_com_irmao": len({chave_par(p) for v in m.values() if len(v) >= 2 for p in v})}
          for k, m in confs.items()}
    por_unidade = {u: dict(Counter(g["classe"] for g in grupos if g["unidade"] == u and not g["instavel"]))
                   for u in unidades}
    return {"grupos": grupos, "abaixo": abaixo, "exemplos": exemplos(grupos, semente),
            "grupos_modelo": {k: alts[k] for k in ("modelo_unica", "modelo_multipla")},
            "resumo": {"principal": "geração", "banda": bandas,
                       "robustez_b": ("estratos amarelos só com título idêntico + mãe única: decide" if b_decide
                                      else "título idêntico + mãe única: só listada" if so_b is not None
                                      else "não se aplica (mãe vermelha e curada)"),
                       "robustezes_que_decidem": sorted(decidem), "grupo_ausente_na_robustez": ausente,
                       "membros_por_configuracao": pl, "grupos": len(grupos), **resp, "frase_final": final,
                       "frase_antes_do_controle": resp["frase"], "controle_negativo": ctrl,
                       "leituras_por_modelo_inteiro": modelo,
                       "instaveis": [{k: g[k] for k in ("plataforma", "unidade", "classe", "motivo_instavel")}
                                     for g in grupos if g["instavel"]],
                       "sem_conferencia": {k: sum(1 for g in grupos if g.get(f"classe_{k}") == "sem conferência")
                                           for k in sorted(alts)},
                       "por_unidade": por_unidade,
                       "abaixo_descritivo": {"contagem": dict(Counter(g["classe"] for g in abaixo)),
                                             "nota": "só descritivo ('peça que dura mais'): testes contra 1/(1 + δ), BH à "
                                                     "parte, a tabela de classes espelhada"}}}


def particao_variancia(cel: pd.DataFrame, pert: dict) -> dict:
    """Descritivo da QP3: nas células medidas com O > 0 que estão num grupo (plataforma, unidade) com 2+ células, a variância
    de log X além do ruído de Poisson (a observada menos a média de 1/O, o ruído de log O pelo método delta), no total (centrada
    por unidade) e dentro dos grupos; a fração que a plataforma explica = 1 - dentro / total. Escolha própria, só descritiva."""
    plat_de = {p: plat for plat, ps in membros(pert, "unica").items() for p in ps}
    m = cel[cel["medida"] & (cel["O"] > 0)].copy()
    m["plataforma"] = [plat_de.get(k) for k in zip(m["make"], m["model"], m["membro"])]
    m = m[m["plataforma"].notna()]
    m = m[m.groupby(["plataforma", "unidade"])["O"].transform("size") >= 2]
    n, g, u = len(m), m.groupby(["plataforma", "unidade"]).ngroups, m["unidade"].nunique()
    if n - g < 1 or n - u < 1:
        return {"celulas": int(n), "grupos": int(g), "nota": "células de menos para a partição"}
    y, ruido = np.log(m["X"].astype(float)), float((1.0 / m["O"]).mean())
    total = float(((y - y.groupby(m["unidade"]).transform("mean")) ** 2).sum() / (n - u)) - ruido
    dentro = float(((y - y.groupby([m["plataforma"], m["unidade"]]).transform("mean")) ** 2).sum() / (n - g)) - ruido
    return {"celulas": int(n), "grupos": int(g), "unidades": int(u), "ruido_medio": ruido,
            "variancia_alem_do_ruido_total": total, "variancia_alem_do_ruido_dentro": dentro,
            "fracao_explicada_pela_plataforma": (1 - dentro / total) if total > 0 else None,
            "nota": "descritivo; escolha própria"}


def sem_metrica(obj) -> bool:
    """Nenhuma chave de métrica (N, O, E, R, X, r, classe, decisão, p, IC, resposta, frase, células, grupos) no objeto,
    em nenhum nível (a regra do ensaio)."""
    if isinstance(obj, dict):
        return all(str(k) not in SEM_METRICA_EXATAS and not str(k).startswith(SEM_METRICA_PREFIXOS) and sem_metrica(v)
                   for k, v in obj.items())
    if isinstance(obj, list):
        return all(sem_metrica(v) for v in obj)
    return True


# ----------------------------------------------------------------------------------------------------------------------
def grava_csv_df(p: Path, linhas: list[dict]) -> None:
    campos = list(dict.fromkeys(c for r in linhas for c in r)) or ["plataforma"]
    cq.grava_csv(p, campos, linhas)


def ler_geracoes(pasta: Path, universo: set[tuple[str, str]]) -> tuple[pd.DataFrame, dict, dict]:
    """A saída de scripts/qp3_geracoes.py: (por_ano, pertença por par, resumo). Recusa par com geração fora do universo."""
    pasta = Path(pasta)
    resumo = json.loads((pasta / "resumo.json").read_text())
    if resumo.get("codigo_nao_commitado") is not False:
        sys.exit(f"{pasta}: gerações de código não commitado (scripts/qp3_geracoes.py, onde moram as EXCECOES); "
                 "commite e rode de novo antes da conta")
    por_ano = pd.read_csv(pasta / "por_ano.csv", dtype={"make": str, "model": str, "membro": str}, keep_default_na=False)
    curada = {(r["make"], r["model"]): {x.strip() for x in r["maes"].split("|") if x.strip()}
              for r in cq.ler_csv(pasta / "pertenca.csv")}
    fora = sorted(chave_par(p) for p in curada if p not in universo)
    if fora:
        sys.exit(f"{pasta}: {len(fora)} par(es) com geração fora do universo da QP3: {fora[:10]}")
    sha = {n: sha_arquivo(pasta / n) for n in ("por_ano.csv", "pertenca.csv", "resumo.json")}
    return por_ano, curada, {"pasta": str(pasta), "sha256": sha, "commit": resumo.get("commit")}


def lista_controle(u: str) -> str:
    return "sem_ligacao" if u in SEM_LIGACAO else "ligada" if u in LIGADAS else "ambigua"


COLS_CEL = ["make", "model", "membro", "unidade", "lista_controle", "N", "O", "E", "R", "ER", "X", "ic_inf", "ic_sup", "medida",
            "p_acima", "p_nao_acima", "decisao", "p_abaixo", "p_nao_abaixo", "decisao_abaixo"]


def grava_leitura(saida: Path, prefixo: str, cel_g: pd.DataFrame, cel_m: pd.DataFrame, r: dict) -> None:
    """Células das duas leituras, grupos (geração e modelo inteiro), abaixo e exemplos de uma leitura da QP3."""
    for nome, cel in (("geracao", cel_g), ("modelo", cel_m)):
        cel = cel.assign(lista_controle=cel["unidade"].map(lista_controle))
        cq.grava_csv(saida / f"{prefixo}celulas_{nome}.csv", COLS_CEL, cel[COLS_CEL].to_dict("records"))
    grava_csv_df(saida / f"{prefixo}grupos_geracao.csv", r["grupos"])
    for k, gs in r["grupos_modelo"].items():
        grava_csv_df(saida / f"{prefixo}grupos_{k}.csv", gs)
    grava_csv_df(saida / f"{prefixo}abaixo_geracao.csv", r["abaixo"])
    cl = {((x["make"], x["model"], x["membro"]), x["unidade"]): x for x in cel_g.to_dict("records")}
    grava_csv_df(saida / f"{prefixo}exemplos_geracao.csv",
                 [{**g, "detalhe": detalhe_membros(g, cl), "rotulo": "ilustração, escolhida por regra fixa"}
                  for g in r["exemplos"]])


def descritivo(r: dict) -> dict:
    """O que a tabela de δ e a de R = 1 guardam de uma leitura: contagem, frase final e grupos "peça" de uma marca."""
    x = r["resumo"]
    return {"contagem": x["contagem"], "frase_final": x["frase_final"], "peca_de_uma_marca": x["peca_de_uma_marca"],
            "controle_muda_a_frase": x["controle_negativo"]["muda_a_frase"]}


def main(argv: list[str] | None = None) -> int:
    dados_raiz = raiz_dados()
    rk = dados_raiz / "reports" / "qp1_base"
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--ensaio", action="store_true",
                    help="só os baldes 0-4, anexo e agregação; grava só tempo, memória e contagens (nenhum r, E, X, classe)")
    ap.add_argument("--delta", type=float, default=DELTA, help="margem δ")
    ap.add_argument("--mapa", type=Path, default=mapa_padrao(dados_raiz),
                    help="mapa par -> plataforma (os pares sem geração, só na pertença múltipla)")
    ap.add_argument("--geracoes", type=Path, default=GERACOES, help="saída de scripts/qp3_geracoes.py (as gerações)")
    ap.add_argument("--banda", default="vermelha",
                    help="banda do nível mãe (vermelha nas duas faixas), ou por faixa (1-100=...,101-500=...)")
    ap.add_argument("--ausente-na-robustez", choices=("estavel", "instavel"), default="estavel",
                    help="grupo que não se forma numa robustez: fica estável (leitura literal) ou vira instável")
    ap.add_argument("--semente", type=int, default=SEMENTE, help="sorteio dos exemplos")
    ap.add_argument("--memoria", default="16GB", help="limite de memória do DuckDB")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--grupo", type=int, default=5, help="baldes por grupo (anexo e agregação)")
    ap.add_argument("--sem-preparar", action="store_true", help="não grava o anexo (para se faltar)")
    ap.add_argument("--saida", type=Path, default=ROOT / "reports" / "qp3" / "peca_ou_carro")
    ap.add_argument("--cache", type=Path, default=dados_raiz / "data" / "processed" / "qp1" / "painel_ate2025")
    ap.add_argument("--anexo", type=Path, default=dados_raiz / "data" / "processed" / "qp3" / "anexo_ate2025")
    ap.add_argument("--trabalho", type=Path, default=dados_raiz / "data" / "processed" / "qp3" / "parciais")
    ap.add_argument("--dados", type=Path, default=dados_raiz / "data" / "interim" / "mot")
    ap.add_argument("--excluir-modelos", type=Path, default=dados_raiz / VANS, help="os 67 pares de vans")
    ap.add_argument("--ranking", type=Path, default=rk / "ranking_modelos" / "top500_2006_2020.csv",
                    help="só para conferir os insumos do cache")
    ap.add_argument("--ranking-2025", type=Path, default=rk / "ranking_modelos" / "top500_2006_2025.csv")
    ap.add_argument("--grafias", type=Path, default=rk / "grafias")
    a = ap.parse_args(argv)
    t_inicio = time.time()
    exige_commitado()
    try:
        bandas = ler_bandas(a.banda)
    except ValueError as e:
        sys.exit(str(e))
    saida = a.saida / "ensaio" if a.ensaio else a.saida
    # no ensaio, as contagens parciais vão para uma pasta própria e são apagadas no fim: nada do ensaio vira insumo da
    # conta, que não pode reaproveitar O e D vistos no ensaio; o anexo fica (não tem falha nenhuma)
    trabalho = a.trabalho / "_ensaio" if a.ensaio else a.trabalho
    saida.mkdir(parents=True, exist_ok=True)
    configura_baldes(a.ensaio)
    cq.configura_parada(saida / "PARAR")
    if (saida / "PARAR").exists():
        (saida / "PARAR").unlink()
        print("AVISO: PARAR de uma execução anterior apagado", flush=True)
    comando = shlex.join(["uv", "run", "--extra", "boost", "python", "scripts/qp3_peca_ou_carro.py",
                          *(sys.argv[1:] if argv is None else argv)])
    estado = cq.Estado(saida / "estado.json", comando)
    estado.grava(situacao="rodando", ensaio=a.ensaio)
    signal.signal(signal.SIGTERM, cq._sinal)

    baldes = sorted(_PERMITIDOS)
    grupos = grupos_de_baldes(baldes, a.grupo)
    registro: dict = {}
    situacao, codigo = "terminado", 0
    resumo: dict = {"pergunta": "QP3: peça ou carro", "ensaio": a.ensaio, "baldes": [baldes[0], baldes[-1]]}
    try:
        isha = cq.Insumos(a.ranking, a.ranking_2025, a.grafias).sha256()
        unidades_cache = json.loads((a.cache / "unidades.json").read_text())
        cruzam = {u: c for u, c in unidades_cache.items() if c}  # a resposta principal
        nao_cruzam = {u: c for u, c in unidades_cache.items() if not c}  # o bloco à parte, só carros de 1º MOT desde 2018
        mapa = pontos = por_ano = curada = ger = None
        if not a.ensaio:  # antes de qualquer conta pesada: valida as entradas primeiro
            mapa = ler_mapa(a.mapa, a.grafias, a.ranking_2025, a.excluir_modelos)
            por_ano, curada, ger = ler_geracoes(a.geracoes, mapa.universo)
            pontos = cq.normaliza({"delta": a.delta,
                                   "deltas_descritivos": list(DELTAS_DESCRITIVOS), "semente": a.semente,
                                   "banda": bandas, "ausente_na_robustez": a.ausente_na_robustez,
                                   "mapa": mapa.resumo["mapa"]["sha256"], "vans": mapa.resumo["vans"]["sha256"],
                                   "geracoes": ger["sha256"], "controle": [list(SEM_LIGACAO), list(LIGADAS)]})
            antiga = saida / "resposta.json"
            if antiga.exists() and json.loads(antiga.read_text()).get("configuracao", {}).get("pontos") != pontos:
                sys.exit(f"{antiga} é de outra configuração (outra margem, mapa ou gerações): use outra --saida "
                         "para não trocar o resultado principal em silêncio")
        commits_cache = confere_cache(a.cache, baldes, isha)
        if not a.sem_preparar:
            estado.grava(rodando={"etapa": "anexo", "desde": cq.agora()})
            preparar_anexo(a.dados, a.cache, a.anexo, baldes, commits_cache, a.grupo, a.threads, a.memoria, registro)
        commits_anexo = confere_anexo(a.anexo, baldes, commits_cache)
        cfg = config_parcial(unidades_cache, commits_cache, commits_anexo)
        estado.grava(rodando={"etapa": "agregar", "desde": cq.agora()})
        conts = agregar(a.cache, a.anexo, trabalho, baldes, a.grupo, unidades_cache, cfg, a.threads, a.memoria, registro)
        resumo.update({"contagens": soma_contagens(conts), "contagens_por_grupo": conts,
                       "cache": {"pasta": str(a.cache), "commits": cfg["cache_commits"]},
                       "anexo": {"pasta": str(a.anexo), "commits": cfg["anexo_commits"]}})
        if a.ensaio:
            seg = sum(x["segundos"] for x in registro.get("anexo", [])) + sum(c["segundos"] for c in conts)
            n_total = len(grupos_de_baldes(BALDES_C, a.grupo))
            resumo["extrapolacao"] = {"n_grupos_no_ensaio": len(grupos), "n_grupos_na_conta": n_total,
                                      "segundos_do_ensaio_anexo_mais_agregar": round(seg, 1),
                                      "segundos_estimados_na_conta": round(seg / len(grupos) * n_total, 1),
                                      "nota": "[INFERÊNCIA] tempo por grupo × grupos; o anexo já pronto não conta"}
            resumo["parciais_do_ensaio"] = "apagadas no fim (não servem à conta)"
        else:
            estado.grava(rodando={"etapa": "células e grupos", "desde": cq.agora()})
            cq.checa_parada("antes das células")
            args_cel = (trabalho, grupos, mapa.universo)
            base = {("principal", "geracao"): celulas_base(*args_cel, cruzam, a.threads, a.memoria, por_ano),
                    ("principal", "modelo"): celulas_base(*args_cel, cruzam, a.threads, a.memoria),
                    ("bloco_2018", "geracao"): celulas_base(*args_cel, nao_cruzam, a.threads, a.memoria, por_ano),
                    ("bloco_2018", "modelo"): celulas_base(*args_cel, nao_cruzam, a.threads, a.memoria)}
            com_linha = base[("principal", "modelo")].attrs["pares_com_linha"]

            def ler(bloco: str, delta: float, r_um: bool = False) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
                cg, cm = (medir(base[(bloco, k)], delta, r_um) for k in ("geracao", "modelo"))
                return cg, cm, leitura_c(cg, cm, mapa, curada, bandas, a.ausente_na_robustez, a.semente)

            cel_g, cel_m, r = ler("principal", a.delta)
            cel_g2, cel_m2, r2 = ler("bloco_2018", a.delta)
            tabela_delta = {str(d): descritivo(ler("principal", d)[2]) for d in DELTAS_DESCRITIVOS}
            r_um = descritivo(ler("principal", a.delta, r_um=True)[2])
            variancia = {"geracao": particao_variancia(cel_g, pertenca_geracao(cel_g)),
                         "modelo_unica": particao_variancia(cel_m, pertenca_modelo(mapa, curada))}
            config = {"pontos": pontos, "minimo_er": MINIMO_ER, "q_bh": Q_BH, "nivel_ic": NIVEL_IC,
                      "insumos_sha256": isha, "parciais": cfg, "geracoes": ger}
            p = prov_agora()
            cq.grava_json(saida / "universo.json",
                          {**mapa.resumo, "pares_do_universo_sem_linha_no_cache": sorted(
                              chave_par(x) for x in mapa.universo - com_linha),
                           "nota_sem_linha": "o cache só guarda nos baldes 0-79 o top-500 de 2006-2020",
                           "pares_curados": len(curada), "unidades_que_cruzam": len(cruzam),
                           "unidades_do_bloco_2018": len(nao_cruzam),
                           "intervalos_sem_membro_na_geracao": base[("principal", "geracao")].attrs["intervalos_sem_membro"],
                           "nota_sem_membro": "por motivo (por_ano.csv): ano do primeiro uso na sobreposição de mães "
                                              "diferentes ('ambiguo') ou fora das gerações ('fora'); saem da leitura por "
                                              "geração",
                           **p}, indent=2)
            cq.grava_json(saida / "contagens.json", {**resumo["contagens"], "por_grupo": conts, **p}, indent=2)
            grava_leitura(saida, "", cel_g, cel_m, r)
            grava_leitura(saida, "bloco_2018_", cel_g2, cel_m2, r2)
            resumo["celulas"] = {"geracao": resumo_celulas(cel_g, geracao=True), "modelo": resumo_celulas(cel_m)}
            cq.grava_json(saida / "resposta.json",
                          {"pergunta": "QP3: quando um modelo falha acima do esperado num subsistema, a culpa é da "
                                       "peça ou do carro?",
                           "configuracao": config, "celulas": resumo["celulas"], "mae": r["resumo"],
                           "descritivos": {
                               "tabela_delta": {"nota": "só descritiva: a margem que decide é a de "
                                                        f"{a.delta}", **tabela_delta},
                               "c_r_igual_a_1": {"nota": "QP3, R_m = 1, quanto do 'carro' é fragilidade geral do "
                                                         "par", **r_um},
                               "particao_da_variancia": variancia},
                           "bloco_2018": {"nota": "fora da resposta principal: unidades que não cruzam "
                                                  "2018, só nos carros com 1º MOT desde 20/05/2018; R nas outras unidades "
                                                  "do bloco", "celulas": {"geracao": resumo_celulas(cel_g2, geracao=True),
                                                                          "modelo": resumo_celulas(cel_m2)},
                                          "mae": r2["resumo"]},
                           "sub": "não rodado: a sub vem depois da mãe",
                           **prov_agora()},
                          indent=2)
            resumo["frases"] = {"mae": r["resumo"]["frase_final"], "bloco_2018": r2["resumo"]["frase_final"]}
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
    finally:
        if a.ensaio:
            import shutil
            shutil.rmtree(trabalho, ignore_errors=True)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    resumo.update({"situacao": situacao, "registro": registro, "baldes_lidos": sorted(LIDOS),
                   "segundos_total": round(time.time() - t_inicio, 1), "pico_rss_gib": cq.pico_rss_gib(), **prov()})
    if a.ensaio and not sem_metrica(resumo):
        raise RuntimeError("--ensaio com métrica no resumo")
    carimbo = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
    cq.grava_json(saida / "execucoes" / f"resumo_{'ensaio_' if a.ensaio else ''}{carimbo}.json", resumo, indent=2)
    estado.grava(situacao=situacao, codigo_de_saida=codigo, rodando=None)
    if codigo:
        print(f"{situacao}. O que estava pronto ficou salvo. Para retomar:\n  {comando}", flush=True)
    else:
        print(json.dumps({"situacao": situacao, **({"frases": resumo["frases"]} if "frases" in resumo else {})},
                         ensure_ascii=False), flush=True)
    return codigo


if __name__ == "__main__":
    sys.exit(main())
