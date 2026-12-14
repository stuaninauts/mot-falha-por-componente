"""
Ingestão bruta -> Parquet tipado (camada `interim`), SEM limpeza nem filtro de escopo.

Cobre todos os formatos de publicação do dataset "Anonymised MOT tests and results":
  2005-2016  test_result_YYYY.txt.gz / test_item_YYYY.txt.gz   (pipe, gzip, 1 arquivo/ano)
  2017-2023  dft_test_result_YYYY.zip / dft_test_item_YYYY.zip (zip; CSV anual, trimestral ou em
             chunks; Deflate ou Deflate64; extraído com 7z)
  2024+      mot_results_YYYYMM.csv / mot_items_YYYYMM.csv     (CSV mensal dos "extracts",
             vírgula, aspas escapadas com barra invertida)
O dialeto (delimitador, aspas, escape) e as colunas presentes são detectados por arquivo e
registrados no QA. Colunas ausentes numa era viram NULL (ex.: `completed_date` só existe
em 2024+; `location_id` chama-se `mot_test_rfr_location_type_id` em 2024+).

Saída:
  data/interim/mot/results/year=YYYY/month=MM/part-0.parquet
  data/interim/mot/items/year=YYYY/month=MM/part-0.parquet
  reports/ingest/YYYY-MM.json   (QA: formato detectado, volumes por mês do arquivo inteiro,
                                 contagens, nulos, domínios)
Uso:
  uv run python -m tcc.ingest --year 2019 --month 1
  uv run python -m tcc.ingest --year 2019 --month all     # ano inteiro particionado por mês
  opções: --keep-tmp (mantém CSV extraído do zip), --force (regrava saída existente)
"""
from __future__ import annotations

import argparse
import gzip
import json
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw" / "mot"
ARCH = RAW / "archives"
INTERIM = ROOT / "data" / "interim" / "mot"
TMP = ROOT / "data" / "interim" / "tmp"
REPORTS = ROOT / "reports" / "ingest"

RESULT_COLS = ["test_id", "vehicle_id", "test_date", "test_class_id", "test_type", "test_result",
               "test_mileage", "postcode_area", "make", "model", "colour", "fuel_type",
               "cylinder_capacity", "first_use_date", "completed_date"]
ITEM_COLS = ["test_id", "rfr_id", "rfr_type_code", "location_id", "dangerous_mark", "completed_date"]
ALIASES = {"mot_test_rfr_location_type_id": "location_id"}

MACROS = """
CREATE OR REPLACE MACRO parse_date(s) AS coalesce(
    try_cast(s AS DATE),
    try_cast(try_strptime(s, '%d-%m-%Y') AS DATE),
    try_cast(try_strptime(s, '%d/%m/%Y') AS DATE),
    try_cast(try_strptime(s, '%Y-%m-%d %H:%M:%S') AS DATE),
    try_cast(try_strptime(s, '%d-%b-%Y') AS DATE));
CREATE OR REPLACE MACRO parse_ts(s) AS coalesce(
    try_cast(s AS TIMESTAMP),
    try_cast(try_strptime(s, '%Y-%m-%dT%H:%M:%S.%gZ') AS TIMESTAMP),
    try_cast(try_strptime(s, '%Y-%m-%dT%H:%M:%SZ') AS TIMESTAMP),
    try_cast(try_strptime(s, '%d-%m-%Y %H:%M:%S') AS TIMESTAMP));
"""

TYPED_RESULTS = """
    try_cast(test_id AS BIGINT)                                  AS test_id,
    try_cast(vehicle_id AS BIGINT)                               AS vehicle_id,
    parse_date(test_date)                                        AS test_date,
    nullif(trim(test_class_id), '')                              AS test_class_id,
    nullif(trim(test_type), '')                                  AS test_type,
    nullif(trim(test_result), '')                                AS test_result,
    try_cast(try_cast(test_mileage AS DOUBLE) AS BIGINT)         AS test_mileage,
    nullif(trim(postcode_area), '')                              AS postcode_area,
    nullif(trim(make), '')                                       AS make,
    nullif(trim(model), '')                                      AS model,
    nullif(trim(colour), '')                                     AS colour,
    nullif(trim(fuel_type), '')                                  AS fuel_type,
    try_cast(try_cast(cylinder_capacity AS DOUBLE) AS BIGINT)    AS cylinder_capacity,
    parse_date(first_use_date)                                   AS first_use_date,
    parse_ts(completed_date)                                     AS completed_date,
    source_file
"""
TYPED_ITEMS = """
    try_cast(test_id AS BIGINT)                                  AS test_id,
    try_cast(rfr_id AS BIGINT)                                   AS rfr_id,
    nullif(trim(rfr_type_code), '')                              AS rfr_type_code,
    try_cast(try_cast(location_id AS DOUBLE) AS BIGINT)          AS location_id,
    nullif(trim(dangerous_mark), '')                             AS dangerous_mark,
    parse_ts(completed_date)                                     AS completed_date,
    source_file
"""


