"""Golden-file guard: the streaming Turtle writer must match the legacy
rdflib.Graph writer triple-for-triple, even though their byte layout differs.
"""

import pytest
from rdflib import Graph
from rdflib.compare import isomorphic

from crystalia_collector.config import get_settings
from crystalia_collector.work import combine_descriptors
from crystalia_data_model.datamodel.linkml_crystalia import Item
from crystalia_data_model.types.leaves import (
    mint_file_size,
    mint_filename,
    mint_glimpse,
    mint_md5_region,
    mint_mtime,
)


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _combine_with(monkeypatch, legacy: bool, items, output, **kwargs):
    monkeypatch.setenv("CRYSTALIA_LEGACY_TURTLE_WRITER", "true" if legacy else "false")
    get_settings.cache_clear()
    combine_descriptors(items, output, "turtle", **kwargs)
    g = Graph()
    g.parse(output, format="turtle")
    return g


def _plain_items() -> tuple[list[Item], list[object]]:
    items = [
        Item(id="crys:item-b", label="Item B", hasDescriptor=["crys:desc-2"]),
        Item(id="crys:item-a", label="Item A", hasDescriptor=["crys:desc-1"]),
    ]
    return items, []


def _items_with_descriptors_and_quotes() -> tuple[list[Item], list[object]]:
    filename = mint_filename('weird "name".txt')
    file_size = mint_file_size(100)
    mtime = mint_mtime("2024-01-01T00:00:00")
    head = mint_md5_region(0, 100, "deadbeef")
    top = mint_glimpse(filename=filename, file_size=file_size, head=head, mtime=mtime)
    descriptors = [top, filename, file_size, mtime, head]
    items = [Item(id="crys:weird.txt", label='weird "name".txt', hasDescriptor=[top.id])]
    return items, descriptors


def _no_items() -> tuple[list[Item], list[object]]:
    return [], []


@pytest.mark.parametrize(
    "build_case",
    [_plain_items, _items_with_descriptors_and_quotes, _no_items],
    ids=["plain-items", "descriptors-and-quotes", "empty"],
)
def test_streaming_writer_matches_legacy(monkeypatch, tmp_path, build_case):
    items, descriptors = build_case()
    legacy_g = _combine_with(
        monkeypatch, True, items, tmp_path / "legacy.ttl", descriptors=descriptors
    )
    stream_g = _combine_with(
        monkeypatch, False, items, tmp_path / "stream.ttl", descriptors=descriptors
    )
    assert isomorphic(legacy_g, stream_g)
    assert len(stream_g) == len(legacy_g)
