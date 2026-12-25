import json
import os
import sys
import time
from enum import IntEnum
from pathlib import Path
from typing import Annotated

import sentry_sdk
import structlog
import typer

from crystalia_collector.config import get_settings
from crystalia_collector.monitoring import cli_transaction, configure_logging, init_monitoring, mark_active_span_failed
from crystalia_collector.progress import MethodTick, ProgressEmitter, resolve_sink
from crystalia_collector.source import detect_source
from crystalia_collector.util import human_readable_size
from crystalia_collector.work import (
    HarvestIncompleteError,
    _process_task_file_tolerant,
    combine_descriptors,
    list_dir,
    run_pipeline,
    write_partials_manifest,
    write_sidecar,
)

GB = 2**30

log = structlog.get_logger()

app = typer.Typer(no_args_is_help=True)


class ExitCode(IntEnum):
    """Process exit codes; `push` uses the 10 to 13 range.

    PUSH_FAILED: store, transport or batch error. REFUSED: file not pushable.
    CANCELLED: SIGTERM or SIGINT, after cleanup. CONFIG: profile or extra missing.
    """

    OK = 0
    ERROR = 1
    PUSH_FAILED = 10
    REFUSED = 11
    CANCELLED = 12
    CONFIG = 13


@app.callback()
def main() -> None:
    """Crystalia Collector CLI."""
    settings = get_settings()
    init_monitoring(dsn=settings.sentry_dsn, traces_sample_rate=settings.sentry_traces_sample_rate)
    configure_logging(json_output=settings.log_json)


@app.command(name="list")
def list_files(
    prefix: str,
    task_dir: Path | None = None,
    method_id: str = get_settings().default_method_id,
    exclude: Annotated[
        list[str] | None,
        typer.Option("--exclude", help="Path(s) under prefix to skip entirely (repeatable)"),
    ] = None,
) -> None:
    """List files in an S3 bucket or local directory."""
    try:
        num_files, total_size = list_dir(prefix, method_id, task_dir, exclude)
        log.info("listing_complete", num_files=num_files, total_size=human_readable_size(total_size))
    except Exception as exc:
        log.error("listing_failed", error=str(exc))
        raise typer.Exit(code=ExitCode.ERROR) from exc


@app.command()
def annotate(
    task_file: str,
    output_file: str = get_settings().default_output_file,
    partials_dir: Annotated[
        Path | None,
        typer.Option("--partials-dir", help="Write a patch-up manifest here on failure"),
    ] = None,
) -> None:
    """Annotate files with metadata from a task file (local or S3 entries).

    Writes descriptors to `output_file` (Turtle, no Items, no survey/catalog --
    partition output is intermediate) and a `(dir, name, child IRI)`
    sidecar to `output_file + ".sidecar"` for `merge` to reconstruct directory
    membership.
    """
    with cli_transaction("annotate") as txn:
        txn.set_tag("task_file", task_file)
        txn.set_tag("output_file", output_file)
        txn.set_tag("partials_dir", str(partials_dir) if partials_dir else None)
        try:
            results, failed_lines = _process_task_file_tolerant(task_file)
            if failed_lines:
                if partials_dir:
                    write_partials_manifest(partials_dir, Path(output_file), failed_lines, [d for _, d in results])
                msg = f"{len(failed_lines)} entries failed to hash; harvest incomplete"
                raise HarvestIncompleteError(msg)
            tmp_output = Path(f"{output_file}.tmp")
            combine_descriptors([], tmp_output, "turtle", descriptors=[d for _, d in results])
            os.replace(tmp_output, output_file)
            write_sidecar(Path(f"{output_file}.sidecar"), results)
            log.info("annotations_complete", output_file=output_file)
        except Exception as exc:
            log.error("annotations_failed", error=str(exc))
            mark_active_span_failed()
            sentry_sdk.capture_exception(exc)
            raise typer.Exit(code=ExitCode.ERROR) from exc


@app.command()
def checksum(uri: str, offset: int = 0, length: int | None = None) -> None:
    """Compute checksum of a file."""
    try:
        source = detect_source(uri)
        log.info("computing_checksum", uri=uri)
        result = source.compute_checksum(uri, offset, length)
        log.info("checksum_complete", checksum=result)
    except Exception as exc:
        log.error("checksum_failed", error=str(exc))
        raise typer.Exit(code=ExitCode.ERROR) from exc