@dataclass
class Fmt:
    delim: str
    quote: str
    escape: str
    columns: list


@dataclass
class Sources:
    kind: str
    results: list
    items: list
    tmpdir: Path | None


# ----------------------------------------------------------------------------- localizar / extrair
def _csvs(d: Path) -> list:
    return sorted(p for p in d.rglob("*") if p.is_file() and p.suffix.lower() in (".csv", ".txt")
                  and "__MACOSX" not in p.parts and not p.name.startswith("._"))


def extract_zip(zp: Path, out: Path) -> list:
    if not (out.exists() and _csvs(out)):
        out.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["7z", "x", "-y", "-bsp0", f"-o{out}", str(zp)],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"7z falhou em {zp.name} (rc={r.returncode}): {r.stdout[-1500:]}")
    files = _csvs(out)
    if not files:
        raise RuntimeError(f"nenhum CSV dentro de {zp.name}")
    return files


def locate(year: int, month: int | None) -> Sources:
    if year >= 2024:
        if month is None:
            raise ValueError("para 2024+ informe um mês (os extracts são mensais)")
        r = RAW / f"mot_results_{year}{month:02d}.csv"
        i = RAW / f"mot_items_{year}{month:02d}.csv"
        for p in (r, i):
            if not p.exists():
                raise FileNotFoundError(p)
        return Sources("monthly-csv", [r], [i], None)
    if year <= 2016:
        r = ARCH / f"test_result_{year}.txt.gz"
        i = ARCH / f"test_item_{year}.txt.gz"
        for p in (r, i):
            if not p.exists():
                raise FileNotFoundError(p)
        return Sources("annual-gz", [r], [i], None)
    rz = ARCH / f"dft_test_result_{year}.zip"
    iz = ARCH / f"dft_test_item_{year}.zip"
    for p in (rz, iz):
        if not p.exists():
            raise FileNotFoundError(p)
    tmp = TMP / str(year)
    return Sources("annual-zip", extract_zip(rz, tmp / "results"), extract_zip(iz, tmp / "items"), tmp)


# ----------------------------------------------------------------------------- dialeto
def _head(p: Path, n: int) -> bytes:
    op = gzip.open if p.suffix == ".gz" else open
    with op(p, "rb") as f:
        return f.read(n)


def _contains(p: Path, needle: bytes, limit: int = 4 * 1024 * 1024 * 1024) -> bool:
    """Procura `needle` no arquivo inteiro (até `limit` bytes descompactados), em streaming."""
    op = gzip.open if p.suffix == ".gz" else open
    tail = b""
    seen = 0
    with op(p, "rb") as f:
        while seen < limit:
            b = f.read(64 * 1024 * 1024)
            if not b:
                break
            if needle in tail + b:
                return True
            tail = b[-len(needle):]
            seen += len(b)
    return False


def sniff(p: Path) -> Fmt:
    head = _head(p, 64 * 1024 * 1024)
    first = head.split(b"\n", 1)[0].decode("utf-8", "replace").strip().lstrip("﻿")
    delim = "|" if first.count("|") >= first.count(",") else ","
    cols = [c.strip().strip('"').strip().lower() for c in first.split(delim)]
    quote = '"' if (delim == "," or head.count(b'"') > 0) else ""
    # o escape "\"" (estilo MySQL) pode aparecer só depois de centenas de MB (2020: linha 609.235);
    # por isso a busca cobre o arquivo inteiro, não só a cabeça
    escape = "\\" if (head.count(b'\\"') > 0 or _contains(p, b'\\"')) else '"'
    return Fmt(delim, quote, escape, cols)


def merge_fmt(fmts: list) -> Fmt:
    delims = {f.delim for f in fmts}
    if len(delims) != 1:
        raise RuntimeError(f"delimitadores mistos no mesmo conjunto: {delims}")
    quote = '"' if any(f.quote for f in fmts) else ""
    escape = "\\" if any(f.escape == "\\" for f in fmts) else '"'
    cols = sorted({c for f in fmts for c in f.columns})
    return Fmt(delims.pop(), quote, escape, cols)


