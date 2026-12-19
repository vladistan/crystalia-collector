"""Harvest provenance: content-addressed Method nodes and per-harvest records (DM v2 plan, Phase 8)."""

import contextlib
import getpass
import json
import os
import socket
import uuid
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest
from rdflib import RDF, Graph, URIRef

from crystalia_collector.method import _METHODS
from crystalia_collector.work import HarvestIncompleteError, run_pipeline

SNAPSHOT_PATH = Path(__file__).parent / "method_params_snapshot.json"
CRYS_NS = "https://w3id.org/crystalia/"
SURVEY = URIRef(f"{CRYS_NS}Survey")
CATALOG = URIRef(f"{CRYS_NS}Catalog")
LOCATOR = URIRef(f"{CRYS_NS}locator")
AT_LOCATION = URIRef("http://www.w3.org/ns/prov#atLocation")
_PINNED_TIMESTAMP = 1704067200.0  # 2024-01-01T00:00:00Z
_PINNED_UUID = uuid.UUID("00000000-0000-0000-0000-000000000000")


class _PinnedStat:
    """Wraps a real os.stat_result, pinning only mtime/ctime; everything else passes through."""

    def __init__(self, real: os.stat_result) -> None:
        self._real = real
        self.st_mtime = _PINNED_TIMESTAMP
        self.st_ctime = _PINNED_TIMESTAMP

    def __getattr__(self, name: str):
        return getattr(self._real, name)


@pytest.fixture(autouse=True)
def _pin_filesystem_times(monkeypatch):
    real_stat = os.stat

    def pinned_stat(path, *args, **kwargs):  # noqa: ANN001 - matches os.stat's signature
        return _PinnedStat(real_stat(path, *args, **kwargs))

    monkeypatch.setattr(os, "stat", pinned_stat)


@pytest.fixture(autouse=True)
def _pin_harvest_uuid(monkeypatch):
    monkeypatch.setattr("crystalia_data_model.types.provenance.uuid4", lambda: _PINNED_UUID)


def _tree(tmp_path: Path) -> Path:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "a.txt").write_text("alpha")
    (data_dir / "b.txt").write_text("beta")
    return data_dir


# --- Step 8.1: content-addressed Method nodes ---


def test_same_method_across_harvests_mints_the_same_method_iri(tmp_path):
    tree = _tree(tmp_path)
    out1, out2 = tmp_path / "out1.ttl", tmp_path / "out2.ttl"
    run_pipeline(str(tree), ["glimpse"], out1, workers=1, fmt="turtle")
    run_pipeline(str(tree), ["glimpse"], out2, workers=1, fmt="turtle")

    g1, g2 = Graph(), Graph()
    g1.parse(out1, format="turtle")
    g2.parse(out2, format="turtle")
    methods1 = {str(s) for s in g1.subjects(RDF.type, URIRef(f"{CRYS_NS}Method"))}
    methods2 = {str(s) for s in g2.subjects(RDF.type, URIRef(f"{CRYS_NS}Method"))}

    assert methods1 == methods2
    assert len(methods1) == 1


def test_method_params_snapshot_matches_registered_methods():
    """Each registered method's canonical parameters must match the checked-in snapshot.

    Changing a method's parameters without renaming it (registry key) changes what
    this test computes but not what is checked in, so the diff fails here first.
    """
    snapshot = json.loads(SNAPSHOT_PATH.read_text())
    current = {method_id: cls().parameters() for method_id, cls in _METHODS.items()}
    assert current == snapshot


# --- Step 8.2: per-harvest record ---


def test_harvest_record_carries_run_metadata(tmp_path):
    tree = _tree(tmp_path)
    out = tmp_path / "out.ttl"
    run_pipeline(str(tree), ["glimpse", "md5"], out, workers=1, fmt="turtle")

    g = Graph()
    g.parse(out, format="turtle")
    surveys = list(g.subjects(RDF.type, SURVEY))
    catalogs = list(g.subjects(RDF.type, CATALOG))
    assert len(surveys) == 1
    assert len(catalogs) == 1

    survey = surveys[0]
    catalog = catalogs[0]
    started = list(g.objects(survey, URIRef("http://www.w3.org/ns/prov#startedAtTime")))
    ended = list(g.objects(survey, URIRef("http://www.w3.org/ns/prov#endedAtTime")))
    assert len(started) == 1
    assert len(ended) == 1

    locations = {str(o) for o in g.objects(predicate=AT_LOCATION)}
    locators = {str(o) for loc in locations for o in g.objects(URIRef(loc), LOCATOR)}
    assert locators == {f"file://{tree}"}

    from importlib.metadata import version as pkg_version

    software_versions = {str(o) for o in g.objects(predicate=URIRef("http://schema.org/softwareVersion"))}
    assert pkg_version("crystalia-collector") in software_versions

    uses_method = {str(o) for o in g.objects(survey, URIRef(f"{CRYS_NS}usesMethod"))}
    has_root = {str(o) for o in g.objects(catalog, URIRef(f"{CRYS_NS}hasRoot"))}
    assert len(uses_method) == 2
    assert len(has_root) > 0

    operator_labels = {str(o) for o in g.objects(predicate=URIRef("http://www.w3.org/2000/01/rdf-schema#label"))}
    assert getpass.getuser() in operator_labels
    assert socket.gethostname() in operator_labels

    cli_options = {str(o) for o in g.objects(survey, URIRef(f"{CRYS_NS}cliOptions"))}
    assert len(cli_options) == 1
    assert json.loads(next(iter(cli_options))) == {
        "command": "run",
        "exclude": [],
        "format": "turtle",
        "methods": ["glimpse", "md5"],
        "workers": 1,
    }