@app.command()
def combine(
    input_dir: Annotated[Path, typer.Argument(help="Directory containing annotation Turtle files")],
    output: Annotated[Path, typer.Option("-o", "--output", help="Output file path")] = Path("catalog.ttl"),
    fmt: Annotated[
        str,
        typer.Option("-f", "--format", help="Output format (turtle or text)"),
    ] = get_settings().default_format,
) -> None:
    """Combine individual annotation files into a single catalog."""
    try:
        # local imports: defer the heavy RDF stack (rdflib + linkml_runtime) and
        # data model until the combine command actually runs.
        from rdflib import Graph

        from crystalia_collector.rdf import model_from_rdf
        from crystalia_data_model.datamodel.linkml_crystalia import Item

        items = []
        for ttl_file in sorted(input_dir.glob("*.ttl")):
            g = Graph()
            g.parse(ttl_file, format="turtle")
            item = model_from_rdf(g, Item)
            items.append(item)

        combine_descriptors(items, output, fmt)
        log.info("combine_complete", output=str(output), num_items=len(items))
    except Exception as exc:
        log.error("combine_failed", error=str(exc))
        raise typer.Exit(code=ExitCode.ERROR) from exc


@app.command()
def run(
    source: Annotated[str, typer.Argument(help="Local directory path to process")],
    output: Annotated[Path, typer.Option("-o", "--output", help="Output file path")] = Path("catalog.ttl"),
    method: Annotated[
        list[str] | None,
        typer.Option("--method", help="Descriptor method(s) to run (repeatable)"),
    ] = None,
    workers: Annotated[
        int,
        typer.Option("-w", "--workers", help="Number of parallel workers"),
    ] = get_settings().default_workers,
    fmt: Annotated[
        str,
        typer.Option("-f", "--format", help="Output format (turtle or text)"),
    ] = get_settings().default_format,
    verbose: Annotated[bool, typer.Option("-v", "--verbose", help="Enable verbose per-file logging")] = False,
    partials_dir: Annotated[
        Path | None,
        typer.Option("--partials-dir", help="Write a patch-up manifest here on failure"),
    ] = None,
    exclude: Annotated[
        list[str] | None,
        typer.Option("--exclude", help="Path(s) under source to skip entirely (repeatable)"),
    ] = None,
    progress_socket: Annotated[
        str | None,
        typer.Option(
            "--progress-socket",
            help="Unix datagram socket for progress events; else $CRYSTALIA_PROGRESS_SOCKET",
        ),
    ] = None,
    progress_json: Annotated[
        bool,
        typer.Option("--progress-json", help="Write progress events as JSON lines to stdout"),
    ] = False,
) -> None:
    """Run the full pipeline: list, process, and combine files into a catalog."""
    if source.startswith("s3://"):
        typer.echo("Error: S3 sources are not supported by the run command. Use list + annotate instead.")
        raise typer.Exit(code=ExitCode.ERROR)

    method_ids = method if method else [get_settings().default_method_id]

    with cli_transaction("run") as txn:
        txn.set_tag("source", source)
        txn.set_tag("methods", ",".join(method_ids))
        txn.set_tag("workers", workers)
        txn.set_tag("format", fmt)
        txn.set_tag("output", str(output))
        sink = resolve_sink(progress_socket, progress_json)
        try:
            if sink is not None:
                # A sink is active: run_pipeline emits the full event stream to it.
                # No spinner, since its stderr output would interleave with a
                # --progress-json stdout stream.
                emitter = ProgressEmitter(sink, time.monotonic)
                result = run_pipeline(
                    source,
                    method_ids,
                    output,
                    workers,
                    fmt,
                    verbose=verbose,
                    progress_callback=emitter.send,
                    partials_dir=partials_dir,
                    exclude=exclude,
                )
            else:
                # local imports: lazy-load the optional rich progress UI so it is only
                # imported when no sink is active.
                from rich.console import Console
                from rich.progress import Progress, SpinnerColumn, TextColumn

                console = Console(stderr=True)

                with Progress(
                    SpinnerColumn(),
                    TextColumn("[progress.description]{task.description}"),
                    TextColumn("{task.completed} files"),
                    console=console,
                    transient=True,
                ) as progress:
                    task_id = progress.add_task("Processing...", total=None)
                    last_done: dict[str, int] = {}

                    def update_progress(tick: object) -> None:
                        if isinstance(tick, MethodTick):
                            progress.update(task_id, advance=tick.done - last_done.get(tick.method_id, 0))
                            last_done[tick.method_id] = tick.done

                    result = run_pipeline(
                        source,
                        method_ids,
                        output,
                        workers,
                        fmt,
                        verbose=verbose,
                        progress_callback=update_progress,
                        partials_dir=partials_dir,
                        exclude=exclude,
                    )

            if sink is None:
                # With a sink active, run_end already conveys completion; keep
                # stdout to JSON lines only and stderr free of the spinner.
                typer.echo(f"Processed {result.succeeded} files, {result.failed} failed, output: {output}")
        except Exception as exc:
            log.error("run_failed", error=str(exc))
            mark_active_span_failed()
            sentry_sdk.capture_exception(exc)
            raise typer.Exit(code=ExitCode.ERROR) from exc


