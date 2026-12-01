"""Part 5 — Build a knowledge graph in three layers.

  (a) deterministic  free, exact, from crawl metadata (no LLM):
        Page -IN_SECTION-> Section        Page -NEXT-> Page        Page -LINKS_TO-> Page
        Page -MENTIONS-> Symbol           Symbol -MEMBER_OF-> Object (Chart.load -> Chart)
  (b) llm            ontology-constrained triple extraction, one call per page (strong model):
        only ENTITY_TYPES and RELATIONS below are accepted; every triple must carry an evidence
        quote that really occurs in the page (cheap anti-hallucination check)
  (c) derived        computed from (a)+(b): Entity -MENTIONED_IN-> Page, Page -RELATED-> Page
  (stretch) similar  Entity -SIMILAR_TO-> Entity of the same type that co-occur on the same pages

    python -m kb.graph_build --no-llm      # layer (a) only, instant
    python -m kb.graph_build               # all layers (~110 strong calls, cached)

Outputs: out/graph.json (node-link), out/graph.graphml (Gephi/yEd), out/triples.jsonl.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from itertools import combinations

import networkx as nx

from . import config, llm
from .crawl import load_pages

ENTITY_TYPES = ["Feature", "Method", "Option", "Event", "Library", "Mode", "Component", "Value"]
RELATIONS = {
    "REQUIRES": "X needs Y to work (dependency, prerequisite, call order)",
    "CONFIGURED_BY": "X is controlled or enabled by option/method Y",
    "DEFAULT_IS": "the default value or behaviour of X is Y",
    "ALTERNATIVE_TO": "Y can be used instead of X",
    "REPLACED_BY": "X was removed or deprecated and Y replaces it",
    "INCOMPATIBLE_WITH": "X does not work together with Y, or is ignored while Y is active",
    "IGNORES": "X does not take Y into account",
    "PART_OF": "X is a sub-feature or component of Y",
}
TRIPLE_FILE = config.OUT / "triples.jsonl"

EXTRACT_SYSTEM = f"""You extract a knowledge graph from one page of the Graph Nexus JavaScript SDK docs.
Allowed entity types: {", ".join(ENTITY_TYPES)}.
Allowed relations (use ONLY these):
{chr(10).join(f"- {r}: {d}" for r, d in RELATIONS.items())}
Reply with a JSON array and nothing else. Each item:
{{"head": "...", "head_type": "...", "relation": "...", "tail": "...", "tail_type": "...",
  "evidence": "<verbatim quote from the page, at most 25 words>"}}
