#!/usr/bin/env python3
"""
Discriminação descritiva da QP1: curva de ganho e AUC por intervalo de cada candidato, no teste de 2023-25.

"Das falhas, quantas o modelo concentra": os intervalos do teste se ordenam pela probabilidade prevista (a recalibrada em
2021-22, como a comparação avaliou), da maior para a menor, e se conta a fração das falhas que cai nos 10, 20, 30 e 50 % de
intervalos de maior risco; ao lado, a prevalência (o ganho de uma ordem ao acaso é o próprio corte) e o máximo possível. A AUC
por intervalo é o resumo. Empate no limite do corte entra em proporção (média da ordem ao acaso); na AUC o empate vale meio.
Nada aqui decide: a medida é só descritiva e não muda escolhido, sobrevivente nem placar.

Passos, por alvo (um processo por alvo, para caber na memória):
  1. lê a decisão da comparação (decisao/decisao_<alvo>.json): os candidatos e a configuração;
  2. carrega o preparo, o modelo de cada candidato (pelo sha256 que a recalibração registrou) e o (a, b) da
     recalibração. Nada se reajusta;
  3. prevê no teste (baldes 80-99, 2023-25, sem o estrato "modelos novos", como o recorte "todos" da decisão) e confere, em
     cada candidato e nos recortes "todos" e "faixa_101_500", que n, falhas, Brier e log-loss reproduzem metricas/ da
     comparação (diferença relativa até 1e-12); senão, para sem gravar;
  4. grava discriminacao/discriminacao_<alvo>.csv (uma linha por recorte × candidato × corte) e resumo_<alvo>.json.

Proveniência: os artefatos lidos têm de ter sido gravados com código commitado; o cache tem de ser o mesmo da decisão (commit
do balde em `cache_commits` da decisão, mesmos insumos) e cada modelo, o mesmo arquivo (sha256). O código da comparação pode ter
mudado depois (na configuração base mudou: otimizador e exclusão, sem mudar o padrão); a guarda é por comportamento, a reprodução
exata das métricas do passo 3, e a lista do que mudou vai no resumo. O código que roda tem de estar commitado.

Uso:   uv run --extra boost python scripts/qp1_discriminacao.py --rodada qp1_base --alvos global
       uv run --extra boost python scripts/qp1_discriminacao.py --rodada qp1_prelim --alvos top20
       uv run --extra boost python scripts/qp1_discriminacao.py --rodada qp1 --alvos global
Saída: reports/<rodada>/discriminacao/discriminacao_<alvo>.csv e resumo_<alvo>.json
"""
from __future__ import annotations

import argparse
import csv
import gc
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

FRACOES = (0.10, 0.20, 0.30, 0.50)  # escolha própria
TOL = 1e-12  # reprodução das métricas da comparação: mesma conta, mesmas linhas, mesma ordem
SO_DECISAO = ("bootstrap", "semente", "m_bonferroni", "margem_dskill")  # chaves da configuração que não são do alvo
SO_ALVO = ("limite_variante_gib",)  # chave do alvo que não é do modelo
RECORTES = ("todos", "faixa_101_500")
# o código de que o cache, o preparo e os modelos dependem (o que muda nele vai no resumo)
DEPENDENCIAS = ["src", "scripts/qp1_comparacao.py", "scripts/crosswalk_2018.py"]
VANS = "dados_curados/vans/excluir_modelos.csv"
RODADAS = {  # caminhos relativos à raiz dos dados (a pasta do repositório, onde mora data/)
    "qp1_base": {"cache": "data/processed/qp1_base/painel_ate2025",
                     "modelos": "data/processed/qp1_base/modelos/painel_ate2025", "excluir": None},
    "qp1_prelim": {"cache": "data/processed/qp1_prelim/painel_ate2025",
                            "modelos": "data/processed/qp1_prelim/modelos",
                            "excluir": VANS},
    "qp1": {"cache": "data/processed/qp1/painel_ate2025",
                     "modelos": "data/processed/qp1/modelos",
                     "excluir": VANS},
}


