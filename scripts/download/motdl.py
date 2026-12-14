#!/usr/bin/env python3
"""
Download reproduzível dos arquivos oficiais do MOT anonimizado (DfT/DVSA).

Fila fixa em ordem de prioridade analítica; cada item é retomável, verificado por
tamanho (e por CRC-32 quando extraído de um zip com entradas STORED) e registrado
com SHA-256 em data/raw/mot/MANIFEST.csv. Só biblioteca padrão.

Uso (a partir da raiz do repositório):
    python3 scripts/download/motdl.py --list             # fila e estado local
    python3 scripts/download/motdl.py                    # baixa tudo que falta, em sequência
    python3 scripts/download/motdl.py --only 2023 2015   # só rótulos com esses prefixos

Eventos gravados em data/raw/mot/download.log (e no stdout):
    START | PROGRESS | RETRY | OK | FAIL | SKIP | DONE

Por que sequencial: a medição mostrou
que o enlace local satura em ~1,7 MB/s tanto com 1 quanto com 3 fluxos; paralelismo
não acelera. O host do DfT (2005-2021) não aceita HEAD nem Range, logo esses
arquivos não são retomáveis (reinício do zero em caso de queda); o S3 do DVSA
(2022+) aceita ambos.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import os
import struct
import sys
import time
import urllib.request
import zlib
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw" / "mot"
ARCH = RAW / "archives"
DOCS = ROOT / "references" / "mot-docs"
MANIFEST = RAW / "MANIFEST.csv"
LOG = RAW / "download.log"

DFT = "https://data.dft.gov.uk/anonymised-mot-test/test_data/"
DFT_2012 = "https://data.dft.gov.uk/anonymised-mot-test/12-03/"
S3 = "https://edh-dvsa-data-gov-uk-files-prod.s3.eu-west-1.amazonaws.com/"

CHUNK = 8 * 1024 * 1024      # tamanho de cada range request (entradas STORED)
READ = 1024 * 1024           # leitura por vez em GET contínuo
TIMEOUT = 120
BACKOFF = [5, 15, 45, 90, 180, 300, 600]
PROGRESS_EVERY = 60

MANIFEST_FIELDS = ["dest", "url", "entry", "bytes", "sha256", "crc32_ok",
                   "last_modified", "downloaded_at_utc", "seconds", "status"]


def J(label, kind, url, dest, size=None, entry=None):
    return {"label": label, "kind": kind, "url": url, "dest": Path(dest), "size": size, "entry": entry}


# Tamanhos esperados = Content-Length (HEAD no S3; GET no host DfT).
# Arquivos pequenos (lookups/guias) ficam sem tamanho fixo para não falhar em republicação.
JOBS = [
    # 1) janeiro de 2024 e de 2025 (entradas STORED dos "extracts", via HTTP Range)
    J("2024-01-results", "zipentry", S3 + "dft_test_result_extracts_2024.zip", RAW / "mot_results_202401.csv", None,        entry="_202401.csv"),
    J("2024-01-items",   "zipentry", S3 + "dft_test_item_extracts_2024.zip",   RAW / "mot_items_202401.csv",   396_700_763, entry="_202401.csv"),
    J("2025-01-results", "zipentry", S3 + "dft_test_result_extracts_2025.zip", RAW / "mot_results_202501.csv", None,        entry="_202501.csv"),
    J("2025-01-items",   "zipentry", S3 + "dft_test_item_extracts_2025.zip",   RAW / "mot_items_202501.csv",   None,        entry="_202501.csv"),
    # 2) lookups pequenos e documentação oficial
    J("lookup-outcome",  "file", S3 + "dft_mdr_test_outcome_extract.csv",     RAW / "mdr_test_outcome.csv"),
    J("lookup-type",     "file", S3 + "dft_mdr_test_type_extract.csv",        RAW / "mdr_test_type.csv"),
    J("lookup-fuel",     "file", S3 + "dft_mdr_fuel_type_extract.csv",        RAW / "mdr_fuel_type.csv"),
    J("lookup-location", "file", S3 + "dft_mdr_rfr_location_extract.csv",     RAW / "mdr_rfr_location.csv"),
    J("lookup-zip",      "file", S3 + "lookup.zip",                            RAW / "lookup.zip"),
    J("guide-v5.1",      "file", S3 + "mot-testing-data-user-guide-v5.1.odt", DOCS / "mot-testing-data-user-guide-v5.1.odt"),
    J("guide-v2",        "file", DFT_2012 + "MOTTestingDataUserGuide_v2.doc",  DOCS / "MOTTestingDataUserGuide_v2.doc"),
    # 3) arquivos anuais 2023 -> 2015
    J("2023-results", "file", S3 + "dft_test_result_2023.zip",  ARCH / "dft_test_result_2023.zip", 1_192_881_905),
    J("2023-items",   "file", S3 + "dft_test_item_2023.zip",    ARCH / "dft_test_item_2023.zip",     460_112_607),
    J("2022-results", "file", S3 + "dft_test_result_2022.zip",  ARCH / "dft_test_result_2022.zip", 1_164_809_596),
    J("2022-items",   "file", S3 + "dft_test_item_2022.zip",    ARCH / "dft_test_item_2022.zip",     435_454_025),
    J("2021-results", "file", DFT + "dft_test_result_2021.zip", ARCH / "dft_test_result_2021.zip", 1_245_550_103),
    J("2021-items",   "file", DFT + "dft_test_item_2021.zip",   ARCH / "dft_test_item_2021.zip",     630_748_090),
    J("2020-results", "file", DFT + "dft_test_result_2020.zip", ARCH / "dft_test_result_2020.zip", 1_078_756_519),
    J("2020-items",   "file", DFT + "dft_test_item_2020.zip",   ARCH / "dft_test_item_2020.zip",     384_685_539),
    J("2019-results", "file", DFT + "dft_test_result_2019.zip", ARCH / "dft_test_result_2019.zip", 1_114_491_154),
    J("2019-items",   "file", DFT + "dft_test_item_2019.zip",   ARCH / "dft_test_item_2019.zip",     412_100_977),
    J("2018-results", "file", DFT + "dft_test_result_2018.zip", ARCH / "dft_test_result_2018.zip", 1_097_766_184),
    J("2018-items",   "file", DFT + "dft_test_item_2018.zip",   ARCH / "dft_test_item_2018.zip",     383_516_863),
    J("2017-results", "file", DFT + "dft_test_result_2017.zip", ARCH / "dft_test_result_2017.zip", 1_082_702_159),
    J("2017-items",   "file", DFT + "dft_test_item_2017.zip",   ARCH / "dft_test_item_2017.zip",     472_618_247),
    J("2016-results", "file", DFT + "test_result_2016.txt.gz",  ARCH / "test_result_2016.txt.gz",  1_087_346_717),
    J("2016-items",   "file", DFT + "test_item_2016.txt.gz",    ARCH / "test_item_2016.txt.gz",      348_368_509),
    J("2015-results", "file", DFT + "test_result_2015.txt.gz",  ARCH / "test_result_2015.txt.gz",  1_073_118_383),
    J("2015-items",   "file", DFT + "test_item_2015.txt.gz",    ARCH / "test_item_2015.txt.gz",      347_679_783),
    # 4) extensão da amostra para 2014 -> 2005 (tamanhos = Content-Length).
    #    2005 e o 1º trimestre de 2006 são incompletos (informatização concluída em 01/04/2006, guia v5.1).
    J("2014-results", "file", DFT + "test_result_2014.txt.gz",  ARCH / "test_result_2014.txt.gz",  1_064_925_855),
    J("2014-items",   "file", DFT + "test_item_2014.txt.gz",    ARCH / "test_item_2014.txt.gz",      363_576_440),
    J("2013-results", "file", DFT + "test_result_2013.txt.gz",  ARCH / "test_result_2013.txt.gz",  1_057_588_246),
    J("2013-items",   "file", DFT + "test_item_2013.txt.gz",    ARCH / "test_item_2013.txt.gz",      363_894_002),
    J("2012-results", "file", DFT + "test_result_2012.txt.gz",  ARCH / "test_result_2012.txt.gz",  1_040_867_443),
    J("2012-items",   "file", DFT + "test_item_2012.txt.gz",    ARCH / "test_item_2012.txt.gz",      350_367_701),
    J("2011-results", "file", DFT + "test_result_2011.txt.gz",  ARCH / "test_result_2011.txt.gz",  1_039_815_549),
    J("2011-items",   "file", DFT + "test_item_2011.txt.gz",    ARCH / "test_item_2011.txt.gz",      337_981_137),
    J("2010-results", "file", DFT + "test_result_2010.txt.gz",  ARCH / "test_result_2010.txt.gz",  1_018_342_757),
    J("2010-items",   "file", DFT + "test_item_2010.txt.gz",    ARCH / "test_item_2010.txt.gz",      327_321_791),
    J("2009-results", "file", DFT + "test_result_2009.txt.gz",  ARCH / "test_result_2009.txt.gz",  1_003_146_975),
    J("2009-items",   "file", DFT + "test_item_2009.txt.gz",    ARCH / "test_item_2009.txt.gz",      323_274_994),
    J("2008-results", "file", DFT + "test_result_2008.txt.gz",  ARCH / "test_result_2008.txt.gz",    981_878_977),
    J("2008-items",   "file", DFT + "test_item_2008.txt.gz",    ARCH / "test_item_2008.txt.gz",      296_663_797),
    J("2007-results", "file", DFT + "test_result_2007.txt.gz",  ARCH / "test_result_2007.txt.gz",    961_224_180),
    J("2007-items",   "file", DFT + "test_item_2007.txt.gz",    ARCH / "test_item_2007.txt.gz",      264_205_528),
    J("2006-results", "file", DFT + "test_result_2006.txt.gz",  ARCH / "test_result_2006.txt.gz",    915_653_036),
    J("2006-items",   "file", DFT + "test_item_2006.txt.gz",    ARCH / "test_item_2006.txt.gz",      228_324_699),
    J("2005-results", "file", DFT + "test_result_2005.txt.gz",  ARCH / "test_result_2005.txt.gz",    214_038_521),
    J("2005-items",   "file", DFT + "test_item_2005.txt.gz",    ARCH / "test_item_2005.txt.gz",       49_113_318),
]

# 5) meses restantes de 2024 (fev-dez) e de 2025 (fev-dez): mesma rota zipentry dos jobs de
#    janeiro acima, um mês por entrada STORED dentro do zip anual de extracts.
#    Tamanho não verificado com HEAD antecipado (fica "?" no --list); o script
#    confia no csize lido do central directory do zip, como já faz para 2025-01-*.
JOBS += [
    J(f"{y}-{m:02d}-{kind}", "zipentry",
      S3 + f"dft_test_{'result' if kind == 'results' else 'item'}_extracts_{y}.zip",
      RAW / f"mot_{kind}_{y}{m:02d}.csv", None, entry=f"_{y}{m:02d}.csv")
    for y in (2024, 2025) for m in range(2, 13) for kind in ("results", "items")
]


# ----------------------------------------------------------------------------- util
def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg: str) -> None:
    line = f"{now_utc()} {msg}"
    print(line, flush=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


def rel(p: Path) -> str:
    return str(p.relative_to(ROOT))


def manifest_ok() -> dict[str, dict]:
    ok: dict[str, dict] = {}
    if MANIFEST.exists():
        with open(MANIFEST, newline="") as f:
            for row in csv.DictReader(f):
                if row.get("status") == "OK":
                    ok[row["dest"]] = row
    return ok


def manifest_append(row: dict) -> None:
    new = not MANIFEST.exists()
    with open(MANIFEST, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=MANIFEST_FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 24), b""):
            h.update(b)
    return h.hexdigest()


def is_done(job: dict, ok: dict[str, dict]) -> bool:
    dest = job["dest"]
    if not dest.exists():
        return False
    row = ok.get(rel(dest))
    if row is None:
        return False
    size = dest.stat().st_size
    if job["size"] and size != job["size"]:
        return False
    return str(size) == row["bytes"]


# ----------------------------------------------------------------------------- http
def _open(req):
    return urllib.request.urlopen(req, timeout=TIMEOUT)


def fetch_range(url: str, start: int, end: int) -> bytes:
    req = urllib.request.Request(url, headers={"Range": f"bytes={start}-{end}"})
    with _open(req) as r:
        if r.status != 206:
            raise IOError(f"esperado 206 Partial Content, veio {r.status}")
        data = r.read()
    if len(data) != end - start + 1:
        raise IOError(f"range incompleto: {len(data)} de {end - start + 1}")
    return data


def with_retry(fn, what: str):
    for k, wait in enumerate(BACKOFF + [None]):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 - qualquer falha de rede/IO é retentável
            if wait is None:
                raise
            log(f"RETRY {what}: tentativa {k + 1} falhou ({type(e).__name__}: {e}); aguardando {wait}s")
            time.sleep(wait)


def head_size(url: str):
    req = urllib.request.Request(url, method="HEAD")
    with _open(req) as r:
        return int(r.headers["Content-Length"]), r.headers.get("Last-Modified")


# ----------------------------------------------------------------------------- zip remoto
def zip_entries(url: str, total: int) -> list[dict]:
    """Lê o central directory de um zip remoto (suporta ZIP64) sem baixar o arquivo."""
    tail = fetch_range(url, max(0, total - 65536), total - 1)
    i = tail.rfind(b"PK\x05\x06")
    if i < 0:
        raise RuntimeError("EOCD não encontrado (o arquivo não é um zip?)")
    n_entries, cd_size, cd_off = struct.unpack("<HII", tail[i + 10:i + 20])
    if cd_off == 0xFFFFFFFF or cd_size == 0xFFFFFFFF or n_entries == 0xFFFF:
        j = tail.rfind(b"PK\x06\x06")
        if j < 0:
            raise RuntimeError("EOCD ZIP64 não encontrado")
        n_entries, cd_size, cd_off = struct.unpack("<QQQ", tail[j + 32:j + 56])
    if cd_size > 8 * 1024 * 1024:
        raise RuntimeError(f"central directory grande demais ({cd_size} B)")
    cd = fetch_range(url, cd_off, cd_off + cd_size - 1)
    out, p = [], 0
    while p + 46 <= len(cd) and cd[p:p + 4] == b"PK\x01\x02":
        (method,) = struct.unpack("<H", cd[p + 10:p + 12])
        crc, csize, usize = struct.unpack("<III", cd[p + 16:p + 28])
        nlen, elen, clen = struct.unpack("<HHH", cd[p + 28:p + 34])
        (lho,) = struct.unpack("<I", cd[p + 42:p + 46])
        name = cd[p + 46:p + 46 + nlen].decode("utf-8", "replace")
        extra = cd[p + 46 + nlen:p + 46 + nlen + elen]
        if 0xFFFFFFFF in (usize, csize, lho):
            q = 0
            while q + 4 <= len(extra):
                hid, hsz = struct.unpack("<HH", extra[q:q + 4])
                vals = extra[q + 4:q + 4 + hsz]
                if hid == 1:
                    v = 0
                    if usize == 0xFFFFFFFF:
                        usize = struct.unpack("<Q", vals[v:v + 8])[0]; v += 8
                    if csize == 0xFFFFFFFF:
                        csize = struct.unpack("<Q", vals[v:v + 8])[0]; v += 8
                    if lho == 0xFFFFFFFF:
                        lho = struct.unpack("<Q", vals[v:v + 8])[0]; v += 8
                q += 4 + hsz
        out.append({"name": name, "method": method, "crc": crc, "csize": csize, "usize": usize, "lho": lho})
        p += 46 + nlen + elen + clen
    if len(out) != n_entries:
        log(f"AVISO: central directory lista {n_entries} entradas, lidas {len(out)}")
    return out


def download_zipentry(job: dict) -> dict:
    url, dest = job["url"], job["dest"]
    total, last_mod = with_retry(lambda: head_size(url), f"HEAD {job['label']}")
    ents = with_retry(lambda: zip_entries(url, total), f"central-directory {job['label']}")
    cand = [e for e in ents if e["name"].endswith(job["entry"]) and "__MACOSX" not in e["name"]]
    if len(cand) != 1:
        raise RuntimeError(f"{len(cand)} entradas terminam com {job['entry']}: {[e['name'] for e in cand]}")
    e = cand[0]
    if e["method"] != 0:
        raise RuntimeError(f"entrada {e['name']} não está STORED (method={e['method']}); use download integral")
    lh = with_retry(lambda: fetch_range(url, e["lho"], e["lho"] + 29), f"local-header {job['label']}")
    if lh[:4] != b"PK\x03\x04":
        raise RuntimeError("local file header inválido")
    nlen, elen = struct.unpack("<HH", lh[26:30])
    ds = e["lho"] + 30 + nlen + elen
    n = e["csize"]
    if job["size"] and job["size"] != n:
        log(f"AVISO {job['label']}: tamanho esperado {job['size']} != csize {n}; usando csize do zip")
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    got, crc = 0, 0
    if part.exists():
        got = part.stat().st_size
        if got > n:
            got = 0
            part.unlink()
        else:
            with open(part, "rb") as f:
                for b in iter(lambda: f.read(1 << 24), b""):
                    crc = zlib.crc32(b, crc)
    log(f"START {job['label']} {e['name']} {n} bytes (retomando de {got})")
    t0 = time.time()
    last, got0 = t0, got
    with open(part, "ab") as f:
        while got < n:
            end = min(got + CHUNK, n) - 1
            data = with_retry(lambda: fetch_range(url, ds + got, ds + end), f"{job['label']} @ {got}")
            f.write(data)
            crc = zlib.crc32(data, crc)
            got += len(data)
            if time.time() - last >= PROGRESS_EVERY:
                last = time.time()
                rate = (got - got0) / max(last - t0, 1e-9)
                log(f"PROGRESS {job['label']} {100 * got / n:.1f}% {rate / 1e6:.2f} MB/s eta {(n - got) / max(rate, 1) / 60:.0f} min")
    if (crc & 0xFFFFFFFF) != e["crc"]:
        part.unlink()  # parcial corrompido; próxima execução recomeça do zero
        raise IOError(f"CRC-32 divergente ({crc & 0xFFFFFFFF:08x} != {e['crc']:08x}); .part descartado")
    os.replace(part, dest)
    return {"entry": e["name"], "last_modified": last_mod, "crc32_ok": "True", "seconds": round(time.time() - t0, 1)}


# ----------------------------------------------------------------------------- arquivo inteiro
def download_file(job: dict) -> dict:
    url, dest = job["url"], job["dest"]
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    got = part.stat().st_size if part.exists() else 0
    t0 = time.time()
    last_mod, total = None, None
    log(f"START {job['label']} {url.rsplit('/', 1)[-1]} esperado {job['size'] or '?'} bytes (retomando de {got})")
    for k, wait in enumerate(BACKOFF + [None]):
        try:
            headers = {"Range": f"bytes={got}-"} if got > 0 else {}
            req = urllib.request.Request(url, headers=headers)
            with _open(req) as r:
                last_mod = r.headers.get("Last-Modified")
                if r.status == 206:
                    total = int(r.headers["Content-Range"].split("/")[-1])
                    mode = "ab"
                else:
                    cl = r.headers.get("Content-Length")
                    total = int(cl) if cl else None
                    if got > 0:
                        log(f"RETRY {job['label']}: servidor ignorou Range; reiniciando do zero")
                    got, mode = 0, "wb"
                tlast, gl = time.time(), got
                denom = total or job["size"] or 0
                with open(part, mode) as f:
                    while True:
                        b = r.read(READ)
                        if not b:
                            break
                        f.write(b)
                        got += len(b)
                        if time.time() - tlast >= PROGRESS_EVERY:
                            now = time.time()
                            rate = (got - gl) / max(now - tlast, 1e-9)
                            tlast, gl = now, got
                            pct = f"{100 * got / denom:.1f}%" if denom else f"{got / 1e6:.0f} MB"
                            eta = f"eta {(denom - got) / max(rate, 1) / 60:.0f} min" if denom else ""
                            log(f"PROGRESS {job['label']} {pct} {rate / 1e6:.2f} MB/s {eta}")
            if total is not None and got != total:
                raise IOError(f"conexão encerrou com {got} de {total} bytes")
            break
        except Exception as e:  # noqa: BLE001
            if wait is None:
                raise
            log(f"RETRY {job['label']} ({type(e).__name__}: {e}); aguardando {wait}s")
            time.sleep(wait)
            got = part.stat().st_size if part.exists() else 0
    if job["size"] and got != job["size"]:
        raise IOError(f"tamanho final {got} != esperado {job['size']}")
    os.replace(part, dest)
    return {"entry": "", "last_modified": last_mod, "crc32_ok": "", "seconds": round(time.time() - t0, 1)}


# ----------------------------------------------------------------------------- fila
def run_job(job: dict) -> bool:
    try:
        info = download_zipentry(job) if job["kind"] == "zipentry" else download_file(job)
        size = job["dest"].stat().st_size
        sha = sha256_file(job["dest"])
        manifest_append({"dest": rel(job["dest"]), "url": job["url"], "entry": info["entry"], "bytes": size,
                         "sha256": sha, "crc32_ok": info["crc32_ok"], "last_modified": info["last_modified"] or "",
                         "downloaded_at_utc": now_utc(), "seconds": info["seconds"], "status": "OK"})
        log(f"OK {job['label']} {rel(job['dest'])} {size} bytes em {info['seconds']}s sha256={sha[:16]}...")
        return True
    except Exception as e:  # noqa: BLE001
        log(f"FAIL {job['label']} {type(e).__name__}: {e}")
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="mostra a fila e o estado local, sem baixar")
    ap.add_argument("--only", nargs="*", default=None, help="prefixos de rótulo a processar (ex.: 2023 2015-items)")
    a = ap.parse_args()
    ok = manifest_ok()
    jobs = [j for j in JOBS if not a.only or any(j["label"].startswith(p) for p in a.only)]
    if a.list:
        tot = 0
        for j in jobs:
            d = j["dest"]
            part = d.with_name(d.name + ".part")
            if is_done(j, ok):
                st = "OK"
            elif part.exists():
                st = f"parcial {part.stat().st_size}"
            elif d.exists():
                st = f"presente-sem-manifesto {d.stat().st_size}"
            else:
                st = "falta"
                tot += j["size"] or 0
            print(f"{j['label']:16} {j['kind']:8} {rel(d):58} esperado={str(j['size'] or '?'):>13} {st}")
        print(f"faltam ~{tot / 1e9:.2f} GB (só arquivos com tamanho conhecido)")
        return 0
    n_ok = n_fail = n_skip = 0
    for j in jobs:
        if is_done(j, ok):
            log(f"SKIP {j['label']} já íntegro ({rel(j['dest'])})")
            n_skip += 1
            continue
        if run_job(j):
            n_ok += 1
        else:
            n_fail += 1
    log(f"DONE ok={n_ok} skip={n_skip} fail={n_fail}")
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
