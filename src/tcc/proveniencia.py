"""Proveniência das saídas: de que versão do código saiu cada número.

Uso num script que grava resultado em reports/:

    from tcc.proveniencia import metadados
    resumo = {"taxa": ..., **metadados(__file__)}

Grava o commit do código, se havia alteração não commitada em scripts/ ou src/ na hora
(sem isso, o commit registrado mente), a branch, o script e a data. Serve para saber, depois de uma
correção no código, quais números saíram da versão anterior.

O git é consultado a partir da pasta do SCRIPT, não deste módulo.
"""
from __future__ import annotations

import subprocess
from datetime import datetime, timezone
from pathlib import Path


def _git(cwd: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)
        return r.stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError, NotADirectoryError):
        return None


def metadados(script: str | Path) -> dict:
    s = Path(script).resolve()
    cwd = s.parent
    topo = _git(cwd, "rev-parse", "--show-toplevel")
    sujo = _git(cwd, "status", "--porcelain", "--", ":/scripts", ":/src") if topo else None
    try:
        rel = str(s.relative_to(topo)) if topo else s.name
    except ValueError:
        rel = s.name
    return {
        "commit": _git(cwd, "rev-parse", "HEAD") if topo else None,
        "codigo_nao_commitado": (sujo != "") if sujo is not None else None,
        "branch": _git(cwd, "rev-parse", "--abbrev-ref", "HEAD") if topo else None,
        "script": rel,
        "gerado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