# ----------------------------------------------------------------------------------------------------------------------
# a conta (pura)
# ----------------------------------------------------------------------------------------------------------------------
def grupos_por_risco(y, p) -> tuple[np.ndarray, np.ndarray]:
    """(intervalos, falhas) por valor distinto de `p`, do maior risco para o menor."""
    y = np.asarray(y, dtype=float)
    p = np.asarray(p)
    if y.shape != p.shape or y.ndim != 1:
        raise ValueError("y e p precisam ser vetores do mesmo tamanho")
    _, inv = np.unique(-p, return_inverse=True)  # -p crescente = p decrescente; o sinal é exato em float
    inv = inv.ravel()
    return np.bincount(inv).astype(float), np.bincount(inv, weights=y)


def curva_ganho(c: np.ndarray, f: np.ndarray, fracoes=FRACOES) -> list[dict]:
    """Fração das falhas nos `fracoes` de intervalos de maior risco, dados os grupos de `grupos_por_risco`. O corte é
    m = fração × n intervalos (m pode ser fracionário); o grupo empatado que o corte atravessa entra em proporção."""
    n, F = float(c.sum()), float(f.sum())
    C, Fc = np.cumsum(c), np.cumsum(f)
    out = []
    for q in fracoes:
        m = q * n
        g = min(int(np.searchsorted(C, m, side="left")), len(C) - 1)  # 1º grupo cujo acumulado alcança m
        antes_c, antes_f = C[g] - c[g], Fc[g] - f[g]
        cap = float(antes_f + (m - antes_c) * f[g] / c[g])
        frac = cap / F if F > 0 else float("nan")
        out.append({"fracao_intervalos": q, "intervalos_no_corte": m, "falhas_capturadas": cap, "fracao_falhas": frac,
                    "fracao_falhas_acaso": q, "fracao_falhas_maxima": min(1.0, m / F) if F > 0 else float("nan"),
                    "lift": frac / q, "taxa_falha_no_corte": cap / m if m > 0 else float("nan")})
    return out


def auc(c: np.ndarray, f: np.ndarray) -> float:
    """AUC por intervalo: P(risco de um intervalo com falha > risco de um sem falha), empate vale meio."""
    neg = c - f
    P, N = float(f.sum()), float(neg.sum())
    if P == 0 or N == 0:
        return float("nan")
    neg_abaixo = N - np.cumsum(neg)  # negativos em grupos de risco menor
    return float(np.sum(f * (neg_abaixo + 0.5 * neg)) / (P * N))


def discriminacao(y, p, fracoes=FRACOES) -> dict:
    """Prevalência, AUC e curva de ganho de uma previsão."""
    c, f = grupos_por_risco(y, p)
    n, F = float(c.sum()), float(f.sum())
    return {"n": int(n), "falhas": int(round(F)), "prevalencia": F / n if n else float("nan"), "auc": auc(c, f),
            "valores_distintos": int(len(c)), "curva": curva_ganho(c, f, fracoes)}


