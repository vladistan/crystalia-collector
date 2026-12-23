import pytest
from rdflib import XSD, Literal, URIRef
from rdflib.term import BNode

from crystalia_collector.turtle_writer import write_turtle

_HAS_PART = URIRef("https://w3id.org/crystalia/hasPart")
_ITEM_KIND = URIRef("https://w3id.org/crystalia/itemKind")


def test_write_turtle_falls_back_to_full_iri_for_unsafe_local_name():
    s = URIRef("https://w3id.org/crystalia/data/catalog/has slash/x")
    text = write_turtle([(s, _ITEM_KIND, Literal("x"))])
    assert "<https://w3id.org/crystalia/data/catalog/has slash/x>" in text


def test_write_turtle_falls_back_for_unknown_namespace():
    s = URIRef("https://example.org/not-crystalia")
    text = write_turtle([(s, _ITEM_KIND, Literal("x"))])
    assert "<https://example.org/not-crystalia>" in text


def test_write_turtle_labels_shared_bnode_once():
    s = URIRef("https://w3id.org/crystalia/data/x")
    b = BNode()
    text = write_turtle(
        [
            (s, _HAS_PART, b),
            (b, _ITEM_KIND, Literal("part", datatype=XSD.string)),
        ]
    )
    assert text.count("_:b0") == 2
    assert "_:b1" not in text


def test_write_turtle_emits_language_tagged_literal():
    s = URIRef("https://w3id.org/crystalia/data/x")
    text = write_turtle([(s, _ITEM_KIND, Literal("bonjour", lang="fr"))])
    assert '"bonjour"@fr' in text


def test_write_turtle_rejects_unsupported_node_type():
    s = URIRef("https://w3id.org/crystalia/data/x")
    with pytest.raises(TypeError, match="Unsupported RDF term"):
        write_turtle([(s, _ITEM_KIND, object())])  # type: ignore[list-item]


def test_write_turtle_includes_bnode_subject_block():
    s = URIRef("https://w3id.org/crystalia/data/x")
    b = BNode()
    triples = [
        (s, _HAS_PART, b),
        (b, _ITEM_KIND, Literal("part", datatype=XSD.string)),
    ]
    text = write_turtle(triples)
    assert "_:b0" in text
    assert 'crys:itemKind "part"' in text
