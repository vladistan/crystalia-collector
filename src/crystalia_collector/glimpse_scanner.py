"""Scan a prefix and build Glimpse descriptors for all files and directories."""

import os
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime

import sentry_sdk

from crystalia_collector.glimpse_compute import build_file_descriptor
from crystalia_collector.glimpse_dir_compute import build_dir_descriptor
from crystalia_collector.method.glimpse import GlimpseBase
from crystalia_collector.method.glimpse_dir import GlimpseDirBase
from crystalia_collector.progress import MethodTick, ProgressTick
from crystalia_collector.scan_paths import ancestor_uris as _ancestor_uris
from crystalia_collector.scan_paths import dir_basename as _dir_basename
from crystalia_collector.scan_paths import parent_uri as _parent_uri
from crystalia_collector.source import FileObject, Source
from crystalia_data_model.datamodel.linkml_crystalia import Descriptor

# Alias: (basename, top-level descriptor) pair used for rollup inputs
ChildEntry = tuple[str, Descriptor]


def _dir_mtime(dir_uri: str, fallback_children: list[FileObject]) -> datetime:
    """Mtime for a directory: real stat on local, max-child-mtime on S3."""
    if dir_uri.startswith("s3://"):
        if not fallback_children:
            return datetime.fromtimestamp(0, UTC)
        return max(fo.mtime for fo in fallback_children)
    return datetime.fromtimestamp(os.stat(dir_uri).st_mtime, UTC)


def scan_files(
    prefix: str,
    source: Source,
    file_method: GlimpseBase,
    exclude: list[str] | None = None,
    listing: list[FileObject] | None = None,
    callback: Callable[[ProgressTick], None] | None = None,
) -> list[tuple[FileObject, Descriptor, list[Descriptor]]]:
    """Compute Glimpse file descriptors for all files under prefix."""
    file_method_id = file_method.id or ""
    if listing is not None:
        file_objs = listing
    else:
        with sentry_sdk.start_span(op="list_files", name=prefix) as span:
            file_objs = list(source.list_files(prefix, exclude))
            span.set_data("num_files", len(file_objs))

    total = len(file_objs)
    done = 0
    if callback:
        callback(MethodTick(file_method_id, "files", total, done))

    results: list[tuple[FileObject, Descriptor, list[Descriptor]]] = []
    with sentry_sdk.start_span(op="build_file_descriptors", name=file_method.id or "") as span:
        span.set_data("num_files", len(file_objs))
        for file_obj in file_objs:
            with sentry_sdk.start_span(op="build_file_descriptor", name=file_obj.basename):
                top, children = build_file_descriptor(file_obj, file_method, source)
            results.append((file_obj, top, children))
            done += 1
            if callback:
                callback(MethodTick(file_method_id, "files", total, done))

    if callback:
        callback(MethodTick(file_method_id, "files", total, done, end=True))
    return results


def scan_with_dirs(
    prefix: str,
    source: Source,
    file_method: GlimpseBase,
    dir_method: GlimpseDirBase,
    exclude: list[str] | None = None,
    listing: list[FileObject] | None = None,
    callback: Callable[[ProgressTick], None] | None = None,
) -> tuple[
    list[tuple[FileObject, Descriptor, list[Descriptor]]],
    list[tuple[str, Descriptor, list[Descriptor]]],
]:
    """Compute Glimpse file and directory descriptors for all items under prefix.

    Directories are processed bottom-up so that parent rollups include child
    directory descriptors. Returns:
        file_results: (file_obj, top_descriptor, child_descriptors) per file
        dir_results:  (dir_uri, top_descriptor, child_metadata_descriptors), leaf-first
    """
    dir_method_id = dir_method.id or ""
    file_objs = listing if listing is not None else list(source.list_files(prefix, exclude))

    # Ancestor dirs for every file, computed first so the start event's total
    # covers both files and directories.
    all_dir_uris: set[str] = set()
    for file_obj in file_objs:
        all_dir_uris.add(_parent_uri(file_obj.uri))
        for ancestor in _ancestor_uris(file_obj.uri, prefix):
            all_dir_uris.add(ancestor)

    total = len(file_objs) + len(all_dir_uris)
    done = 0
    if callback:
        callback(MethodTick(dir_method_id, "files", total, done))

    # Step 1: compute all file descriptors
    file_results: list[tuple[FileObject, Descriptor, list[Descriptor]]] = []
    for file_obj in file_objs:
        top, children = build_file_descriptor(file_obj, file_method, source)
        file_results.append((file_obj, top, children))
        done += 1
        if callback:
            callback(MethodTick(dir_method_id, "files", total, done))

    # Step 2: collect direct children (files) grouped by parent directory URI
    # basename is stripped of path prefix per design spec
    dir_file_children: dict[str, list[tuple[str, Descriptor, FileObject]]] = defaultdict(list)
    for file_obj, file_top, _ in file_results:
        dir_file_children[_parent_uri(file_obj.uri)].append((file_obj.basename, file_top, file_obj))

    # Step 3: process directories deepest-first (longer URI = deeper in tree)
    sorted_dirs = sorted(all_dir_uris, key=len, reverse=True)

    # Holds already-computed dir top descriptors for use in parent rollups
    computed_dir_tops: dict[str, Descriptor] = {}

    dir_results: list[tuple[str, Descriptor, list[Descriptor]]] = []

    for dir_uri in sorted_dirs:
        base = _dir_basename(dir_uri)

        # Direct file children of this directory
        file_entries: list[ChildEntry] = [
            (basename, file_top) for (basename, file_top, _) in dir_file_children.get(dir_uri, [])
        ]

        # Direct subdirectory children (already computed, leaf-first ordering ensures this)
        subdir_entries: list[ChildEntry] = [
            (_dir_basename(child_uri), child_top)
            for child_uri, child_top in computed_dir_tops.items()
            if _parent_uri(child_uri) == dir_uri
        ]

        # Merge and sort all direct children by basename
        all_children: list[ChildEntry] = sorted(
            file_entries + subdir_entries,
            key=lambda x: x[0],
        )

        fallback_file_objs = [fo for (_, _, fo) in dir_file_children.get(dir_uri, [])]
        mtime = _dir_mtime(dir_uri, fallback_file_objs)

        top, dir_children = build_dir_descriptor(
            dir_basename=base,
            dir_mtime=mtime,
            method=dir_method,
            child_descriptors=all_children,
            expected=len(all_children),
        )
        computed_dir_tops[dir_uri] = top
        dir_results.append((dir_uri, top, dir_children))
        done += 1
        if callback:
            callback(MethodTick(dir_method_id, "files", total, done))

    if callback:
        callback(MethodTick(dir_method_id, "files", total, done, end=True))
    return file_results, dir_results