# ----------------------------------------------------------------------------------------------------------------------
# leitura da comparação
# ----------------------------------------------------------------------------------------------------------------------
def raiz_dados() -> Path:
    """A pasta do repositório (onde mora data/)."""
    from tcc.proveniencia import _git
    comum = _git(ROOT, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(comum).parent if comum else ROOT


def ram_livre_gib() -> float:
    with open("/proc/meminfo") as fh:
        for linha in fh:
            if linha.startswith("MemAvailable:"):
                return int(linha.split()[1]) / 2**20
    return float("nan")


def configs(cfg_decisao: dict) -> tuple[dict, dict]:
    """(modelo, alvo): os níveis da configuração da comparação (`configuracoes` de qp1_comparacao) a partir da decisão."""
    alvo = {k: v for k, v in cfg_decisao.items() if k not in SO_DECISAO}
    modelo = {k: v for k, v in alvo.items() if k not in SO_ALVO}
    return modelo, alvo


def le_meta(f: Path, cfg: dict) -> dict:
    """Meta JSON de um checkpoint: configuração igual à esperada e gravado com código commitado."""
    import qp1_comparacao as cq
    if not f.exists():
        sys.exit(f"checkpoint ausente: {f}")
    m = json.loads(f.read_text())
    if cq.normaliza(m.get("configuracao")) != cq.normaliza(cfg):
        sys.exit(f"checkpoint com configuração diferente da decisão: {f}")
    if m.get("codigo_nao_commitado") is not False or not m.get("commit"):
        sys.exit(f"checkpoint gravado com código não commitado: {f}")
    return m


def carrega_obj(d: Path, nome: str, cfg: dict):
    """O objeto de um checkpoint, como `Checkpoints._carrega_obj`, com o sha256 do arquivo conferido."""
    import qp1_comparacao as cq
    from tcc.candidatos import XGBoost
    m = le_meta(d / f"{nome}.json", cfg)
    f = d / m["arquivo"]
    if not f.exists() or cq.sha256(f) != m.get("sha256_arquivo"):
        sys.exit(f"checkpoint ausente ou com sha256 diferente do meta: {f}")
    if "xgboost" in m:
        import xgboost as xgb
        x = m["xgboost"]
        obj = XGBoost(x["rodadas"], x["parada"])
        obj.b = xgb.Booster()
        obj.b.load_model(str(f))
        obj.b.set_param({"device": XGBoost.PARAMS["device"]})
        obj.base_score, obj.rodadas_usadas, obj.tipos = x["base_score"], x["rodadas_usadas"], x["tipos"]
    else:
        import joblib
        obj = joblib.load(f)
    return obj, m


def carrega_modelo(d: Path, sha: str, cand: str, cfg: dict):
    """O modelo do alvo cujo arquivo tem este sha256 (o que a recalibração registrou para o candidato)."""
    import qp1_comparacao as cq
    achados = []
    for f in sorted(d.glob("*.json")):
        try:
            m = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if m.get("sha256_arquivo") == sha and "chave" in m:
            achados.append(m["chave"])
    if len(achados) != 1:
        sys.exit(f"modelo {cand} de sha {sha[:12]} em {d}: achados {achados}")
    obj, m = carrega_obj(d, achados[0], cfg)
    mod = cq.Modelo(m["cand"], m["var"], m["k"], m["log_w"], obj, m["linhas"], m["positivos"], m["segundos"],
                    m["extra"], sha=m["sha256_arquivo"])
    if mod.candidato != cand:
        sys.exit(f"o checkpoint {achados[0]} é de {mod.candidato}, não de {cand}")
    return mod, m


def confere_cache(raiz: Path, baldes, insumos_sha: str, commits_da_decisao: set[str]) -> dict[int, str]:
    """balde → commit, depois de conferir que cada balde é o que a decisão usou (mesmo commit e insumos)."""
    out = {}
    for b in baldes:
        f = raiz / "meta" / f"balde={b}.json"
        if not f.exists():
            sys.exit(f"cache sem o balde {b}")
        m = json.loads(f.read_text())
        if m.get("insumos_sha256") != insumos_sha or m.get("codigo_nao_commitado") is not False:
            sys.exit(f"cache inválido no balde {b}: insumos diferentes ou código não commitado")
        if m.get("commit") not in commits_da_decisao:
            sys.exit(f"cache do balde {b} gravado em {m.get('commit')}, fora dos commits da decisão {commits_da_decisao}")
        out[b] = m["commit"]
    return out


def escreve_csv(p: Path, linhas: list[dict]) -> None:
    import qp1_comparacao as cq
    campos = list(dict.fromkeys(c for r in linhas for c in r))
    cq.grava_csv(p, campos, linhas)


# ----------------------------------------------------------------------------------------------------------------------
def main() -> int:
    import qp1_comparacao as cq
    from tcc import comparacao as cmp
    from tcc.proveniencia import _git, metadados
    from tcc.validacao import BALDES_AJUSTE, BALDES_TESTE, baldes_subcoorte

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--rodada", choices=sorted(RODADAS), required=True)
    ap.add_argument("--alvos", nargs="+", default=["global"], help="'global', unidades (s<id>, g<i>) ou 'top20'")
    ap.add_argument("--raiz-dados", type=Path, help="onde mora data/ (padrão: a pasta principal do repositório)")
    ap.add_argument("--ram-minima-gib", type=float, default=20.0)
    ap.add_argument("--threads", type=int, default=12)
    ap.add_argument("--memoria", default="8GB")
    ap.add_argument("--aceitar-nao-commitado", action="store_true",
                    help="roda com código não commitado (prévia; o resumo leva codigo_nao_commitado = true e o número "
                         "vale só depois de refeito com o código commitado)")
    a = ap.parse_args()
    t_inicio = time.time()
    livre = ram_livre_gib()
    if livre < a.ram_minima_gib:
        sys.exit(f"só {livre:.1f} GiB livres (mínimo {a.ram_minima_gib}): abortado")
    prov = metadados(__file__)
    if prov.get("codigo_nao_commitado") is not False and not a.aceitar_nao_commitado:
        sys.exit("código não commitado: número só nasce de código commitado (commite antes de rodar)")

    preset = RODADAS[a.rodada]
    dados = a.raiz_dados or raiz_dados()
    saida_rodada = ROOT / "reports" / a.rodada
    raiz = dados / preset["cache"]
    dmod = dados / preset["modelos"]
    cq.PROCESSED = raiz.parent  # o Leitor põe os temporários do DuckDB em PROCESSED/duckdb_tmp
    rk = ROOT / "reports" / "qp1_base"
    ranking, ranking_2025, grafias = rk / "ranking_modelos" / "top500_2006_2020.csv", rk / "ranking_modelos" / "top500_2006_2025.csv", \
        rk / "grafias"
    exclusao = None
    if preset["excluir"]:
        exclusao = cq.ler_exclusao(ROOT / preset["excluir"], ranking, ranking_2025)
        cq.configura_exclusao(exclusao)

    # 1 · a configuração comum (a da decisão do global), conferida contra os insumos, o uv.lock e a exclusão
    dec_global = json.loads((saida_rodada / "decisao" / "decisao_global.json").read_text())
    cfg = dec_global["configuracao"]
    cfg_modelo, cfg_alvo = configs(cfg)
    if cfg.get("variaveis"):  # configuração final: as variáveis novas, o aviso que some e a interação, como a comparação as gravou
        from tcc.candidatos import Variaveis
        v = cfg["variaveis"]
        cq.configura_variaveis(Variaveis(v["variaveis_r2"], v["aviso_que_some"], v["interacao_idade_km"]))
    if raiz.name != cfg["cache"]:
        sys.exit(f"cache {raiz.name}, a decisão usou {cfg['cache']}")
    isha = cq.Insumos(ranking, ranking_2025, grafias).sha256()
    if isha != cfg["insumos_sha256"]:
        sys.exit("insumos (rankings e grafias) diferentes dos da decisão")
    uv_lock = ROOT / "uv.lock"
    if (cq.sha256(uv_lock) if uv_lock.exists() else None) != cfg["uv_lock_sha256"]:
        sys.exit("uv.lock diferente do da decisão: as bibliotecas que preveem não são as da comparação")
    if (exclusao.sha256 if exclusao else None) != cfg.get("exclusao_modelos_sha256"):
        sys.exit("lista de exclusão diferente da da decisão")
    commits_dec = set(dec_global["cache_commits"])
    K = max(cfg["subcoortes"])
    commits = confere_cache(raiz, sorted(set(BALDES_AJUSTE) | set(baldes_subcoorte(K)) | set(BALDES_TESTE)), isha,
                            commits_dec)
    vocab = cq.vocab_de(raiz, ranking, json.loads((raiz / "unidades.json").read_text()), __import__("duckdb").connect())
    alvos = cq.resolver_alvos(a.alvos, vocab)
    km = cq.percentis_km(raiz, a.threads, a.memoria)
    if cq.normaliza(km["limites"]) != cq.normaliza(cfg["winsorizacao_km"]):
        sys.exit(f"limites do km {km['limites']} diferentes dos da decisão {cfg['winsorizacao_km']}")
    leitor = cq.Leitor(raiz, vocab, a.threads, a.memoria, isha, km)
    leitor.commits.update(commits)  # já conferidos acima: o Leitor não reaplica a regra da comparação
    (ps, m_ps), (pl, m_pl) = (carrega_obj(dmod / "_preparo", n, cfg_modelo) for n in ("preparo_spline", "preparo_linear"))
    saida = saida_rodada / "discriminacao"

    for alvo in alvos:
        t0 = time.time()
        dec_p = saida_rodada / "decisao" / f"decisao_{alvo}.json"
        if not dec_p.exists():
            sys.exit(f"sem a decisão do alvo {alvo} em {dec_p}")
        dec = json.loads(dec_p.read_text())
        if cq.normaliza(dec["configuracao"]) != cq.normaliza(cfg) or dec.get("codigo_nao_commitado") is not False:
            sys.exit(f"decisão de {alvo} com configuração diferente da do global ou código não commitado")
        cands = dec["candidatos"].split(";")
        componentes = dec.get("componentes", cfg["componentes"])
        prep = (ps, pl, cq.Contexto(vocab, componentes))
        m_rc = le_meta(dmod / alvo / "recalibracao.json", cfg_alvo)
        rc = m_rc["dados"]
        faltam = [c for c in cands if c not in rc["modelos"]]
        if faltam:
            sys.exit(f"a recalibração de {alvo} não tem {faltam}")
        mods = {c: carrega_modelo(dmod / alvo, rc["modelos"][c], c, cfg_modelo) for c in cands}
        recal = {c: tuple(rc["recal"][c]) for c in cands}
        met_p = saida_rodada / "metricas" / f"metricas_{alvo}.csv"
        met = {(r["regiao"], r["candidato"]): r for r in cq.ler_csv(met_p)}
        for c in cands:
            r = met[("todos", c)]
            if not np.allclose(recal[c], (float(r["recal_a"]), float(r["recal_b"])), rtol=1e-12, atol=0):
                sys.exit(f"(a, b) de {c} no checkpoint {recal[c]} diferente das métricas da comparação")

        # previsão no teste, balde a balde (sem o estrato "modelos novos": o recorte "todos" da decisão)
        cols = {k: [] for k in ("y", "faixa", *cands)}
        for b in BALDES_TESTE:
            lote = leitor.carregar([b], ["teste"])
            if lote is None:
                continue
            ent = cq.Entradas(lote, *prep)
            rows, y, chave = cq.mascara(lote, alvo, vocab)
            cols["y"].append(y)
            cols["faixa"].append(lote.faixa_menor[rows])
            for c in cands:
                cols[c].append(cmp.recalibra_aplica(cq.prever(mods[c][0], ent, rows, chave, alvo), *recal[c])
                               .astype(np.float32))
            del ent, lote
            gc.collect()
        d = {k: np.concatenate(v) for k, v in cols.items()}
        del cols
        t_prev = round(time.time() - t0, 1)

        # conferência contra a comparação, depois a discriminação
        conferencia, linhas, resumo_cand = {}, [], {}
        yf = d["y"].astype(float)
        mascaras = {"todos": np.ones(len(yf), bool), "faixa_101_500": d["faixa"].astype(bool)}
        for regiao in RECORTES:
            msk = mascaras[regiao]
            yr = yf[msk]
            for c in cands:
                r = met[(regiao, c)]
                pr = d[c][msk]
                bs, ll = cmp.brier(yr, pr), cmp.log_loss(yr, pr)
                bs_r, ll_r = float(r["brier"]), float(r["log_loss"])
                dif = max(abs(bs - bs_r) / bs_r, abs(ll - ll_r) / ll_r)
                conferencia[f"{regiao}/{c}"] = {"n": int(msk.sum()), "n_da_rodada": int(r["n"]),
                                                "falhas": int(yr.sum()), "falhas_da_rodada": int(r["falhas"]),
                                                "brier": bs, "brier_da_rodada": bs_r, "log_loss": ll,
                                                "log_loss_da_rodada": ll_r, "diferenca_relativa": dif}
                if (int(msk.sum()), int(yr.sum())) != (int(r["n"]), int(r["falhas"])) or dif > TOL:
                    sys.exit(f"o teste não reproduz a comparação em {alvo}/{regiao}/{c}: {conferencia[f'{regiao}/{c}']}")
                dm = discriminacao(d["y"][msk], pr)
                resumo_cand[f"{regiao}/{c}"] = {"auc": dm["auc"], "prevalencia": dm["prevalencia"],
                                                "valores_distintos": dm["valores_distintos"],
                                                **{f"fracao_falhas_{int(round(x['fracao_intervalos'] * 100))}":
                                                   x["fracao_falhas"] for x in dm["curva"]}}
                for x in dm["curva"]:
                    linhas.append({"rodada": a.rodada, "alvo": alvo, "regiao": regiao, "candidato": c,
                                   "escolhido": c == dec.get("escolhido"), "n": dm["n"], "falhas": dm["falhas"],
                                   "prevalencia": dm["prevalencia"], "auc": dm["auc"],
                                   "valores_distintos": dm["valores_distintos"], **x})
        del d
        gc.collect()

        mudou = {}
        for cm in sorted({m_ps["commit"], m_pl["commit"], m_rc["commit"], *commits_dec,
                          *(m["commit"] for _, m in mods.values())}):
            mudou[cm] = (_git(ROOT, "diff", "--name-only", cm, "HEAD", "--", *DEPENDENCIAS) or "").split()
        fim = metadados(__file__)
        if (fim.get("commit"), fim.get("codigo_nao_commitado")) != (prov.get("commit"), prov.get("codigo_nao_commitado")):
            sys.exit(f"o código mudou durante a execução ({prov.get('commit')} -> {fim.get('commit')}): nada gravado")
        saida.mkdir(parents=True, exist_ok=True)
        escreve_csv(saida / f"discriminacao_{alvo}.csv", linhas)
        resumo = {"rodada": a.rodada, "alvo": alvo, "conjunto": "teste 2023-25 (baldes 80-99)",
                  "recortes": {"todos": "top-500 de 2006-2020, sem o estrato modelos novos",
                               "faixa_101_500": "faixa 101-500 do mesmo recorte"},
                  "fracoes": list(FRACOES), "candidatos": cands, "escolhido": dec.get("escolhido"),
                  "por_candidato": resumo_cand,
                  "regra_empate": "corte que atravessa um grupo de probabilidades iguais leva a fração proporcional do "
                                  "grupo (média da ordem ao acaso); na AUC o empate vale meio",
                  "probabilidade": "recalibrada em 2021-22 com o (a, b) do checkpoint, em float32 como na comparação",
                  "decide": False, "nota": "só descritiva: não muda escolhido, sobrevivente nem placar",
                  "decisao": {"arquivo": str(dec_p.relative_to(ROOT)), "sha256": cq.sha256(dec_p),
                              "commit": dec.get("commit")},
                  "metricas_conferidas": {"arquivo": str(met_p.relative_to(ROOT)), "sha256": cq.sha256(met_p),
                                          "tolerancia_relativa": TOL, "conferencia": conferencia},
                  "modelos": {c: {"chave": m.chave, "sha256": m.sha, "commit": meta["commit"]}
                              for c, (m, meta) in mods.items()},
                  "recalibracao": {"a_b": recal, "commit": m_rc["commit"],
                                   "sha256_meta": cq.sha256(dmod / alvo / "recalibracao.json")},
                  "preparo": {n: {"commit": m["commit"], "sha256_arquivo": m["sha256_arquivo"]}
                              for n, m in (("preparo_spline", m_ps), ("preparo_linear", m_pl))},
                  "cache": {"pasta": str(raiz), "modelos": str(dmod), **leitor.proveniencia()},
                  "exclusao_modelos": None if exclusao is None else {"caminho": preset["excluir"],
                                                                     "sha256": exclusao.sha256,
                                                                     "pares": len(exclusao.pares)},
                  "codigo_mudado_desde_os_artefatos": {"dependencias": DEPENDENCIAS, "arquivos_por_commit": mudou,
                                                       "guarda": "reprodução exata das métricas da comparação"},
                  "segundos_previsao": t_prev, "segundos_alvo": round(time.time() - t0, 1),
                  "pico_rss_gib": cq.pico_rss_gib(), "ram_livre_gib_no_inicio": round(livre, 1),
                  "argumentos": {k: str(v) for k, v in vars(a).items()}, **prov}
        (saida / f"resumo_{alvo}.json").write_text(json.dumps(resumo, indent=2, ensure_ascii=False, default=str))
        print(json.dumps({"alvo": alvo, "segundos": resumo["segundos_alvo"], "pico_rss_gib": resumo["pico_rss_gib"],
                          "por_candidato": {k: v for k, v in resumo_cand.items() if k.startswith("todos/")}},
                         indent=1, default=str), flush=True)
    print(f"total {round(time.time() - t_inicio, 1)} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
