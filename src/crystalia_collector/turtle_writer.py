"""Direct Turtle serialization from an (s, p, o) triple stream.

Bypasses rdflib.Graph's triple indexing, which combine_descriptors pays for
on every add but never uses -- the graph is serialized once and discarded.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import lru_cache

from rdflib import XSD
from rdflib.namespace import RDF
from rdflib.term import BNode, Literal, Node, URIRef

# The 12 prefixes declared in the schema's global metadata
# (crystalia_data_model...linkml_crystalia.linkml_meta.root["prefixes"]).
PREFIXES: dict[str, str] = {
    "cryd": "https://w3id.org/crystalia/data/",
    "crys": "https://w3id.org/crystalia/",
    "dct": "http://purl.org/dc/terms/",
    "linkml": "https://w3id.org/linkml/",
    "prov": "http://www.w3.org/ns/prov#",
    "qudt": "http://qudt.org/schema/qudt/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "schema": "http://schema.org/",
    "unit": "http://qudt.org/vocab/unit/",
    "xml": "http://www.w3.org/XML/1998/namespace",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
}

# Longest namespace IRI first, so "cryd" (a prefix of "crys") is tried before
# "crys" matches it by accident.
_PREFIXES_BY_LEN = sorted(PREFIXES.items(), key=lambda kv: -len(kv[1]))

_PN_LOCAL_RE = re.compile(r"^[A-Za-z0-9_](?:[A-Za-z0-9_.:-]*[A-Za-z0-9_:-])?$")

_RDF_TYPE = str(RDF.type)


class TripleSink:
    """`.add((s, p, o))` sink for PydanticRDFDumper in place of rdflib.Graph.

    Deduplicates like a real Graph: a shared child descriptor, referenced both
    as a top-level model and nested inside its parent, is dumped once per
    call site, so it must not land in the output twice.
    """

    __slots__ = ("_seen", "triples")

    def __init__(self) -> None:
        self.triples: list[tuple[Node, Node, Node]] = []
        self._seen: set[tuple[Node, Node, Node]] = set()

    def add(self, triple: tuple[Node, Node, Node]) -> None:
        if triple not in self._seen:
            self._seen.add(triple)
            self.triples.append(triple)


@lru_cache(maxsize=8192)
def _pname(iri: str) -> str:
    """Compact an IRI to prefix:local, or `<iri>` when no safe pname exists.

    Cached: predicate and rdf:type IRIs repeat across every subject, so this
    avoids re-running the prefix scan and regex for the same handful of IRIs.
    """
    for prefix, ns in _PREFIXES_BY_LEN:
        if iri.startswith(ns):
            local = iri[len(ns) :]
            if local and _PN_LOCAL_RE.match(local):
                return f"{prefix}:{local}"
    return f"<{iri}>"


def _escape_literal(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )


def _term(node: Node, bnode_labels: dict[BNode, str]) -> str:
    if isinstance(node, URIRef):
        return _pname(str(node))
    if isinstance(node, BNode):
        label = bnode_labels.get(node)
        if label is None:
            label = f"_:b{len(bnode_labels)}"
            bnode_labels[node] = label
        return label
    if isinstance(node, Literal):
        value = _escape_literal(str(node))
        if node.datatype is not None and node.datatype != XSD.string:
            return f'"{value}"^^{_pname(str(node.datatype))}'
        if node.language:
            return f'"{value}"@{node.language}'
        return f'"{value}"'
    msg = f"Unsupported RDF term: {node!r}"
    raise TypeError(msg)


def write_turtle(triples: Iterable[tuple[Node, Node, Node]]) -> str:
    """Serialize a flat (s, p, o) stream to Turtle text.

    Named subjects sort by IRI; blank-node subjects follow, each labeled in
    first-seen order so output stays stable across runs over the same input.
    """
    by_subject: dict[Node, dict[Node, list[Node]]] = {}
    order: list[Node] = []
    for s, p, o in triples:
        preds = by_subject.get(s)
        if preds is None:
            preds = {}
            by_subject[s] = preds
            order.append(s)
        preds.setdefault(p, []).append(o)

    named = sorted((s for s in order if isinstance(s, URIRef)), key=str)
    blank = [s for s in order if not isinstance(s, URIRef)]

    bnode_labels: dict[BNode, str] = {}
    lines: list[str] = [f"@prefix {prefix}: <{ns}> ." for prefix, ns in sorted(PREFIXES.items())]
    lines.append("")

    for s in (*named, *blank):
        subj_term = _term(s, bnode_labels)
        statements = []
        for p, objects in by_subject[s].items():
            pred_term = "a" if str(p) == _RDF_TYPE else _pname(str(p))
            obj_terms = [_term(o, bnode_labels) for o in objects]
            statements.append(f"{pred_term} " + ",\n        ".join(obj_terms))
        lines.append(f"{subj_term} " + " ;\n    ".join(statements) + " .")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"