def read_csv_expr(paths: list, fmt: Fmt, lenient: bool = False) -> str:
    q = f"quote='{fmt.quote}'" if fmt.quote else "quote=''"
    common = (f"delim='{fmt.delim}', {q}, escape='{fmt.escape}', header=true, all_varchar=true, "
              f"filename=true, strict_mode=false, max_line_size=4000000")
    if not lenient:
        files = ", ".join("'" + str(p).replace("'", "''") + "'" for p in paths)
        return f"read_csv([{files}], {common}, union_by_name=true)"
    # modo tolerante: store_rejects não é compatível com union_by_name na forma de lista,
    # então cada arquivo é lido separadamente e unido por nome de coluna
    scans = [f"SELECT * FROM read_csv('{str(p).replace(chr(39), chr(39) * 2)}', {common}, "
             f"ignore_errors=true, store_rejects=true, rejects_limit=10000000)" for p in paths]
    return "(" + " UNION ALL BY NAME ".join(scans) + ")"


def std_select(present: set, unified: list, aliases: dict) -> str:
    exprs = []
    for c in unified:
        src = c if c in present else next((a for a, t in aliases.items() if t == c and a in present), None)
        exprs.append(f'"{src}" AS {c}' if src else f"NULL::VARCHAR AS {c}")
    exprs.append("filename AS source_file")
    return ", ".join(exprs)


# ----------------------------------------------------------------------------- carga
def _views(con, name: str, paths: list, unified: list, typed: str, lenient: bool):
    fmt = merge_fmt([sniff(p) for p in paths])
    con.execute(f"CREATE OR REPLACE VIEW raw_{name} AS SELECT * FROM {read_csv_expr(paths, fmt, lenient)}")
    present = {r[0].lower() for r in con.execute(f"DESCRIBE raw_{name}").fetchall()}
    con.execute(f"CREATE OR REPLACE VIEW std_{name} AS SELECT {std_select(present, unified, ALIASES)} FROM raw_{name}")
    con.execute(f"CREATE OR REPLACE VIEW typed_{name} AS SELECT {typed} FROM std_{name}")
    return fmt, present


def _rejects(con) -> int:
    try:
        return con.execute("SELECT count(DISTINCT (scan_id, file_id, line)) FROM reject_errors").fetchone()[0]
    except duckdb.Error:
        return 0


def _volume_with_fallback(con, name: str, paths: list, unified: list, typed: str, sql: str):
    """Roda `sql` sobre typed_<name>; se o parser estrito falhar, recria as views em modo leniente."""
    fmt, present = _views(con, name, paths, unified, typed, lenient=False)
    try:
        rows = con.execute(sql).fetchall()
        return fmt, present, rows, False, 0
    except duckdb.Error as e:
        print(f"AVISO {name}: leitura estrita falhou ({str(e)[:300]}); repetindo com ignore_errors/store_rejects",
              flush=True)
        fmt, present = _views(con, name, paths, unified, typed, lenient=True)
        rows = con.execute(sql).fetchall()
        return fmt, present, rows, True, _rejects(con)


def _month_bounds(year: int, month: int):
    y2, m2 = (year + 1, 1) if month == 12 else (year, month + 1)
    return f"DATE '{year}-{month:02d}-01'", f"DATE '{y2}-{m2:02d}-01'"


def _out(kind: str, year: int, month: int) -> Path:
    return INTERIM / kind / f"year={year}" / f"month={month:02d}" / "part-0.parquet"


def qa_results(con, path: Path) -> dict:
    q = lambda s: con.execute(s.replace("{p}", str(path))).fetchall()  # noqa: E731
    one = q("""SELECT count(*), count(DISTINCT test_id), count(DISTINCT vehicle_id),
                      count(*) FILTER (WHERE test_id IS NULL), count(*) FILTER (WHERE vehicle_id IS NULL),
                      count(*) FILTER (WHERE test_date IS NULL), count(*) FILTER (WHERE first_use_date IS NULL),
                      count(*) FILTER (WHERE test_mileage IS NULL), count(*) FILTER (WHERE test_mileage = 0),
                      count(*) FILTER (WHERE completed_date IS NOT NULL),
                      min(test_date)::VARCHAR, max(test_date)::VARCHAR,
                      min(first_use_date)::VARCHAR, max(first_use_date)::VARCHAR,
                      count(*) FILTER (WHERE make = 'UNCLASSIFIED'), count(*) FILTER (WHERE postcode_area = 'XX'),
                      approx_quantile(test_mileage, 0.5) FILTER (WHERE test_mileage > 0)
               FROM read_parquet('{p}')""")[0]
    keys = ["rows", "test_id_distinct", "vehicle_id_distinct", "test_id_null", "vehicle_id_null", "test_date_null",
            "first_use_date_null", "test_mileage_null", "test_mileage_zero", "completed_date_notnull",
            "test_date_min", "test_date_max", "first_use_date_min", "first_use_date_max", "make_unclassified",
            "postcode_xx", "test_mileage_median_gt0"]
    d = dict(zip(keys, one))
    d["by_class"] = q("SELECT test_class_id, count(*) FROM read_parquet('{p}') GROUP BY 1 ORDER BY 2 DESC")
    d["by_type_result"] = q("SELECT test_type, test_result, count(*) FROM read_parquet('{p}') GROUP BY 1,2 ORDER BY 3 DESC")
    d["by_fuel_type"] = q("SELECT fuel_type, count(*) FROM read_parquet('{p}') GROUP BY 1 ORDER BY 2 DESC LIMIT 25")
    d["dup_vehicle_date_nt_cl4"] = q("""SELECT count(*) FROM (SELECT vehicle_id, test_date FROM read_parquet('{p}')
                                        WHERE test_class_id='4' AND test_type='NT' GROUP BY 1,2 HAVING count(*)>1)""")[0][0]
    return d