Rules: at most 12 triples, most important first. Use canonical names: API calls as written in the
docs without parentheses (chart.layout, GraphNexus.mode), options by name (selfLinks), features by
their page name (map mode, 3D view, PDF export). Skip anything not stated on the page."""


# -------------------------------------------------------------------- helpers
def canon(name: str) -> str:
    """Normalise an entity name to a node id: 'Chart.layout()' -> 'chart.layout'."""
    name = re.sub(r"[`'\"]", "", name).strip()
    name = re.sub(r"\(.*?\)$", "", name).strip()
    return re.sub(r"\s+", " ", name).lower()


def evidence_ok(evidence: str, page_text: str, min_overlap: float = 0.7) -> bool:
    """True if the quote really comes from the page: exact substring (whitespace/case-insensitive)
    or at least `min_overlap` of its words appear in the page."""
    norm = lambda s: re.sub(r"\s+", " ", s.lower()).strip()
    ev, page = norm(evidence), norm(page_text)
    if len(ev) < 8:
        return False
    if ev in page:
        return True
    words = re.findall(r"[a-z0-9.]+", ev)
    page_words = set(re.findall(r"[a-z0-9.]+", page))
    return bool(words) and sum(w in page_words for w in words) / len(words) >= min_overlap


# ------------------------------------------------------------------ (a) layer
def deterministic_layer(g: nx.MultiDiGraph, pages: list[dict]) -> None:
    """Add Page, Section, Symbol and Object nodes and the five deterministic edge types.

    Node ids: "page:<slug>", "section:<name>", "sym:<Chart.load>", "obj:<Chart>".
    Node attributes: type (Page/Section/Symbol/Object), label; pages also get title and section.
    Edge attributes: relation, layer="deterministic", source=<page slug or "api">.
    Only add NEXT / LINKS_TO edges to pages that exist in `pages`.
    """
    known = {page["slug"] for page in pages}
    memberships = set()
    for page in pages:
        slug, section = page["slug"], page["section"]
        node, category = f"page:{slug}", f"section:{section}"
        g.add_node(node, type="Page", label=page["title"], title=page["title"], section=section)
        g.add_node(category, type="Section", label=section)
        attrs = {"layer": "deterministic", "source": slug}
        g.add_edge(node, category, relation="IN_SECTION", **attrs)
        if page.get("next") in known:
            g.add_edge(node, f"page:{page['next']}", relation="NEXT", **attrs)
        for link in dict.fromkeys(page.get("links", [])):
            if link in known:
                g.add_edge(node, f"page:{link}", relation="LINKS_TO", **attrs)
        for symbol in dict.fromkeys(page.get("symbols", [])):
            sym = f"sym:{symbol}"
            g.add_node(sym, type="Symbol", label=symbol)
            g.add_edge(node, sym, relation="MENTIONS", **attrs)
            owner, separator, _ = symbol.partition(".")
            if separator and symbol not in memberships:
                obj = f"obj:{owner}"
                g.add_node(obj, type="Object", label=owner)
                g.add_edge(sym, obj, relation="MEMBER_OF", layer="deterministic", source="api")
                memberships.add(symbol)


# ------------------------------------------------------------------ (b) layer
def extract_triples(page: dict) -> list[dict]:
    """Call the strong model with EXTRACT_SYSTEM on one page and return only VALID triples:
    relation in RELATIONS, non-empty head/tail, evidence_ok(...) True. Unknown types become
    "Feature". Add "source": page slug to every triple."""
    return _extract_with_validation(page)[0]


def _extract_with_validation(page: dict) -> tuple[list[dict], dict]:
    markdown = page["markdown"]
    prompt = f"Title: {page['title']}\nSlug: {page['slug']}\n\n{markdown}"
    raw = llm.parse_json(llm.chat(prompt, system=EXTRACT_SYSTEM, tier="strong", max_tokens=2400))
    stats = dict(candidates=0, accepted=0, invalid_ontology=0, invalid_evidence=0,
                 invalid_response=int(not isinstance(raw, list)))
    if not isinstance(raw, list):
        return [], stats

    triples = []
    stats["candidates"] = len(raw)
    for candidate in raw:
        if not isinstance(candidate, dict):
            stats["invalid_ontology"] += 1
            continue
        head, tail, relation = (candidate.get(key) for key in ("head", "tail", "relation"))
        if not all(isinstance(value, str) and value.strip() for value in (head, tail, relation)):
            stats["invalid_ontology"] += 1
            continue
        if relation not in RELATIONS or not canon(head) or not canon(tail):
            stats["invalid_ontology"] += 1
            continue
        evidence = candidate.get("evidence")
        if not isinstance(evidence, str) or not evidence_ok(evidence, markdown):
            stats["invalid_evidence"] += 1
            continue
        head_type, tail_type = candidate.get("head_type"), candidate.get("tail_type")
        triples.append({"head": head.strip(), "head_type": head_type if head_type in ENTITY_TYPES else "Feature",
                        "relation": relation,
                        "tail": tail.strip(), "tail_type": tail_type if tail_type in ENTITY_TYPES else "Feature",
                        "evidence": evidence.strip(), "source": page["slug"]})
    stats["accepted"] = len(triples)
    return triples, stats


def llm_layer(g: nx.MultiDiGraph, pages: list[dict]) -> list[dict]:
    cached: dict[str, list] = {}
    validation_path = config.OUT / "triple_validation.json"
    validation = json.loads(validation_path.read_text(encoding="utf-8")) if validation_path.exists() else {}
    if TRIPLE_FILE.exists():
        for line in TRIPLE_FILE.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            cached.setdefault(row["source"], []).append(row)
        done = set(json.loads((config.OUT / "triples_done.json").read_text())) \
            if (config.OUT / "triples_done.json").exists() else set(cached)
    else:
        done = set()
    todo = [p for p in pages if p["slug"] not in done]
    if todo:
        print(f"  extracting triples from {len(todo)} pages with {config.WORKERS} workers ...")
        with TRIPLE_FILE.open("a", encoding="utf-8") as f:
            for page, (triples, stats) in zip(todo, llm.imap(_extract_with_validation, todo)):
                validation[page["slug"]] = stats
                cached[page["slug"]] = triples
                done.add(page["slug"])
                for t in triples:
                    f.write(json.dumps(t, ensure_ascii=False) + "\n")
        validation_path.write_text(json.dumps(validation, indent=2), encoding="utf-8")
        (config.OUT / "triples_done.json").write_text(json.dumps(sorted(done)), encoding="utf-8")
    symbols = {canon(d["label"]): n for n, d in g.nodes(data=True) if d.get("type") == "Symbol"}
    triples = [t for p in pages for t in cached.get(p["slug"], [])]
    for t in triples:
        ids = []
        for name, typ in ((t["head"], t["head_type"]), (t["tail"], t["tail_type"])):
            key = canon(name)
            node = symbols.get(key) or f"ent:{key}"     # reuse the API symbol node when names match
            if node not in g:
                g.add_node(node, type=typ, label=name)
            ids.append(node)
        g.add_edge(ids[0], ids[1], relation=t["relation"], layer="llm", source=t["source"], evidence=t["evidence"])
    return triples


# ------------------------------------------------------------------ (c) layer
def derived_layer(g: nx.MultiDiGraph, min_shared: int = 2) -> None:
    """Add computed edges:
      * Entity -MENTIONED_IN-> Page for every llm-layer edge (both endpoints -> page:<source>),
        once per (entity, page) pair.
      * Page -RELATED-> Page (both directions) when two pages share >= min_shared Symbol/Entity
        neighbours; attribute weight = number shared.
    Use layer="derived".
    """
    concepts = defaultdict(set)
    mentions = set()
    for u, v, edge in g.edges(data=True):
        if edge.get("relation") == "MENTIONS":
            concepts[u].add(v)
        if edge.get("layer") == "llm":
            page = f"page:{edge.get('source')}"
            if page in g:
                concepts[page].update((u, v))
                mentions.update(((u, page), (v, page)))

    for entity, page in sorted(mentions):
        g.add_edge(entity, page, relation="MENTIONED_IN", layer="derived", source=page.removeprefix("page:"))
    for a, b in combinations(sorted(concepts), 2):
        weight = len(concepts[a] & concepts[b])
        if weight >= min_shared:
            attrs = {"relation": "RELATED", "layer": "derived", "source": "derived", "weight": weight}
            g.add_edge(a, b, **attrs)
            g.add_edge(b, a, **attrs)


# --------------------------------------------------------- stretch: similar layer
def similar_layer(g: nx.MultiDiGraph, min_jaccard: float = 0.5, min_pages: int = 3) -> int:
    """Stretch goal (not graded by tests): Entity -SIMILAR_TO-> Entity, both directions.

    Two Symbol/Entity nodes of the SAME type are similar when they appear on overlapping sets of
    pages: Jaccard(pages(a), pages(b)) >= min_jaccard, and each appears on >= min_pages pages.
    pages(x) = sources of MENTIONS edges into x  ∪  targets of MENTIONED_IN edges out of x.
    Edge attributes: relation="SIMILAR_TO", layer="similar", weight=round(jaccard, 2), source="similar".
    Returns the number of similar pairs (each pair adds two edges).
    Only runs with `python -m kb.graph_build --similar`, so the default graph stays unchanged.
    """
    pages_by_entity = defaultdict(set)
    old_edges = []
    for source, target, key, edge in g.edges(keys=True, data=True):
        relation = edge.get("relation")
        if relation == "MENTIONS" and g.nodes[source].get("type") == "Page":
            pages_by_entity[target].add(source)
        elif relation == "MENTIONED_IN" and g.nodes[target].get("type") == "Page":
            pages_by_entity[source].add(target)
        elif relation == "SIMILAR_TO" and edge.get("layer") == "similar":
            old_edges.append((source, target, key))

    groups = defaultdict(list)
    for entity, pages in pages_by_entity.items():
        node_type = g.nodes[entity].get("type")
        if len(pages) >= min_pages and (node_type == "Symbol" or node_type in ENTITY_TYPES):
            groups[node_type].append(entity)

    g.remove_edges_from(old_edges)
    pairs = 0
    for entities in groups.values():
        for left, right in combinations(sorted(entities), 2):
            left_pages, right_pages = pages_by_entity[left], pages_by_entity[right]
            jaccard = len(left_pages & right_pages) / len(left_pages | right_pages)
            if jaccard >= min_jaccard:
                attrs = {"relation": "SIMILAR_TO", "layer": "similar",
                         "weight": round(jaccard, 2), "source": "similar"}
                g.add_edge(left, right, **attrs)
                g.add_edge(right, left, **attrs)
                pairs += 1
    return pairs


# ------------------------------------------------------------------- build
def build(use_llm: bool = True, limit: int | None = None,
          similar: bool = False) -> tuple[nx.MultiDiGraph, dict]:
    pages = load_pages()[:limit] if limit else load_pages()
    g = nx.MultiDiGraph()
    llm.reset_usage()
    deterministic_layer(g, pages)
    if use_llm:
        llm_layer(g, pages)
    derived_layer(g)
    if similar:
        similar_layer(g)
    u = llm.reset_usage()
    save(g)
    stats = {"nodes": g.number_of_nodes(), "edges": g.number_of_edges(),
             "node_types": dict(Counter(d.get("type") for _, d in g.nodes(data=True)).most_common()),
             "relations": dict(Counter(d["relation"] for *_, d in g.edges(data=True)).most_common()),
             "layers": dict(Counter(d["layer"] for *_, d in g.edges(data=True)).most_common()),
             "calls": u.calls, "input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
             "llm_seconds": round(u.seconds, 1), "cost_usd": round(u.cost_usd(), 4)}
    if use_llm:
        validation_path = config.OUT / "triple_validation.json"
        validation = json.loads(validation_path.read_text(encoding="utf-8")) if validation_path.exists() else {}
        counts = Counter()
        measured = [validation[page["slug"]] for page in pages if page["slug"] in validation]
        for row in measured:
            counts.update(row)
        stats["triple_validation"] = {"pages_measured": len(measured), "pages_total": len(pages), **counts}
    if use_llm and not limit:
        from .compile_wiki import _save_index_cost
        if not u.calls:                     # every triple came from out/triples.jsonl: keep the cost that
            prev = _load_index_costs().get("graph", {})          # was paid when they were extracted
            stats.update({k: prev[k] for k in ("calls", "input_tokens", "output_tokens", "llm_seconds", "cost_usd")
                          if k in prev})
        _save_index_cost("graph", stats)
    if limit:
        print(f"  WARNING: out/graph.json now holds only {len(pages)} pages (smoke test, cost not recorded). "
              "Run `python -m kb.graph_build` without --limit before graph_rag or the benchmark.")
    return g, stats


def _load_index_costs() -> dict:
    path = config.OUT / "index_costs.json"
    return json.loads(path.read_text()) if path.exists() else {}


# node-link JSON names the edge endpoints "source"/"target" by default, which would overwrite the
# edge attribute source=<page slug> on save and drop it on load. Store the endpoints under other keys.
_ENDPOINTS = {"source": "from", "target": "to"}


def save(g: nx.MultiDiGraph) -> None:
    data = nx.node_link_data(g, edges="edges", **_ENDPOINTS)
    (config.OUT / "graph.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    flat = nx.MultiDiGraph()
    for n, d in g.nodes(data=True):
        flat.add_node(n, **{k: str(v) for k, v in d.items()})
    for u, v, d in g.edges(data=True):
        flat.add_edge(u, v, **{k: str(v_) for k, v_ in d.items()})
    nx.write_graphml(flat, config.OUT / "graph.graphml")


def load() -> nx.MultiDiGraph:
    path = config.OUT / "graph.json"
    if not path.exists():
        raise SystemExit("out/graph.json missing: run `python -m kb.graph_build` first")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["edges"] and "from" not in data["edges"][0]:
        raise SystemExit("out/graph.json uses the old format, which lost each edge's source page: rerun "
                         "`python -m kb.graph_build` (extracted triples are cached, so no new LLM calls)")
    return nx.node_link_graph(data, directed=True, multigraph=True, edges="edges", **_ENDPOINTS)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-llm", action="store_true", help="deterministic + derived layers only")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--similar", action="store_true", help="stretch: add SIMILAR_TO edges")
    args = ap.parse_args()
    _, stats = build(use_llm=not args.no_llm, limit=args.limit, similar=args.similar)
    print(json.dumps(stats, indent=2))