def test_run_pipeline_survey_ended_time_covers_combine(tmp_path):
    """Survey.endedAtTime covers the whole run, including combine/serialize/write."""
    tree = _tree(tmp_path)
    out = tmp_path / "out.ttl"

    # Three clock reads: run start, the point mid-combine the field must not stop at, end of write.
    ticks = iter(
        [
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 1, 0, 1, 0, tzinfo=UTC),
            datetime(2024, 1, 1, 0, 5, 0, tzinfo=UTC),
        ],
    )
    run_pipeline(str(tree), ["md5"], out, workers=1, fmt="turtle", clock=lambda: next(ticks))

    g = Graph()
    g.parse(out, format="turtle")
    survey = next(g.subjects(RDF.type, SURVEY))
    prov = "http://www.w3.org/ns/prov#"
    ended = [str(o) for o in g.objects(survey, URIRef(f"{prov}endedAtTime"))]
    assert ended == ["2024-01-01T00:05:00+00:00"]


def test_merge_survey_carries_times_and_runtime_platform(tmp_path):
    from crystalia_collector.merge import load_sidecar, merge
    from crystalia_collector.work import write_listing_manifest
    from tests.test_merge import _write_partition

    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_bytes(b"aaa")
    task_dir = tmp_path / "tasks"
    write_listing_manifest(task_dir, {str(src): 1})
    part = _write_partition(tmp_path, "part", {"a.txt": b"aaa"})
    sidecar = Path(f"{part}.sidecar")
    sidecar.write_text(f"{src}\ta.txt\t{load_sidecar(sidecar)[0][2]}\n")

    ticks = iter(
        [
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 1, 0, 0, 5, tzinfo=UTC),
            datetime(2024, 1, 1, 0, 0, 9, tzinfo=UTC),
        ],
    )
    out = tmp_path / "merged.ttl"
    merge(task_dir / "listing_manifest.json", [part], out, str(src), ["md5"], clock=lambda: next(ticks))

    g = Graph()
    g.parse(out, format="turtle")
    survey = next(g.subjects(RDF.type, SURVEY))
    prov = "http://www.w3.org/ns/prov#"
    assert [str(o) for o in g.objects(survey, URIRef(f"{prov}startedAtTime"))] == ["2024-01-01T00:00:00+00:00"]
    assert [str(o) for o in g.objects(survey, URIRef(f"{prov}endedAtTime"))] == ["2024-01-01T00:00:09+00:00"]
    platforms = [str(o) for o in g.objects(survey, URIRef("http://schema.org/runtimePlatform"))]
    assert len(platforms) == 1
    assert platforms[0].startswith("Python ")


def test_failed_run_emits_no_harvest_record_anywhere(tmp_path):
    tree = _tree(tmp_path)
    out = tmp_path / "out.ttl"
    with (
        patch("crystalia_collector.work._process_task_file_traced", side_effect=RuntimeError("boom")),
        contextlib.suppress(HarvestIncompleteError),
    ):
        run_pipeline(str(tree), ["md5-8gb"], out, workers=1, fmt="turtle")

    assert not out.exists()


def test_recorded_harvest_record_ttl_byte_identical(tmp_path):
    tree = _tree(tmp_path)
    out = tmp_path / "out.ttl"
    fixed_clock = datetime(2024, 1, 1, tzinfo=UTC)
    counter = iter(range(1, 100))

    def next_item_id() -> str:
        return f"cryd:recorded-item-{next(counter):04d}"

    with (
        patch("crystalia_collector.work.getpass.getuser", return_value="recorded-operator"),
        patch("crystalia_collector.work.socket.gethostname", return_value="recorded-host"),
    ):
        run_pipeline(
            str(tree),
            ["glimpse", "md5"],
            out,
            workers=1,
            fmt="turtle",
            item_id_factory=next_item_id,
            clock=lambda: fixed_clock,
            source_root="/recorded/fixture/provenance-tree",
        )

    recorded = Path(__file__).parent / "recorded" / "harvest-record.ttl"
    assert out.read_bytes() == recorded.read_bytes()