def qa_items(con, path: Path, results_path: Path) -> dict:
    q = lambda s: con.execute(s.replace("{p}", str(path)).replace("{r}", str(results_path))).fetchall()  # noqa: E731
    one = q("""SELECT count(*), count(DISTINCT test_id), count(*) FILTER (WHERE rfr_id IS NULL),
                      count(*) FILTER (WHERE location_id IS NULL), count(*) FILTER (WHERE location_id = 1),
                      count(*) FILTER (WHERE dangerous_mark IS NOT NULL), min(rfr_id), max(rfr_id),
                      count(*) FILTER (WHERE rfr_id < 20000), count(*) FILTER (WHERE rfr_id >= 20000),
                      count(*) FILTER (WHERE completed_date IS NOT NULL)
               FROM read_parquet('{p}')""")[0]
    keys = ["rows", "test_id_distinct", "rfr_id_null", "location_null", "location_eq1", "dangerous_mark_notnull",
            "rfr_id_min", "rfr_id_max", "rfr_id_lt_20000", "rfr_id_ge_20000", "completed_date_notnull"]
    d = dict(zip(keys, one))
    d["by_type_code"] = q("SELECT rfr_type_code, count(*) FROM read_parquet('{p}') GROUP BY 1 ORDER BY 2 DESC")
    d["by_dangerous_mark"] = q("SELECT dangerous_mark, count(*) FROM read_parquet('{p}') GROUP BY 1 ORDER BY 2 DESC")
    d["results_F_without_item_F"] = q("""SELECT count(*) FROM read_parquet('{r}') r WHERE test_result='F'
        AND NOT EXISTS (SELECT 1 FROM read_parquet('{p}') i WHERE i.test_id=r.test_id AND i.rfr_type_code='F')""")[0][0]
    d["results_without_items"] = q("""SELECT count(*) FROM read_parquet('{r}') r
        WHERE NOT EXISTS (SELECT 1 FROM read_parquet('{p}') i WHERE i.test_id=r.test_id)""")[0][0]
    return d


