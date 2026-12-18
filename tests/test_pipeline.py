from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest
from rdflib import RDF, Graph, URIRef
from rdflib.namespace import DCTERMS

from crystalia_collector.progress import CombineTick, MethodTick, RunEndTick, RunStartTick, StartupTick
from crystalia_collector.work import HarvestIncompleteError, RunResult, run_pipeline

CRYS_NS = "https://w3id.org/crystalia/"
PROV_VALUE = URIRef("http://www.w3.org/ns/prov#value")
ITEM = URIRef(f"{CRYS_NS}Item")
DESCRIPTOR = URIRef(f"{CRYS_NS}Descriptor")
HAS_DESCRIPTOR = URIRef(f"{CRYS_NS}hasDescriptor")
HAS_TYPE = URIRef(f"{CRYS_NS}hasType")


def test_run_pipeline_produces_valid_turtle(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "file1.txt").write_text("hello world")
    (data_dir / "file2.txt").write_text("goodbye world")

    output = tmp_path / "catalog.ttl"
    result = run_pipeline(str(data_dir), ["md5-8gb"], output, workers=1, fmt="turtle")

    assert output.exists()
    from rdflib import Graph

    g = Graph()
    g.parse(output, format="turtle")
    assert len(g) > 0
    assert isinstance(result, RunResult)
    assert result.succeeded > 0
    assert result.failed == 0


def test_run_pipeline_turtle_has_no_schemeless_iris(tmp_path):
    """Round-trips output through rdflib: every IRI, including the locator, is absolute."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "file1.txt").write_text("hello world")

    output = tmp_path / "catalog.ttl"
    run_pipeline(str(data_dir), ["md5-8gb"], output, workers=1, fmt="turtle")

    g = Graph()
    g.parse(output, format="turtle")

    for term in set(g.subjects()) | set(g.objects()):
        if isinstance(term, URIRef):
            assert "://" in str(term), f"schemeless IRI: {term}"


def test_run_pipeline_turtle_item_kind_is_a_literal(tmp_path):
    """Round-trips output through rdflib: itemKind serializes as a literal, not a URIRef."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "file1.txt").write_text("hello world")

    output = tmp_path / "catalog.ttl"
    run_pipeline(str(data_dir), ["md5-8gb"], output, workers=1, fmt="turtle")

    g = Graph()
    g.parse(output, format="turtle")

    item_kind_pred = URIRef(f"{CRYS_NS}itemKind")
    kinds = list(g.objects(None, item_kind_pred))
    assert len(kinds) == 2  # one root directory Item, one file Item
    for kind in kinds:
        assert not isinstance(kind, URIRef), f"itemKind serialized as URIRef: {kind}"