@app.command()
def merge(
    listing_manifest: Annotated[Path, typer.Argument(help="Listing manifest written by `list`")],
    partition_output: Annotated[
        list[Path],
        typer.Argument(help="Turtle output(s) from `annotate`; each needs a matching .sidecar"),
    ],
    output: Annotated[Path, typer.Option("-o", "--output", help="Output file path")] = Path("catalog.ttl"),
    root: Annotated[str, typer.Option("--root", help="Source root recorded on the survey")] = "",
    method: Annotated[
        list[str] | None,
        typer.Option("--method", help="Method id(s) used to produce the partitions (repeatable)"),
    ] = None,
) -> None:
    """Merge `annotate` partition outputs into one DM-valid catalog with one survey and catalog."""
    try:
        from crystalia_collector.merge import merge as merge_impl

        merge_impl(listing_manifest, partition_output, output, root, method or [])
        log.info("merge_complete", output=str(output))
    except Exception as exc:
        log.error("merge_failed", error=str(exc))
        sentry_sdk.capture_exception(exc)
        raise typer.Exit(code=ExitCode.ERROR) from exc


@app.command()
def push(
    ttl: Path,
    profile: Annotated[str, typer.Option("--profile", help="Store profile name")],
    config: Annotated[Path | None, typer.Option("--config", help="Store config TOML (default: user config)")] = None,
) -> None:
    """Upload a finished survey Turtle file to the central store.

    Stdout holds one JSON object per line: progress, then result, cancelled or error.
    Human text goes to stderr. SIGTERM and SIGINT stop the push and delete what it sent.
    """
    try:
        from crystalia_collector.store.command import run_push
    except ImportError:
        message = f"{ttl.resolve()}: the store extra is missing; run pip install 'crystalia-collector[store]'"
        sys.stdout.write(json.dumps({"type": "error", "kind": "config", "message": message}) + "\n")
        sys.stdout.flush()
        sys.stderr.write(message + "\n")
        raise typer.Exit(code=ExitCode.CONFIG) from None
    code = ExitCode[run_push(ttl, profile, config, sys.stdout, sys.stderr)]
    raise typer.Exit(code=code)


@app.command(name="test-sentry")
def test_sentry() -> None:
    """Send a test event to Sentry to verify integration."""
    settings = get_settings()
    if not settings.sentry_dsn:
        typer.echo("SENTRY_DSN is not configured. Set it via CRYSTALIA_SENTRY_DSN or SENTRY_DSN env var.")
        raise typer.Exit(code=ExitCode.ERROR)
    init_monitoring(dsn=settings.sentry_dsn, traces_sample_rate=settings.sentry_traces_sample_rate)
    try:
        raise RuntimeError("Sentry test exception from crystalia-collector")
    except RuntimeError:
        # local import: only needed for the opt-in Sentry self-test command.
        import sentry_sdk

        sentry_sdk.capture_exception()
        sentry_sdk.flush()
    typer.echo("Test event sent to Sentry. Check your Sentry dashboard to verify.")
    sys.exit(ExitCode.OK)


if __name__ == "__main__":
    app()