def ingest(year: int, month: int | None, keep_tmp: bool = False, force: bool = False) -> dict:
    t_start = time.time()
    months = list(range(1, 13)) if month is None else [month]
    if not force and all(_out("results", year, m).exists() and _out("items", year, m).exists() for m in months):
        print(f"SKIP {year}: saída já existe para {months} (use --force)", flush=True)
        return {}
    src = locate(year, month)
    REPORTS.mkdir(parents=True, exist_ok=True)
    (TMP / "duckdb").mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("SET threads=16; SET memory_limit='20GB'; SET preserve_insertion_order=false;")
    con.execute(f"SET temp_directory='{TMP / 'duckdb'}'")
    con.execute(MACROS)
    qa: dict = {"year": year, "months": months, "kind": src.kind, "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    # -------- results: volume por mês do(s) arquivo(s) inteiro(s) + parquet do(s) mês(es) pedido(s)
    t0 = time.time()
    fmt_r, present_r, vol, lenient_r, rej_r = _volume_with_fallback(
        con, "results", src.results, RESULT_COLS, TYPED_RESULTS,
        "SELECT year(test_date), month(test_date), count(*) FROM typed_results GROUP BY 1,2 ORDER BY 1,2")
    qa["results"] = {"files": [str(p.relative_to(ROOT)) for p in src.results], "format": asdict(fmt_r),
                     "columns_present": sorted(present_r - {"filename"}), "lenient": lenient_r, "rejected_rows": rej_r,
                     "volume_by_month": vol, "rows_total": sum(v[2] for v in vol),
                     "rows_date_null": sum(v[2] for v in vol if v[0] is None), "seconds_scan": round(time.time() - t0, 1)}
    if month is None:
        con.execute(f"""COPY (SELECT *, year(test_date) AS year, lpad(month(test_date)::VARCHAR, 2, '0') AS month
                              FROM typed_results WHERE test_date IS NOT NULL)
                        TO '{INTERIM / 'results'}' (FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY (year, month),
                        OVERWRITE_OR_IGNORE, FILENAME_PATTERN 'part-{{i}}')""")
    else:
        lo, hi = _month_bounds(year, month)
        out_r = _out("results", year, month)
        out_r.parent.mkdir(parents=True, exist_ok=True)
        con.execute(f"""COPY (SELECT * FROM typed_results WHERE test_date >= {lo} AND test_date < {hi}
                              ORDER BY vehicle_id, test_date, test_id)
                        TO '{out_r}' (FORMAT PARQUET, COMPRESSION ZSTD)""")

    # -------- items: só os do(s) mês(es) (semi-join com os results já gravados)
    t0 = time.time()
    fmt_i, present_i, tot, lenient_i, rej_i = _volume_with_fallback(
        con, "items", src.items, ITEM_COLS, TYPED_ITEMS, "SELECT count(*), count(*) FILTER (WHERE test_id IS NULL) FROM typed_items")
    qa["items"] = {"files": [str(p.relative_to(ROOT)) for p in src.items], "format": asdict(fmt_i),
                   "columns_present": sorted(present_i - {"filename"}), "lenient": lenient_i, "rejected_rows": rej_i,
                   "rows_total": tot[0][0], "rows_test_id_null": tot[0][1], "seconds_scan": round(time.time() - t0, 1)}
    if month is None:
        glob_r = str(INTERIM / "results" / f"year={year}" / "*" / "*.parquet")
        con.execute(f"""COPY (SELECT t.*, r.year, lpad(r.month::VARCHAR, 2, '0') AS month
                              FROM typed_items t JOIN (SELECT test_id, year, month FROM read_parquet('{glob_r}', hive_partitioning=true)) r
                              USING (test_id))
                        TO '{INTERIM / 'items'}' (FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY (year, month),
                        OVERWRITE_OR_IGNORE, FILENAME_PATTERN 'part-{{i}}')""")
    else:
        out_i = _out("items", year, month)
        out_i.parent.mkdir(parents=True, exist_ok=True)
        con.execute(f"""COPY (SELECT * FROM typed_items WHERE test_id IN (SELECT test_id FROM read_parquet('{out_r}'))
                              ORDER BY test_id, rfr_id)
                        TO '{out_i}' (FORMAT PARQUET, COMPRESSION ZSTD)""")

    # -------- QA por mês gravado
    qa["per_month"] = {}
    for m in months:
        pr, pi = _out("results", year, m), _out("items", year, m)
        if month is None:  # PARTITION_BY grava part-0.parquet dentro da pasta da partição
            cand = sorted(pr.parent.glob("*.parquet")) if pr.parent.exists() else []
            pr = cand[0] if cand else pr
            cand = sorted(pi.parent.glob("*.parquet")) if pi.parent.exists() else []
            pi = cand[0] if cand else pi
        if pr.exists() and pi.exists():
            qa["per_month"][f"{m:02d}"] = {"results": qa_results(con, pr), "items": qa_items(con, pi, pr),
                                           "parquet_bytes": {"results": pr.stat().st_size, "items": pi.stat().st_size}}
    qa["seconds_total"] = round(time.time() - t_start, 1)
    tag = "all" if month is None else f"{month:02d}"
    with open(REPORTS / f"{year}-{tag}.json", "w") as f:
        json.dump(qa, f, indent=1, default=str, ensure_ascii=False)
    if src.tmpdir and not keep_tmp:
        shutil.rmtree(src.tmpdir, ignore_errors=True)
    for m, d in qa["per_month"].items():
        print(f"INGEST_OK {year}-{m} results={d['results']['rows']} items={d['items']['rows']} "
              f"({qa['seconds_total']}s; lenient={lenient_r or lenient_i}; rejects={rej_r + rej_i})", flush=True)
    return qa


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--month", default="1", help="1-12 ou 'all' (só para fontes anuais)")
    ap.add_argument("--keep-tmp", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    month = None if a.month == "all" else int(a.month)
    try:
        ingest(a.year, month, a.keep_tmp, a.force)
        return 0
    except Exception as e:  # noqa: BLE001
        print(f"INGEST_FAIL {a.year}-{a.month} {type(e).__name__}: {e}", flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
