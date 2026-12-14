"""Crosswalk da árvore de defeitos legada (até 19/05/2018) para os subsistemas da Diretiva 2014/45/UE.

Unidade: a **folha legada** = um `rfr_id` de classe 4 da árvore legada (seções 501-5800 e 9000) ou do grupo 10000
(*Non-component advisories*) usado na era legada. Alvo: o **subsistema** da árvore da Diretiva (ids >= 20000), que é
o nível 2 da árvore `item_group` (filho direto de uma seção), como nas demais etapas do projeto.

Regra (determinística, sem olhar taxa de falha):
  1. Se a folha tem regra própria (`scope=rfr`) na tabela `crosswalk_2018_curado.csv`, vale essa.
  2. Senão, sobe do nó pai da folha (`test_item_id`) até a raiz e usa a regra de nó (`scope=node`) mais próxima.
  3. Sem regra no caminho -> grau `sem_regra` (lacuna da tabela). `used_gaps` lista as folhas usadas nesse estado, e
     `scripts/crosswalk_2018.py map` e `cover` saem com código 3 se houver alguma.
Regra de nó no nível de SEÇÃO é proibida, salvo as de ALLOWED_SECTION_RULES (justificadas lá e na nota do CSV):
uma regra de seção pegaria calada qualquer folha sem regra mais específica.
Cada regra traz um grau de confiança (GRAUS) e, se ambígua, os subsistemas candidatos. A folha ambígua recebe um
subsistema primário e é sinalizada, nunca descartada.

Checagem independente (não decide nada): similaridade TF-IDF entre o texto da folha legada e os textos das folhas da
UE; o subsistema da folha UE mais parecida vai numa coluna ao lado, para revisão das discordâncias.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

CURADO = Path(__file__).with_name("crosswalk_2018_curado.csv")

# ordem = do mais para o menos confiável
GRAUS = ("exato", "provavel", "ambiguo", "sem_correspondente")
SEM_REGRA = "sem_regra"
EU_MIN_ID = 20000
NON_COMPONENT = 10000  # grupo "Non-component advisories": mesmo código nas duas eras

# Regras de nó permitidas no nível de seção (nível 1). Cada uma exige nota no CSV começando por SECTION_NOTE.
ALLOWED_SECTION_RULES = {
    501: "Towbars: a seção inteira (engate ajustável, removível, giratório, engate e estrutura do veículo) é um só "
         "componente, e o subsistema UE Towbar tem os mesmos nós, inclusive 'Vehicle structure'",
    NON_COMPONENT: "Non-component advisories: não tem subnós; é a identidade (mesmo grupo nas duas eras)",
}
SECTION_NOTE = "regra de seção permitida:"


@dataclass(frozen=True)
class Node:
    id: int
    parent: int | None
    name: str


@dataclass
class Tree:
    """Árvore `item_group` de uma classe. `section` = nível 1 (filho da raiz 0); `subsystem` = nível 2."""
    nodes: dict[int, Node]
    depth: dict[int, int] = field(default_factory=dict)

    @classmethod
    def build(cls, rows) -> "Tree":
        nodes = {int(i): Node(int(i), None if p is None else int(p), n) for i, p, n in rows}
        t = cls(nodes)
        for i in nodes:
            t.depth[i] = len(t.ancestors(i)) - 1
        return t

    def ancestors(self, i: int) -> list[int]:
        """Do próprio nó até a raiz (inclusive). Protege contra ciclo."""
        out, seen = [], set()
        while i is not None and i in self.nodes and i not in seen:
            out.append(i)
            seen.add(i)
            if i == 0:
                break
            i = self.nodes[i].parent
        return out

    def section(self, i: int) -> int | None:
        a = self.ancestors(i)
        return a[-2] if len(a) >= 2 and a[-1] == 0 else None

    def subsystem(self, i: int) -> int | None:
        """Nível 2 do caminho; se o nó é uma seção (nível 1), a própria seção (= coalesce(n2, n1))."""
        a = self.ancestors(i)
        if len(a) < 2 or a[-1] != 0:
            return None
        return a[-3] if len(a) >= 3 else a[-2]

    def path(self, i: int) -> str:
        return " > ".join(self.nodes[j].name for j in reversed(self.ancestors(i)) if j != 0)

    def is_eu_subsystem(self, i: int) -> bool:
        """Alvo válido: nó de nível 2 de uma seção da UE, ou o grupo 10000 (fora dos subsistemas nas duas eras)."""
        if i == NON_COMPONENT:
            return i in self.nodes
        s = self.section(i)
        return s is not None and s >= EU_MIN_ID and self.depth.get(i) == 2


@dataclass(frozen=True)
class Rule:
    scope: str            # "node" | "rfr"
    legacy_id: int
    legacy_name: str
    eu_subsystem_id: int | None
    eu_subsystem_name: str
    grade: str
    candidates: tuple[int, ...]
    note: str


def load_rules(path: Path = CURADO) -> dict[tuple[str, int], Rule]:
    rules: dict[tuple[str, int], Rule] = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for n, r in enumerate(csv.DictReader(fh), start=2):
            key = (r["scope"].strip(), int(r["legacy_id"]))
            if key[0] not in ("node", "rfr"):
                raise ValueError(f"linha {n}: scope inválido {key[0]!r}")
            if key in rules:
                raise ValueError(f"linha {n}: regra duplicada {key}")
            eu = r["eu_subsystem_id"].strip()
            cands = tuple(int(x) for x in r["candidates"].split(";") if x.strip())
            rules[key] = Rule(key[0], key[1], r["legacy_name"].strip(), int(eu) if eu else None,
                              r["eu_subsystem_name"].strip(), r["grade"].strip(), cands, r["note"].strip())
    return rules


def validate_rules(rules: dict[tuple[str, int], Rule], tree: Tree, rfr_desc: dict[int, str]) -> list[str]:
    """Erros de consistência da tabela contra as lookups. Lista vazia = ok.

    Confere o nome gravado ao lado de cada id (pega id digitado errado), o alvo ser subsistema da UE, e a coerência
    entre grau, alvo e candidatos.
    """
    errs = []
    for (scope, lid), r in rules.items():
        tag = f"{scope} {lid}"
        if r.grade not in GRAUS:
            errs.append(f"{tag}: grau inválido {r.grade!r}")
        if scope == "node":
            if lid not in tree.nodes:
                errs.append(f"{tag}: nó inexistente")
            else:
                if tree.nodes[lid].name.strip().lower() != r.legacy_name.lower():
                    errs.append(f"{tag}: nome {r.legacy_name!r} != lookup {tree.nodes[lid].name!r}")
                if tree.depth.get(lid) == 1:
                    if lid not in ALLOWED_SECTION_RULES:
                        errs.append(f"{tag}: regra no nível de seção fora de ALLOWED_SECTION_RULES")
                    elif not r.note.lower().startswith(SECTION_NOTE):
                        errs.append(f"{tag}: regra de seção sem nota começando por {SECTION_NOTE!r}")
        else:
            d = rfr_desc.get(lid)
            if d is None:
                errs.append(f"{tag}: rfr inexistente")
            elif not d.strip().lower().startswith(r.legacy_name.lower()):
                errs.append(f"{tag}: {r.legacy_name!r} não é prefixo de {d!r}")
        if r.grade == "sem_correspondente":
            if r.eu_subsystem_id is not None:
                errs.append(f"{tag}: sem_correspondente não leva alvo")
            continue
        if r.eu_subsystem_id is None:
            errs.append(f"{tag}: falta alvo")
            continue
        if not tree.is_eu_subsystem(r.eu_subsystem_id):
            errs.append(f"{tag}: alvo {r.eu_subsystem_id} não é subsistema da UE")
        elif tree.nodes[r.eu_subsystem_id].name.strip().lower() != r.eu_subsystem_name.lower():
            errs.append(f"{tag}: nome do alvo {r.eu_subsystem_name!r} != {tree.nodes[r.eu_subsystem_id].name!r}")
        if r.grade == "ambiguo" and not r.candidates:
            errs.append(f"{tag}: ambíguo sem candidatos")
        for c in r.candidates:
            if not tree.is_eu_subsystem(c):
                errs.append(f"{tag}: candidato {c} não é subsistema da UE")
            if c == r.eu_subsystem_id:
                errs.append(f"{tag}: candidato repete o alvo")
    return errs


@dataclass(frozen=True)
class Leaf:
    rfr_id: int
    test_item_id: int


def resolve(leaf: Leaf, tree: Tree, rules: dict[tuple[str, int], Rule]) -> tuple[Rule | None, str]:
    """(regra aplicada, origem); origem é 'rfr' ou 'node:<id>' ou '' quando não há regra."""
    r = rules.get(("rfr", leaf.rfr_id))
    if r is not None:
        return r, "rfr"
    for a in tree.ancestors(leaf.test_item_id):
        r = rules.get(("node", a))
        if r is not None:
            return r, f"node:{a}"
    return None, ""


def map_leaves(leaves: list[Leaf], tree: Tree, rules: dict[tuple[str, int], Rule]) -> list[dict]:
    out = []
    for lf in leaves:
        r, via = resolve(lf, tree, rules)
        out.append({
            "rfr_id": lf.rfr_id,
            "legacy_test_item_id": lf.test_item_id,
            "legacy_section_id": tree.section(lf.test_item_id),
            "eu_subsystem_id": r.eu_subsystem_id if r else None,
            "grade": r.grade if r else SEM_REGRA,
            "candidates": ";".join(map(str, r.candidates)) if r else "",
            "rule": via,
            "note": r.note if r else "",
        })
    return out


def used_gaps(mapping: list[dict]) -> list[int]:
    """rfr_id das folhas USADAS (n_items_legacy_era > 0) que ficaram sem regra. Não vazio = tabela incompleta."""
    return sorted(int(m["rfr_id"]) for m in mapping
                  if m["grade"] == SEM_REGRA and int(m.get("n_items_legacy_era") or 0) > 0)


def weighted_share(mapping: list[dict], pred, keep=None, weight: str = "n_items_legacy_era") -> float:
    """% do peso (itens da era legada) das linhas em que `pred(linha)` vale, entre as que passam em `keep`."""
    tot = hit = 0
    for m in mapping:
        if keep is not None and not keep(m):
            continue
        w = int(m[weight] or 0)
        tot += w
        hit += w if pred(m) else 0
    return 100 * hit / tot if tot else 0.0


def tfidf_disagrees(m: dict) -> bool:
    return str(m["tfidf_agrees"]) not in ("True", "true", "1")


def outside_non_component(m: dict) -> bool:
    return str(m["legacy_section_id"]) != str(NON_COMPONENT)


def coverage(mapping: list[dict], counts: list[tuple[int, int, int]]) -> list[dict]:
    """Cobertura por ano e grau.

    `counts`: (ano, rfr_id, n_itens) só das folhas legadas. Devolve, por (ano, grau): folhas usadas, itens, e as
    proporções sobre o total do ano. Folha usada = n_itens > 0 no ano. `rfr_id` fora do mapeamento conta como
    'sem_lookup'.
    """
    grade = {m["rfr_id"]: m["grade"] for m in mapping}
    agg: dict[tuple[int, str], list[int]] = {}
    tot: dict[int, list[int]] = {}
    for y, rfr, n in counts:
        if n <= 0:
            continue
        g = grade.get(rfr, "sem_lookup")
        a = agg.setdefault((y, g), [0, 0])
        a[0] += 1
        a[1] += n
        t = tot.setdefault(y, [0, 0])
        t[0] += 1
        t[1] += n
    return [{"year": y, "grade": g, "leaves": v[0], "items": v[1],
             "pct_leaves": 100 * v[0] / tot[y][0], "pct_items": 100 * v[1] / tot[y][1]}
            for (y, g), v in sorted(agg.items())]


def tfidf_top(legacy_texts: list[str], eu_texts: list[str]):
    """Para cada texto legado: (índice da folha UE mais similar, similaridade do cosseno)."""
    import numpy as np
    from sklearn.feature_extraction.text import TfidfVectorizer

    v = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words="english")
    v.fit(legacy_texts + eu_texts)
    s = (v.transform(legacy_texts) @ v.transform(eu_texts).T).toarray()
    j = s.argmax(axis=1)
    return j, s[np.arange(len(legacy_texts)), j]