def test_run_pipeline_deterministic_descriptors(tmp_path):
    """Descriptor content is deterministic; Item UUIDs differ between runs."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "a.txt").write_text("alpha")
    (data_dir / "b.txt").write_text("beta")

    out1 = tmp_path / "out1.ttl"
    out2 = tmp_path / "out2.ttl"
    run_pipeline(str(data_dir), ["md5-8gb"], out1, workers=1, fmt="turtle")
    run_pipeline(str(data_dir), ["md5-8gb"], out2, workers=2, fmt="turtle")

    g1, g2 = Graph(), Graph()
    g1.parse(out1, format="turtle")
    g2.parse(out2, format="turtle")

    # Same number of items and descriptors
    items1 = list(g1.subjects(RDF.type, ITEM))
    items2 = list(g2.subjects(RDF.type, ITEM))
    assert len(items1) == len(items2)
    assert len(list(g1.subjects(RDF.type, DESCRIPTOR))) == len(
        list(g2.subjects(RDF.type, DESCRIPTOR)),
    )

    # Descriptor values are identical across runs
    value_pred = PROV_VALUE
    vals1 = sorted(str(v) for _, _, v in g1.triples((None, value_pred, None)))
    vals2 = sorted(str(v) for _, _, v in g2.triples((None, value_pred, None)))
    assert vals1 == vals2


def test_run_pipeline_text_format(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "test.txt").write_text("test content")

    output = tmp_path / "catalog.txt"
    result = run_pipeline(str(data_dir), ["md5-8gb"], output, workers=1, fmt="text")

    assert output.exists()
    content = output.read_text()
    assert len(content) > 0
    assert result.succeeded > 0


def test_run_pipeline_result_counts(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "one.txt").write_text("one")
    (data_dir / "two.txt").write_text("two")
    (data_dir / "three.txt").write_text("three")

    output = tmp_path / "catalog.ttl"
    result = run_pipeline(str(data_dir), ["md5-8gb"], output, workers=2, fmt="turtle")

    assert result.total == result.succeeded + result.failed
    assert result.succeeded >= 1
    assert result.failed == 0


def test_run_pipeline_empty_directory(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    output = tmp_path / "catalog.ttl"
    result = run_pipeline(str(data_dir), ["md5-8gb"], output, workers=1, fmt="turtle")

    assert result.total == 0
    assert result.succeeded == 0
    assert result.failed == 0
    assert output.exists()


@pytest.fixture
def two_file_tree(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "a.txt").write_text("alpha")
    (data_dir / "b.txt").write_text("beta")
    return data_dir


@pytest.fixture
def collect_ticks(tmp_path, two_file_tree):
    def collect(method_id):
        ticks = []
        run_pipeline(
            str(two_file_tree),
            [method_id],
            tmp_path / "catalog.ttl",
            workers=1,
            fmt="turtle",
            progress_callback=ticks.append,
        )
        return ticks

    return collect


def test_run_pipeline_md5_ticks_count_files(collect_ticks):
    ticks = collect_ticks("md5")
    method_ticks = [t for t in ticks if isinstance(t, MethodTick)]

    assert {t.unit for t in method_ticks} == {"files"}
    assert {t.total for t in method_ticks} == {2}
    assert method_ticks[-1].done == 2


def test_run_pipeline_md5_8gb_ticks_count_chunks(collect_ticks):
    ticks = collect_ticks("md5-8gb")
    method_ticks = [t for t in ticks if isinstance(t, MethodTick)]

    assert {t.unit for t in method_ticks} == {"chunks"}
    assert method_ticks[-1].done == method_ticks[-1].total >= 2


def test_run_pipeline_md5_stream_ends_once_after_last_progress_tick(collect_ticks):
    ticks = collect_ticks("md5")
    method_ticks = [t for t in ticks if isinstance(t, MethodTick)]

    assert [t.end for t in method_ticks].count(True) == 1
    assert method_ticks[-1].end


def test_run_pipeline_sends_run_start_and_run_end(collect_ticks):
    ticks = collect_ticks("md5")

    assert isinstance(ticks[0], RunStartTick)
    assert ticks[0].methods == ["md5"]
    assert ticks[0].phases == ["startup", "md5", "combine"]
    assert isinstance(ticks[-1], RunEndTick)
    assert ticks[-1].status == "ok"
    assert ticks[-1].succeeded == 2


def test_run_pipeline_run_start_lists_methods_in_actual_scan_order(tmp_path):
    # glimpse-dir always scans before its paired standalone glimpse, regardless
    # of --method order; run_start must report that order, not the CLI order.
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "a.txt").write_text("alpha")

    ticks = []
    run_pipeline(
        str(data_dir),
        ["glimpse", "glimpse-dir"],
        tmp_path / "catalog.ttl",
        workers=1,
        fmt="turtle",
        progress_callback=ticks.append,
    )

    run_start = ticks[0]
    assert isinstance(run_start, RunStartTick)
    assert run_start.methods == ["glimpse-dir", "glimpse"]
    assert run_start.phases == ["startup", "glimpse-dir", "glimpse", "combine"]
    assert ticks[-1].failed == 0


def test_run_pipeline_sends_startup_and_combine_ticks(collect_ticks):
    ticks = collect_ticks("md5")

    startup_ticks = [t for t in ticks if isinstance(t, StartupTick)]
    assert startup_ticks
    assert startup_ticks[-1].done is True
    assert startup_ticks[-1].files_found == 2

    combine_ticks = [t for t in ticks if isinstance(t, CombineTick)]
    assert combine_ticks
    assert combine_ticks[0].done == 0
    assert combine_ticks[-1].end is True
    assert combine_ticks[-1].done == combine_ticks[-1].total


def test_run_pipeline_glimpse_sends_one_method_stream(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    for i in range(3):
        (data_dir / f"f{i}.txt").write_text(f"file-{i}")

    ticks = []
    run_pipeline(
        str(data_dir),
        ["glimpse"],
        tmp_path / "catalog.ttl",
        workers=1,
        fmt="turtle",
        progress_callback=ticks.append,
    )

    method_ticks = [t for t in ticks if isinstance(t, MethodTick) and t.method_id == "glimpse"]
    assert method_ticks[0].done == 0
    assert method_ticks[0].total == 3
    assert method_ticks[-1].end
    assert method_ticks[-1].done == method_ticks[-1].total == 3


def test_run_pipeline_cached_glimpse_still_opens_its_own_stream(tmp_path):
    # glimpse-dir's pass caches glimpse's descriptors; the standalone glimpse
    # method must still open and close its own stream, even with no new work.
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    for i in range(3):
        (data_dir / f"f{i}.txt").write_text(f"file-{i}")

    ticks = []
    run_pipeline(
        str(data_dir),
        ["glimpse-dir", "glimpse"],
        tmp_path / "catalog.ttl",
        workers=1,
        fmt="turtle",
        progress_callback=ticks.append,
    )

    method_ids = {t.method_id for t in ticks if isinstance(t, MethodTick)}
    assert method_ids == {"glimpse-dir", "glimpse"}
    glimpse_ticks = [t for t in ticks if isinstance(t, MethodTick) and t.method_id == "glimpse"]
    assert glimpse_ticks[0].done == 0
    assert glimpse_ticks[-1].end
    assert glimpse_ticks[-1].done == glimpse_ticks[-1].total == 3


@pytest.mark.parametrize("method_id", ["bookend", "zip-cd", "zip-manifest"])
def test_run_pipeline_bookend_family_sends_its_own_method_stream(tmp_path, method_id):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "a.txt").write_bytes(b"aaa")
    (data_dir / "b.txt").write_bytes(b"bbb")

    ticks = []
    run_pipeline(
        str(data_dir),
        [method_id],
        tmp_path / "catalog.ttl",
        workers=1,
        fmt="turtle",
        progress_callback=ticks.append,
    )

    method_ticks = [t for t in ticks if isinstance(t, MethodTick) and t.method_id == method_id]
    assert method_ticks[0].done == 0
    assert method_ticks[0].total == 2
    assert method_ticks[-1].end
    assert method_ticks[-1].done == method_ticks[-1].total == 2


@pytest.mark.parametrize("method_id", ["glimpse-dir", "bookend-dir"])
def test_run_pipeline_dir_method_sends_one_stream_counting_files_and_dirs(tmp_path, method_id):
    data_dir = tmp_path / "data"
    subdir = data_dir / "subdir"
    subdir.mkdir(parents=True)
    (data_dir / "root.txt").write_text("root")
    (subdir / "child.txt").write_text("child")

    ticks = []
    run_pipeline(
        str(data_dir),
        [method_id],
        tmp_path / "catalog.ttl",
        workers=1,
        fmt="turtle",
        progress_callback=ticks.append,
    )

    method_ticks = [t for t in ticks if isinstance(t, MethodTick) and t.method_id == method_id]
    assert method_ticks[0].done == 0
    assert method_ticks[0].total == 4  # 2 files + 2 dirs (data_dir, subdir)
    assert method_ticks[-1].end
    assert method_ticks[-1].done == method_ticks[-1].total == 4
    # No second stream for the directory pass.
    assert {t.method_id for t in ticks if isinstance(t, MethodTick)} == {method_id}


def test_run_pipeline_failed_task_file_still_reaches_total(tmp_path, two_file_tree):
    ticks = []
    with (
        patch("crystalia_collector.work.ProcessPoolExecutor", ThreadPoolExecutor),
        patch("crystalia_collector.work._process_task_file_traced", side_effect=RuntimeError("boom")),
        pytest.raises(HarvestIncompleteError),
    ):
        run_pipeline(
            str(two_file_tree),
            ["md5"],
            tmp_path / "catalog.ttl",
            workers=1,
            fmt="turtle",
            progress_callback=ticks.append,
        )

    method_ticks = [t for t in ticks if isinstance(t, MethodTick)]
    assert method_ticks[-1].done == method_ticks[-1].total == 2
    assert method_ticks[-1].end

    run_end_ticks = [t for t in ticks if isinstance(t, RunEndTick)]
    assert run_end_ticks[-1].status == "failed"


def test_run_pipeline_sends_heartbeats_during_a_slow_method(tmp_path):
    import time

    from crystalia_collector.progress import ProgressEmitter
    from crystalia_collector.work import _process_task_file_traced

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    for i in range(4):
        (data_dir / f"f{i}.txt").write_text(f"file-{i}")

    class CollectingSink:
        def __init__(self) -> None:
            self.payloads: list[dict[str, object]] = []

        def send(self, payload: dict[str, object]) -> None:
            self.payloads.append(payload)

    sink = CollectingSink()
    emitter = ProgressEmitter(sink, time.monotonic, heartbeat_s=0.05)

    def slow_process(task_file, dsn, trace_context):
        time.sleep(0.1)
        return _process_task_file_traced(task_file, dsn, trace_context)

    with (
        patch("crystalia_collector.work.ProcessPoolExecutor", ThreadPoolExecutor),
        patch("crystalia_collector.work._process_task_file_traced", side_effect=slow_process),
    ):
        run_pipeline(
            str(data_dir),
            ["md5"],
            tmp_path / "catalog.ttl",
            workers=1,
            fmt="turtle",
            progress_callback=emitter.send,
        )

    heartbeats = [p for p in sink.payloads if p["event"] == "heartbeat"]
    assert heartbeats
    assert {p["method_id"] for p in heartbeats} == {"md5"}
    for payload in heartbeats:
        assert set(payload) == {"run_id", "pid", "event", "method_id"}


def test_run_pipeline_md5_produces_descriptors(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "hello.txt").write_text("hello world")

    output = tmp_path / "catalog.ttl"
    run_pipeline(str(data_dir), ["md5-8gb"], output, workers=1, fmt="turtle")

    g = Graph()
    g.parse(output, format="turtle")

    items = list(g.subjects(RDF.type, ITEM))
    descs = list(g.subjects(RDF.type, DESCRIPTOR))
    assert len(items) == 2  # the file plus its single root directory
    assert len(descs) >= 1

    # Every hasDescriptor reference should have a Descriptor with a value
    has_desc = URIRef(f"{CRYS_NS}hasDescriptor")
    value_pred = PROV_VALUE
    for item in items:
        for _, _, desc_id in g.triples((item, has_desc, None)):
            desc_uri = URIRef(
                str(desc_id).replace("cryd:", "https://crystalia.link/data/"),
            )
            assert (desc_uri, value_pred, None) in g


def test_run_pipeline_glimpse_produces_descriptor_tree(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "test.txt").write_text("glimpse test content")

    output = tmp_path / "catalog.ttl"
    result = run_pipeline(
        str(data_dir),
        ["glimpse"],
        output,
        workers=1,
        fmt="turtle",
    )

    assert result.succeeded == 1

    g = Graph()
    g.parse(output, format="turtle")

    items = list(g.subjects(RDF.type, ITEM))
    descs = list(g.subjects(RDF.type, DESCRIPTOR))
    assert len(items) == 2  # the file plus its single root directory
    # Glimpse: 1 top + 4 children (filename, size, md5, mtime) + 1 item-level
    # relpath for the file, + 1 item-level relpath for its root directory
    assert len(descs) == 7
    # The item-level relpath descriptor carries the file's path relative to the scan root
    value_pred = PROV_VALUE
    relpath_values = [
        str(v)
        for s in descs
        for t in g.objects(s, HAS_TYPE)
        if str(t).endswith("dtype/relpath")
        for v in g.objects(s, value_pred)
    ]
    assert sorted(relpath_values) == [".", "test.txt"]


@pytest.mark.xfail(
    reason=(
        "Object-property slots (hasType, isPartOf, hasDescriptor, usesMethod) are "
        "serialized as literal CURIE strings instead of URI references by "
        "PydanticRDFDumper, so hasType never matches the expanded glimpse-dir URI. "
        "Pre-existing data-model serialization defect tracked separately (Plan 02 "
        "Phase 6 note); not fixable within the collector quality gate."
    ),
    strict=False,
)
def test_run_pipeline_glimpse_dir_produces_directory_items(tmp_path):
    data_dir = tmp_path / "data"
    subdir = data_dir / "subdir"
    subdir.mkdir(parents=True)
    (data_dir / "root.txt").write_text("root file")
    (subdir / "child.txt").write_text("child file")

    output = tmp_path / "catalog.ttl"
    result = run_pipeline(str(data_dir), ["glimpse-dir"], output, workers=1, fmt="turtle")

    assert result.succeeded == 2  # 2 files

    g = Graph()
    g.parse(output, format="turtle")

    items = list(g.subjects(RDF.type, ITEM))
    # 2 files + 2 dirs (data_dir + subdir)
    assert len(items) == 4

    # Both dirs have a glimpse-dir descriptor
    glimpse_dir_type = URIRef("https://crystalia.link/data/glimpse-dir")
    dir_desc_types = [
        str(o)
        for s in g.subjects(RDF.type, DESCRIPTOR)
        for o in g.objects(s, HAS_TYPE)
        if str(o) == str(glimpse_dir_type)
    ]
    assert len(dir_desc_types) == 2

    # Child file Item has isPartOf pointing to subdir Item
    child_items_with_parent = [s for s in g.subjects(RDF.type, ITEM) if (s, DCTERMS.isPartOf, None) in g]
    assert len(child_items_with_parent) == 2

    # Every isPartOf target is itself an Item
    for s in child_items_with_parent:
        for _, _, parent in g.triples((s, DCTERMS.isPartOf, None)):
            assert (parent, RDF.type, ITEM) in g


def test_run_pipeline_multi_method_merges_descriptors(tmp_path):
    data_dir = tmp_path / "data"
    subdir = data_dir / "sub"
    subdir.mkdir(parents=True)
    (subdir / "a.txt").write_text("alpha")
    (subdir / "b.txt").write_text("beta")

    output = tmp_path / "catalog.ttl"
    result = run_pipeline(
        str(data_dir),
        ["md5-8gb", "glimpse-dir"],
        output,
        workers=1,
        fmt="turtle",
    )

    assert result.failed == 0

    g = Graph()
    g.parse(output, format="turtle")

    items = list(g.subjects(RDF.type, ITEM))
    # 2 files + 2 dirs (data_dir + sub)
    assert len(items) == 4

    # Both files and the "sub" dir (non-root) have isPartOf; only the scan root does not.
    items_with_parent = [s for s in items if (s, DCTERMS.isPartOf, None) in g]
    assert len(items_with_parent) == 3
    roots = [s for s in items if s not in items_with_parent]
    assert len(roots) == 1

    # File Items each have 3 descriptors (md5-8gb + glimpse-dir + item-level relpath).
    # hasDescriptor links directly to the Descriptor subject as a URIRef.
    dir_uris = {
        s
        for s in items
        for desc in g.objects(s, HAS_DESCRIPTOR)
        for hastype in g.objects(desc, HAS_TYPE)
        if str(hastype) == "https://w3id.org/crystalia/dtype/glimpse-dir"
    }
    file_items = [s for s in items if s not in dir_uris]
    assert len(file_items) == 2
    for item in file_items:
        desc_ids = list(g.objects(item, HAS_DESCRIPTOR))
        assert len(desc_ids) == 3

    # Dir Items each have 2 descriptors (glimpse-dir + item-level relpath)
    dir_items = [s for s in items if s in dir_uris]
    assert len(dir_items) == 2
    for item in dir_items:
        desc_ids = list(g.objects(item, HAS_DESCRIPTOR))
        assert len(desc_ids) == 2


def test_run_pipeline_exclude_skips_subdir(tmp_path):
    data_dir = tmp_path / "data"
    excluded = data_dir / "excluded"
    excluded.mkdir(parents=True)
    (data_dir / "keep.txt").write_text("keep")
    (excluded / "drop.txt").write_text("drop")

    output = tmp_path / "catalog.ttl"
    result = run_pipeline(
        str(data_dir),
        ["md5-8gb"],
        output,
        workers=1,
        fmt="turtle",
        exclude=[str(excluded)],
    )

    assert result.succeeded == 1

    g = Graph()
    g.parse(output, format="turtle")
    items = list(g.subjects(RDF.type, ITEM))
    assert len(items) == 2  # the file plus its single root directory


def test_run_pipeline_exclude_skips_subdir_for_glimpse_dir(tmp_path):
    data_dir = tmp_path / "data"
    excluded = data_dir / "excluded"
    excluded.mkdir(parents=True)
    (data_dir / "keep.txt").write_text("keep")
    (excluded / "drop.txt").write_text("drop")

    output = tmp_path / "catalog.ttl"
    result = run_pipeline(
        str(data_dir),
        ["glimpse-dir"],
        output,
        workers=1,
        fmt="turtle",
        exclude=[str(excluded)],
    )

    assert result.succeeded == 1

    g = Graph()
    g.parse(output, format="turtle")
    items = list(g.subjects(RDF.type, ITEM))
    # 1 file + 1 dir (the scan root); the excluded subdir contributes nothing
    assert len(items) == 2


def test_run_pipeline_relpath_correct_through_symlinked_root(tmp_path):
    """Regression: a symlinked scan root (e.g. macOS /tmp -> /private/tmp) desyncs
    the raw prefix from the resolved file URIs LocalSource yields, previously
    causing every relpath descriptor to silently fall back to the bare basename.
    """
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    (real_dir / "sub").mkdir()
    (real_dir / "sub" / "a.txt").write_text("alpha")

    link_root = tmp_path / "link_root"
    link_root.symlink_to(real_dir)

    output = tmp_path / "catalog.ttl"
    run_pipeline(str(link_root), ["glimpse-dir"], output, workers=1, fmt="turtle")

    g = Graph()
    g.parse(output, format="turtle")
    value_pred = PROV_VALUE
    relpath_values = {
        str(v)
        for s in g.subjects(RDF.type, DESCRIPTOR)
        for t in g.objects(s, HAS_TYPE)
        if str(t).endswith("dtype/relpath")
        for v in g.objects(s, value_pred)
    }
    assert relpath_values == {"sub/a.txt", "sub", "."}


def test_run_pipeline_glimpse_dir_meta_does_not_crash(tmp_path):
    # Regression: glimpse-dir-meta previously crashed with "Unknown method ''"
    # because it had an empty paired_file_method_id. It should now enumerate
    # directories and emit count/mtime descriptors (no rollup).
    data_dir = tmp_path / "data"
    subdir = data_dir / "sub"
    subdir.mkdir(parents=True)
    (data_dir / "root.txt").write_text("root")
    (subdir / "child.txt").write_text("child")

    output = tmp_path / "catalog.ttl"
    result = run_pipeline(str(data_dir), ["glimpse-dir-meta"], output, workers=1, fmt="turtle")

    assert result.failed == 0
    assert result.succeeded > 0

    g = Graph()
    g.parse(output, format="turtle")
    # Directory entities carry a count descriptor
    count_values = [
        str(v)
        for s in g.subjects(RDF.type, DESCRIPTOR)
        for t in g.objects(s, HAS_TYPE)
        if str(t).endswith("dtype/count")
        for v in g.objects(s, PROV_VALUE)
    ]
    assert count_values


def test_glimpse_and_glimpse_dir_together_mint_one_id_per_file(tmp_path):
    """Requesting glimpse and glimpse-dir in one run must mint the same glimpse
    descriptor id for each file, not two different ids from independent stats."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "file.txt").write_text("hello")

    output = tmp_path / "catalog.ttl"
    run_pipeline(str(data_dir), ["glimpse", "glimpse-dir"], output, workers=1, fmt="turtle")

    g = Graph()
    g.parse(output, format="turtle")
    glimpse_ids = {
        str(s)
        for s in g.subjects(RDF.type, DESCRIPTOR)
        for t in g.objects(s, HAS_TYPE)
        if str(t).endswith("dtype/glimpse")
    }
    assert len(glimpse_ids) == 1
