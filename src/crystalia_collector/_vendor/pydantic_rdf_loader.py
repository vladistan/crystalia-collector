"""
RDF loader for Pydantic models that uses embedded LinkML metadata.

This loader works with RDF data and converts it back to Pydantic models
using only the embedded linkml_meta without requiring a SchemaView.
"""

import importlib
import logging
import typing
from collections.abc import Callable, Iterable
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any, TextIO

# Sentinel returned by _convert_object_value when a URI cannot be resolved to
# a model instance and no lazy factory is available.  The caller skips adding
# this value to model_data, preventing ValidationError on unresolved refs.
_SKIP: object = object()

from hbreader import FileInfo
from pydantic import BaseModel
from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import RDF

from linkml_runtime.loaders.loader_root import Loader
from linkml_runtime.utils.yamlutils import YAMLRoot

logger = logging.getLogger(__name__)

# Constructing a URIRef runs rdflib's URI-syntax validation (_is_valid_uri), so
# these are built once rather than on every literal's datatype comparison
# (profiled hot in dict_from_pairs: 4 fresh URIRef() calls per literal, each
# re-validating the same fixed XSD URI).
_XSD_INTEGER = URIRef("http://www.w3.org/2001/XMLSchema#integer")
_XSD_DECIMAL = URIRef("http://www.w3.org/2001/XMLSchema#decimal")
_XSD_BOOLEAN = URIRef("http://www.w3.org/2001/XMLSchema#boolean")
_XSD_DATE = URIRef("http://www.w3.org/2001/XMLSchema#date")
# Plain-str forms for _convert_literal_tuple: rdflib.Identifier.__eq__ requires
# matching type, so a plain `str` datatype (the tuple-literal path's input, by
# design never an rdflib type) never equals the URIRef constants above.
_XSD_INTEGER_STR = str(_XSD_INTEGER)
_XSD_DECIMAL_STR = str(_XSD_DECIMAL)
_XSD_BOOLEAN_STR = str(_XSD_BOOLEAN)
_XSD_DATE_STR = str(_XSD_DATE)


class PydanticRDFLoader(Loader):
    """
    Loads RDF data into Pydantic models using embedded LinkML metadata.

    This loader uses the linkml_meta attributes embedded in Pydantic models
    to understand the RDF structure without requiring a separate SchemaView.

    Enhanced with generic capabilities for real-world RDF data:
    - Multilingual string handling with language preferences
    - Smart cardinality handling for external ontology mismatches
    - Complex object instantiation from URI references
    """

    _CURIE_CACHE_MAX = 50_000
    """Per-profile IRI->CURIE cache size cap (see ``dict_from_pairs``'s ``cached``
    param): bounds memory on a long-running harvest over many unique subjects
    rather than growing the cache forever."""

    def __init__(
        self,
        preferred_languages: list[str] | None = None,
        *,
        identity_map: Any = None,
        lazy_loader_factory: Callable[[str, type[BaseModel]], BaseModel] | None = None,
    ):
        """
        Args:
            preferred_languages: Language preference order (e.g., ['en', 'ja', 'de'])
            identity_map: Optional identity map for object deduplication and cycle
                detection. Must support ``.get(type, uri)`` and ``.put(type, uri, instance)``.
                If not provided, an internal dict is used for per-load cycle detection.
            lazy_loader_factory: Optional factory ``(full_uri, target_type) -> BaseModel``
                called when a URIRef has no ``rdf:type`` in the current graph but the
                field expects a complex type.  The factory returns a lazy proxy that
                loads on first field access.  When ``None``, such URIs are silently
                skipped (field omitted from model_data).
        """
        self.preferred_languages = preferred_languages or ["en"]
        self._identity_map = identity_map
        self._lazy_loader_factory = lazy_loader_factory
        # Per-type_class memoization for the graph-free dict_from_pairs path: field
        # resolution and type introspection only depend on target_class, not on the
        # subject or its triples, so both are expensive to redo on every call when
        # the same type_class is loaded thousands of times in one pass.
        self._pairs_profile_cache: dict[type[BaseModel], dict[str, Any]] = {}

    def load(
        self,
        source: str | Graph,
        target_class: type[BaseModel],
        fmt: str = "turtle",
        prefix_map: dict[str, str] | None = None,
        *,
        root_subject: str | None = None,
    ) -> BaseModel:
        """
        Load RDF data into a Pydantic model instance

        :param source: RDF data (file path, string, or Graph)
        :param target_class: Target Pydantic model class
        :param fmt: RDF format if source is string/file
        :param prefix_map: Optional prefix mappings
        :param root_subject: Optional URI string of the root subject to load.
            When provided, ``_find_root_subject`` is skipped and this URI is used
            directly.  Required when the graph contains multiple subjects with the
            same ``rdf:type`` as ``target_class`` (e.g. depth-1 graph assembly).
        :return: Pydantic model instance
        """
        if isinstance(source, Graph):
            graph = source
        else:
            graph = Graph()
            if isinstance(source, str):
                source_stripped = source.strip()
                if (
                    source_stripped.startswith(("@prefix", "PREFIX", "<", "_:", "{", "["))
                    or "\n" in source_stripped
                    or len(source_stripped) > 200
                ):
                    graph.parse(data=source, format=fmt)
                else:
                    graph.parse(source, format=fmt)
            else:
                graph.parse(source, format=fmt)

        if prefix_map:
            for prefix, uri in prefix_map.items():
                graph.namespace_manager.bind(prefix, URIRef(uri))

        global_meta = self._extract_global_metadata(target_class)
        prefixes = self._resolve_prefixes(global_meta)

        # Use caller-provided URI so that multi-subject graphs (depth-1 assembly)
        # always start from the correct node rather than a non-deterministic first match.
        if root_subject is not None:
            root_subject_ref: URIRef = URIRef(root_subject)
        else:
            root_subject_ref = self._find_root_subject(graph, target_class, global_meta, prefixes)

        # Per-load dict acts as a secondary cache when no external identity_map is
        # provided.  Two-phase shell pre-registration (in _convert_subject_to_model)
        # handles circular references without a separate processing/visited set.
        load_cache: dict[tuple[str, str], BaseModel] = {}

        return self._convert_subject_to_model(graph, root_subject_ref, target_class, global_meta, prefixes, load_cache)

    def _resolve_prefixes(self, global_meta: dict[str, Any]) -> dict[str, str]:
        prefixes: dict[str, str] = {}
        if "prefixes" in global_meta:
            for prefix_info in global_meta["prefixes"].values():
                prefixes[prefix_info["prefix_prefix"]] = prefix_info["prefix_reference"]
        return prefixes

    def dict_from_subject_triples(
        self,
        graph: Graph,
        subject: str | URIRef,
        target_class: type[BaseModel],
        prefix_map: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Convert one subject's triples into a plain dict matching target_class's
        fields, without instantiating a Pydantic model or touching the load cache.

        This is the public bulk-extraction entry point: field-name resolution and
        per-triple value conversion (the same work ``load()`` does per subject) run
        directly, skipping model instantiation/shell/cache machinery. Intended for
        callers that need to pull many subjects' field values (e.g. CURIE/value
        lookups across a whole graph) without the cost or object-graph side effects
        of a full ``load()`` per subject.
        """
        subject_ref = subject if isinstance(subject, URIRef) else URIRef(subject)
        global_meta = self._extract_global_metadata(target_class)
        prefixes = dict(prefix_map) if prefix_map else self._resolve_prefixes(global_meta)
        return self._subject_to_dict(graph, subject_ref, target_class, global_meta, prefixes, None)

    def _subject_to_dict(
        self,
        graph: Graph,
        subject: URIRef | BNode,
        target_class: type[BaseModel],
        global_meta: dict[str, Any],
        prefixes: dict[str, str],
        load_cache: dict[tuple[str, str], BaseModel] | None,
    ) -> dict[str, Any]:
        """Build the model_data dict for one subject: field-name resolution plus
        per-triple value conversion. Shared by ``_convert_subject_to_model`` (which
        wraps this in model instantiation/shell/cache handling) and the public
        ``dict_from_subject_triples`` (which returns this dict directly).
        """
        subject_str = str(subject) if not isinstance(subject, BNode) else None

        model_data: dict[str, Any] = {}
        if subject_str:
            model_data["id"] = self._uri_to_curie(subject_str, prefixes)

        for predicate, obj in graph.predicate_objects(subject):
            if predicate == RDF.type:
                continue

            field_name = self._find_field_for_predicate(target_class, predicate, prefixes)
            if not field_name:
                continue

            field_value = self._convert_object_value(
                graph, obj, target_class, field_name, global_meta, prefixes, load_cache
            )

            if field_value is _SKIP:
                continue

            if field_name in model_data:
                if not isinstance(model_data[field_name], list):
                    model_data[field_name] = [model_data[field_name]]
                model_data[field_name].append(field_value)
            else:
                model_data[field_name] = field_value

        self._handle_multilingual_strings(model_data, target_class)
        self._wrap_list_fields(model_data, target_class)
        return model_data

    def _extract_global_metadata(self, model_class: type[BaseModel]) -> dict[str, Any]:
        module = model_class.__module__
        try:
            module_obj = importlib.import_module(module)
            if hasattr(module_obj, "linkml_meta"):
                return module_obj.linkml_meta.root
        except ImportError:
            logger.warning("could not import module %s for %s", module, model_class.__name__)
        return {}

    def _find_root_subject(
        self, graph: Graph, target_class: type[BaseModel], global_meta: dict[str, Any], prefixes: dict[str, str]
    ) -> URIRef:
        """Find the root subject in the graph for the target class.

        Looks for a subject whose rdf:type matches the class URI from metadata.
        When the model has no explicit class_uri, constructs a fallback from
        ``from_schema#ClassName`` (matching the convention used by LinkML
        codegen and schema_utils.get_class_uri).
        """
        class_meta = self._get_class_metadata(target_class)
        class_uri = class_meta.get("class_uri")

        # Build candidate type URIs to search for
        candidate_uris: list[str] = []
        if class_uri:
            candidate_uris.append(self._expand_curie(class_uri, prefixes))

        # Fallback: from_schema#ClassName (same logic as get_class_uri)
        from_schema = class_meta.get("from_schema", global_meta.get("default_range", ""))
        if from_schema:
            candidate_uris.append(f"{from_schema}#{target_class.__name__}")

        for uri in candidate_uris:
            for subject in graph.subjects(RDF.type, URIRef(uri)):
                return subject

        # Last resort: first non-blank subject
        for subject in graph.subjects():
            if not isinstance(subject, BNode):
                return subject

        for subject in graph.subjects():
            return subject

        raise ValueError("No suitable subject found in RDF graph")

    def _get_class_metadata(self, model_class: type[BaseModel]) -> dict[str, Any]:
        if hasattr(model_class, "linkml_meta"):
            return model_class.linkml_meta.root
        return {"name": model_class.__name__}

    def _expand_curie(self, curie_or_uri: str, prefixes: dict[str, str]) -> str:
        if "://" in curie_or_uri:
            return curie_or_uri
        if ":" in curie_or_uri:
            prefix, local = curie_or_uri.split(":", 1)
            if prefix in prefixes:
                return prefixes[prefix] + local
        return curie_or_uri

    def _convert_subject_to_model(
        self,
        graph: Graph,
        subject: URIRef,
        target_class: type[BaseModel],
        global_meta: dict[str, Any],
        prefixes: dict[str, str],
        load_cache: dict[tuple[str, str], BaseModel] | None = None,
    ) -> BaseModel:
        """Convert an RDF subject to a Pydantic model instance.

        Two-phase construction: a shell is pre-registered in the cache before
        predicates are processed so that circular references (A→B→A) find the
        shell rather than recursing infinitely.  After the real instance is built
        its fields are copied in-place to the shell, preserving object identity.
        """
        subject_str = str(subject) if not isinstance(subject, BNode) else None

        # Check cache — may return a pre-registered shell (circular ref) or a
        # fully-built instance from an earlier load.
        if subject_str:
            cached = self._lookup_cache(target_class, subject_str, load_cache)
            if cached is not None:
                return cached

        # Phase 1: pre-register a shell so recursive calls find it in cache.
        shell: BaseModel | None = None
        if subject_str:
            id_curie = self._uri_to_curie(subject_str, prefixes)
            shell = target_class.model_construct(id=id_curie)
            self._store_cache(target_class, subject_str, shell, load_cache)

        model_data = self._subject_to_dict(graph, subject, target_class, global_meta, prefixes, load_cache)

        instance = target_class(**model_data)

        # Copy fields from the validated instance into the shell in-place so
        # any references captured during Phase 1 processing see full data.
        if shell is not None:
            for key, value in instance.__dict__.items():
                object.__setattr__(shell, key, value)
            if hasattr(instance, "__pydantic_fields_set__"):
                object.__setattr__(shell, "__pydantic_fields_set__", instance.__pydantic_fields_set__)
            self._store_cache(target_class, subject_str, shell, load_cache)
            return shell

        return instance

    def _wrap_list_fields(self, model_data: dict[str, Any], target_class: type[BaseModel]) -> None:
        for field_name, field_info in target_class.model_fields.items():
            if field_name not in model_data:
                continue

            if isinstance(model_data[field_name], list):
                continue

            field_type = field_info.annotation
            origin = typing.get_origin(field_type)
            args = typing.get_args(field_type)

            if origin is typing.Union:
                for arg in args:
                    if typing.get_origin(arg) is list:
                        model_data[field_name] = [model_data[field_name]]
                        break
            elif origin is list:
                model_data[field_name] = [model_data[field_name]]

    def _uri_to_curie(self, uri: str, prefixes: dict[str, str]) -> str:
        for prefix, base_uri in prefixes.items():
            if uri.startswith(base_uri):
                return f"{prefix}:{uri[len(base_uri) :]}"
        return uri

    @staticmethod
    def _uri_authority(uri: str) -> str:
        """``scheme://host`` portion of a URI, used to bucket prefixes so the
        ``dict_from_pairs`` hot path only has to test base URIs that could
        plausibly match, instead of scanning every registered prefix.
        """
        scheme_end = uri.find("://")
        if scheme_end == -1:
            return uri
        path_start = uri.find("/", scheme_end + 3)
        return uri if path_start == -1 else uri[:path_start]

    def _build_prefix_index(self, prefixes: dict[str, str]) -> dict[str, list[tuple[str, str]]]:
        """Bucket ``prefixes`` by authority, preserving each bucket's relative
        order from ``prefixes`` so ambiguous overlapping prefixes still resolve
        to the same winner ``_uri_to_curie`` would have picked.
        """
        index: dict[str, list[tuple[str, str]]] = {}
        for prefix, base_uri in prefixes.items():
            index.setdefault(self._uri_authority(base_uri), []).append((prefix, base_uri))
        return index

    def _uri_to_curie_indexed(
        self, uri: str, prefixes: dict[str, str], prefix_index: dict[str, list[tuple[str, str]]]
    ) -> str:
        """Same result as ``_uri_to_curie``, but checks only the base URIs whose
        authority matches ``uri``'s before falling back to a full scan -- avoids
        testing every unrelated prefix (e.g. ``xsd:``, ``qudt:``) on every call.
        """
        candidates = prefix_index.get(self._uri_authority(uri))
        if candidates is not None:
            for prefix, base_uri in candidates:
                if uri.startswith(base_uri):
                    return f"{prefix}:{uri[len(base_uri) :]}"
        return self._uri_to_curie(uri, prefixes)

    def _lookup_cache(
        self,
        target_class: type[BaseModel],
        uri: str,
        load_cache: dict[tuple[str, str], BaseModel] | None = None,
    ) -> BaseModel | None:
        """Check external identity map first, then per-load cache."""
        if self._identity_map is not None:
            hit = self._identity_map.get(target_class, uri)
            if hit is not None:
                return hit
        if load_cache is not None:
            key = (target_class.__name__, uri)
            if key in load_cache:
                return load_cache[key]
        return None

    def _store_cache(
        self,
        target_class: type[BaseModel],
        uri: str,
        instance: BaseModel,
        load_cache: dict[tuple[str, str], BaseModel] | None = None,
    ) -> None:
        """Store in external identity map and per-load cache."""
        if self._identity_map is not None:
            self._identity_map.put(target_class, uri, instance)
        if load_cache is not None:
            load_cache[(target_class.__name__, uri)] = instance

    def _find_field_for_predicate(
        self, model_class: type[BaseModel], predicate: URIRef, prefixes: dict[str, str]
    ) -> str | None:
        predicate_str = str(predicate)

        # Check each field's metadata
        for field_name, field_info in model_class.model_fields.items():
            field_meta = self._get_field_metadata(field_info)

            # Check slot_uri
            slot_uri = field_meta.get("slot_uri")
            if slot_uri:
                expanded_slot_uri = self._expand_curie(slot_uri, prefixes)
                if expanded_slot_uri == predicate_str:
                    return field_name

            # Check exact_mappings
            exact_mappings = field_meta.get("exact_mappings", [])
            for mapping in exact_mappings:
                expanded_mapping = self._expand_curie(mapping, prefixes)
                if expanded_mapping == predicate_str:
                    return field_name

            # Check constructed URI from from_schema + field_name.
            # Try both '#' and '/' separators since ontologies use either.
            from_schema = field_meta.get("from_schema", "")
            slot_name = field_meta.get("name", field_name)
            if from_schema:
                for sep in ("#", "/"):
                    base = from_schema if from_schema.endswith(("/", "#")) else from_schema + sep
                    if base + slot_name == predicate_str or base + field_name == predicate_str:
                        return field_name

        return None

    def _get_field_metadata(self, field_info) -> dict[str, Any]:
        if hasattr(field_info, "json_schema_extra") and field_info.json_schema_extra:
            linkml_meta = field_info.json_schema_extra.get("linkml_meta", {})
            return linkml_meta
        return {}

    def _convert_literal_value(self, obj: Literal) -> Any:
        """Convert an RDF literal to its Python value (datatype/language coercion).

        Graph-independent: shared by the graph-backed ``_convert_object_value``
        and the graph-free ``dict_from_pairs`` path.
        """
        if obj.datatype:
            if obj.datatype == _XSD_INTEGER:
                return int(obj)
            elif obj.datatype == _XSD_DECIMAL:
                return float(obj)
            elif obj.datatype == _XSD_BOOLEAN:
                return str(obj).lower() in ("true", "1")
            elif obj.datatype == _XSD_DATE:
                return date.fromisoformat(str(obj))

        if obj.language:
            return (str(obj), obj.language)
        return str(obj)

    def _convert_literal_tuple(self, lexical: str, datatype: str | None, lang: str | None) -> Any:
        """Convert a ``(lexical, datatype, lang)`` literal tuple to its Python value.

        Same datatype/language coercion as ``_convert_literal_value``, but takes the
        literal's parts directly instead of an ``rdflib.Literal`` -- used by
        ``dict_from_pairs`` so a caller whose source data is not rdflib-native (e.g.
        pyoxigraph) never has to construct a ``Literal`` just to call this API.
        """
        if datatype:
            if datatype == _XSD_INTEGER_STR:
                return int(lexical)
            elif datatype == _XSD_DECIMAL_STR:
                return float(lexical)
            elif datatype == _XSD_BOOLEAN_STR:
                return lexical.lower() in ("true", "1")
            elif datatype == _XSD_DATE_STR:
                return date.fromisoformat(lexical)

        if lang:
            return (lexical, lang)
        return lexical

    def dict_from_pairs(
        self,
        target_class: type[BaseModel],
        subject: str,
        pairs: Iterable[tuple[str, str | tuple[str, str | None, str | None]]],
        prefix_map: dict[str, str] | None = None,
        *,
        iri_to_id: Callable[[str], str] | None = None,
        cached: bool = True,
    ) -> dict[str, Any]:
        """Graph-free counterpart to ``dict_from_subject_triples``: same field-name
        resolution, literal coercion, and list-handling, but takes (predicate,
        object) pairs directly instead of walking an rdflib ``Graph``.

        ``pairs`` holds one subject's triples as ``(predicate_iri, object)``, where
        ``object`` is either a plain IRI string or a ``(lexical, datatype, lang)``
        literal tuple -- ``datatype``/``lang`` are the literal's IRI/language tag or
        ``None``, mirroring ``rdflib.Literal.datatype``/``.language``. No ``Literal``
        is ever constructed. There is no graph to look up a URIRef's own triples, so
        every IRI object is treated as a reference and converted straight to its
        CURIE form -- unlike ``dict_from_subject_triples``/``load()``, this never
        recurses into a nested model instance.

        Built for callers with no rdflib ``Graph`` on hand (e.g. a pyoxigraph-backed
        loader that already has per-subject (predicate, object) pairs and would
        otherwise have to reach into private loader internals to do this mapping).

        Performance: everything that depends only on ``target_class`` (field-name
        resolution, prefixes, type introspection for list/multilingual handling) is
        computed once per class and cached on this loader instance -- see
        ``_pairs_profile``. Reuse one loader instance across many calls (e.g. a
        module-level singleton) to actually get the benefit; a fresh instance per
        call starts the cache over every time.

        ``iri_to_id``, when given, replaces the internal CURIE conversion for every
        IRI (subject and object values) -- an opt-in fast path for a caller that
        already folds IRIs through its own cache (e.g. an ``IdFolder``) and would
        otherwise redo that work a second time here.

        ``cached`` (default ``True``, ignored when ``iri_to_id`` is given) picks
        between two internal paths with identical output: a per-profile IRI->CURIE
        cache (wins big on fields whose values repeat across subjects, e.g. a
        ``hasType``/``format`` value shared by thousands of items) versus the
        uncached ``_uri_to_curie_indexed`` call every time (set ``cached=False`` to
        get this -- it was the only path before this parameter existed, and is
        cheaper on fields whose values are almost always unique per subject, e.g.
        ``hasDescriptor``/``isPartOf`` child refs, where a near-zero cache hit rate
        just adds a lookup+insert for nothing). The cache is capped at
        ``_CURIE_CACHE_MAX`` entries per profile and clears itself on overflow
        rather than growing unbounded across a long-running harvest over many
        unique subjects.
        """
        profile = self._pairs_profile(target_class, prefix_map)
        prefixes = profile["prefixes"]
        prefix_index = profile["prefix_index"]
        predicate_to_field = profile["predicate_to_field"]

        convert: Callable[[str], str]
        if iri_to_id is not None:
            convert = iri_to_id
        elif cached:
            curie_cache: dict[str, str] = profile["curie_cache"]

            def convert(uri: str) -> str:
                hit = curie_cache.get(uri)
                if hit is not None:
                    profile["curie_cache_hits"] += 1
                    return hit
                profile["curie_cache_misses"] += 1
                if len(curie_cache) >= self._CURIE_CACHE_MAX:
                    curie_cache.clear()
                    profile["curie_cache_clears"] += 1
                value = self._uri_to_curie_indexed(uri, prefixes, prefix_index)
                curie_cache[uri] = value
                return value
        else:
            convert = lambda uri: self._uri_to_curie_indexed(uri, prefixes, prefix_index)  # noqa: E731

        model_data: dict[str, Any] = {"id": convert(subject)}

        for predicate, obj in pairs:
            field_name = predicate_to_field.get(predicate)
            if not field_name:
                continue

            field_value = self._convert_literal_tuple(*obj) if isinstance(obj, tuple) else convert(obj)

            if field_name in model_data:
                if not isinstance(model_data[field_name], list):
                    model_data[field_name] = [model_data[field_name]]
                model_data[field_name].append(field_value)
            else:
                model_data[field_name] = field_value

        self._apply_multilingual_fast(model_data, profile["lang_field_kinds"])
        self._apply_list_wrap_fast(model_data, profile["list_fields"])
        return model_data

    def _pairs_profile(
        self,
        target_class: type[BaseModel],
        prefix_map: dict[str, str] | None,
    ) -> dict[str, Any]:
        """Build (once per target_class, then cached) everything dict_from_pairs
        needs that doesn't depend on the subject or its triples: the predicate ->
        field-name map, resolved prefixes, and per-field type-introspection results
        for the multilingual/list-wrap passes.

        ``prefix_map`` is only honored on the first call for a given target_class
        (matching the previous per-call behavior's intent: an explicit override),
        since mixing prefix maps across calls for the same class was never a
        supported use case.
        """
        cached = self._pairs_profile_cache.get(target_class)
        if cached is not None:
            return cached

        global_meta = self._extract_global_metadata(target_class)
        prefixes = dict(prefix_map) if prefix_map else self._resolve_prefixes(global_meta)
        predicate_to_field = self._build_predicate_to_field_map(target_class, prefixes)

        lang_field_kinds: dict[str, str] = {}
        list_fields: set[str] = set()
        for field_name, field_info in target_class.model_fields.items():
            field_type = field_info.annotation
            origin = typing.get_origin(field_type)
            args = typing.get_args(field_type)

            inner_type = field_type
            if origin is typing.Union and args:
                non_none_args = [arg for arg in args if arg is not type(None)]
                if len(non_none_args) == 1:
                    inner_type = non_none_args[0]
            inner_origin = typing.get_origin(inner_type)
            inner_args = typing.get_args(inner_type)

            if inner_type is str:
                lang_field_kinds[field_name] = "scalar_str"
            elif inner_origin is list and inner_args and inner_args[0] is str:
                lang_field_kinds[field_name] = "list_str"

            if origin is list:
                list_fields.add(field_name)
            elif origin is typing.Union:
                for arg in args:
                    if typing.get_origin(arg) is list:
                        list_fields.add(field_name)
                        break

        profile = {
            "prefixes": prefixes,
            "prefix_index": self._build_prefix_index(prefixes),
            "curie_cache": {},
            "curie_cache_hits": 0,
            "curie_cache_misses": 0,
            "curie_cache_clears": 0,
            "predicate_to_field": predicate_to_field,
            "lang_field_kinds": lang_field_kinds,
            "list_fields": list_fields,
        }
        self._pairs_profile_cache[target_class] = profile
        return profile

    def curie_cache_metrics(self, target_class: type[BaseModel]) -> dict[str, int]:
        """Snapshot and reset ``target_class``'s curie_cache hit/miss/clear counts.

        Counts are relative to the previous call -- each call returns the delta
        since it was last read, then zeroes the counters. ``size`` is the cache's
        current entry count (not reset).
        """
        profile = self._pairs_profile(target_class, None)
        metrics = {
            "hits": profile["curie_cache_hits"],
            "misses": profile["curie_cache_misses"],
            "clears": profile["curie_cache_clears"],
            "size": len(profile["curie_cache"]),
        }
        profile["curie_cache_hits"] = 0
        profile["curie_cache_misses"] = 0
        profile["curie_cache_clears"] = 0
        return metrics

    def _build_predicate_to_field_map(
        self,
        model_class: type[BaseModel],
        prefixes: dict[str, str],
    ) -> dict[str, str]:
        """Precompute what ``_find_field_for_predicate`` would resolve for every
        predicate IRI a field could plausibly be matched by, so dict_from_pairs can
        do a single dict lookup per pair instead of scanning every field.

        First field wins a given predicate IRI, matching
        ``_find_field_for_predicate``'s iteration-order semantics.
        """
        mapping: dict[str, str] = {}
        for field_name, field_info in model_class.model_fields.items():
            field_meta = self._get_field_metadata(field_info)
            candidates: list[str] = []

            slot_uri = field_meta.get("slot_uri")
            if slot_uri:
                candidates.append(self._expand_curie(slot_uri, prefixes))

            for exact_mapping in field_meta.get("exact_mappings", []):
                candidates.append(self._expand_curie(exact_mapping, prefixes))

            from_schema = field_meta.get("from_schema", "")
            slot_name = field_meta.get("name", field_name)
            if from_schema:
                for sep in ("#", "/"):
                    base = from_schema if from_schema.endswith(("/", "#")) else from_schema + sep
                    candidates.append(base + slot_name)
                    candidates.append(base + field_name)

            for candidate in candidates:
                if candidate not in mapping:
                    mapping[candidate] = field_name

        return mapping

    def _apply_multilingual_fast(self, model_data: dict[str, Any], lang_field_kinds: dict[str, str]) -> None:
        """Same output as ``_handle_multilingual_strings``, driven by the
        precomputed per-field kind instead of redoing type introspection and
        iterating every model field on each call.
        """
        for field_name, kind in lang_field_kinds.items():
            if field_name not in model_data:
                continue
            value = model_data[field_name]

            if kind == "scalar_str":
                if isinstance(value, tuple) and len(value) == 2:
                    model_data[field_name] = value[0]
                elif isinstance(value, list) and len(value) > 1:
                    model_data[field_name] = self._select_preferred_language_from_tagged_literals(value)
                elif isinstance(value, list) and len(value) == 1 and isinstance(value[0], tuple):
                    model_data[field_name] = value[0][0]
            elif kind == "list_str":
                if isinstance(value, list) and value and isinstance(value[0], tuple):
                    model_data[field_name] = [self._select_preferred_language_from_tagged_literals(value)]
                elif isinstance(value, list):
                    model_data[field_name] = [
                        v[0] if isinstance(v, tuple) and len(v) == 2 else str(v) for v in value
                    ]

    def _apply_list_wrap_fast(self, model_data: dict[str, Any], list_fields: set[str]) -> None:
        """Same output as ``_wrap_list_fields``, driven by the precomputed set of
        list-typed field names instead of redoing type introspection on every call.
        """
        for field_name in list_fields:
            if field_name not in model_data:
                continue
            if isinstance(model_data[field_name], list):
                continue
            model_data[field_name] = [model_data[field_name]]

    def _convert_object_value(
        self,
        graph: Graph,
        obj: URIRef | Literal | BNode,
        model_class: type[BaseModel],
        field_name: str,
        global_meta: dict[str, Any],
        prefixes: dict[str, str],
        load_cache: dict[tuple[str, str], BaseModel] | None = None,
    ) -> Any:
        """Convert an RDF object to appropriate Python value.

        Returns the module-level ``_SKIP`` sentinel when a URIRef resolves to a
        complex field type but its triples are absent from the current graph and
        no ``lazy_loader_factory`` is configured.  Callers must check for this
        sentinel and omit the field from model_data.
        """
        if isinstance(obj, Literal):
            return self._convert_literal_value(obj)

        elif isinstance(obj, URIRef):
            obj_str = str(obj)
            obj_types = list(graph.objects(obj, RDF.type))

            if obj_types:
                # URIRef has rdf:type in the graph — convert to a model instance.
                target_field_class = self._get_field_target_class(model_class, field_name, global_meta)
                if target_field_class:
                    cached = self._lookup_cache(target_field_class, obj_str, load_cache)
                    if cached is not None:
                        return cached
                    # Circular refs are broken by the pre-registered shell in
                    # _convert_subject_to_model; no explicit processing set needed.
                    return self._convert_subject_to_model(
                        graph, obj, target_field_class, global_meta, prefixes, load_cache
                    )
            else:
                # No rdf:type in graph for this URI.  If the field expects a
                # complex type, return a lazy proxy (when factory is available)
                # or _SKIP (so the caller omits the field rather than creating a
                # ValidationError by returning a raw CURIE string).
                target_field_class = self._get_field_target_class(model_class, field_name, global_meta)
                if target_field_class:
                    cached = self._lookup_cache(target_field_class, obj_str, load_cache)
                    if cached is not None:
                        return cached
                    if self._lazy_loader_factory is not None:
                        proxy = self._lazy_loader_factory(obj_str, target_field_class)
                        self._store_cache(target_field_class, obj_str, proxy, load_cache)
                        return proxy
                    return _SKIP

            return self._uri_to_curie(obj_str, prefixes)

        elif isinstance(obj, BNode):
            target_field_class = self._get_field_target_class(model_class, field_name, global_meta)
            if target_field_class:
                return self._convert_subject_to_model(graph, obj, target_field_class, global_meta, prefixes, load_cache)
            return str(obj)

        return str(obj)

    def _get_field_target_class(
        self, model_class: type[BaseModel], field_name: str, global_meta: dict[str, Any]
    ) -> type[BaseModel] | None:
        """Get the target class for a field if it's a complex object.

        Uses the Python type annotation as the source of truth.  When the
        annotation resolves to a primitive type (``str``, ``int``, …) we
        return ``None`` immediately — the metadata ``range`` is not used as a
        fallback in that case because the code generator deliberately chose a
        primitive type (the field is not inlined).
        """
        field_info = model_class.model_fields.get(field_name)
        if not field_info:
            return None

        field_type = field_info.annotation
        origin = typing.get_origin(field_type)
        args = typing.get_args(field_type)

        if origin is typing.Union:
            for arg in args:
                if arg is type(None):
                    continue
                if typing.get_origin(arg) is list:
                    inner_args = typing.get_args(arg)
                    if inner_args and isinstance(inner_args[0], type) and issubclass(inner_args[0], BaseModel):
                        return inner_args[0]
                elif isinstance(arg, type) and issubclass(arg, BaseModel):
                    return arg
        elif origin is list:
            if args and isinstance(args[0], type) and issubclass(args[0], BaseModel):
                return args[0]

        if isinstance(field_type, type) and issubclass(field_type, BaseModel):
            return field_type

        # If the annotation resolved to a known primitive type, trust it and
        # do NOT fall through to the metadata range lookup.  The code
        # generator uses str for non-inlined references intentionally.
        _primitive_types = {str, int, float, bool, bytes, date, datetime, time, Decimal}
        unwrapped = field_type
        if typing.get_origin(unwrapped) is typing.Union:
            non_none = [a for a in typing.get_args(unwrapped) if a is not type(None)]
            if len(non_none) == 1:
                unwrapped = non_none[0]
        if typing.get_origin(unwrapped) is list:
            inner = typing.get_args(unwrapped)
            if inner:
                unwrapped = inner[0]
        if unwrapped in _primitive_types:
            return None

        field_meta = self._get_field_metadata(field_info)
        range_name = field_meta.get("range")

        if not range_name:
            return None

        # Resolve range name to a class from the same module as the model
        module = model_class.__module__
        try:
            module_obj = importlib.import_module(module)
            if hasattr(module_obj, range_name):
                target_class = getattr(module_obj, range_name)
                if isinstance(target_class, type) and issubclass(target_class, BaseModel):
                    return target_class
        except (ImportError, AttributeError):
            logger.warning(
                "could not resolve range %s from %s.%s",
                range_name,
                model_class.__name__,
                field_name,
            )

        return None

    def loads_graph(
        self,
        graph: Graph,
        target_class: type[BaseModel],
        *,
        prefix_map: dict[str, str] | None = None,
        root_subject: str | None = None,
    ) -> BaseModel:
        """
        Load a pre-parsed rdflib Graph into a Pydantic model instance.

        Bypasses the turtle string parsing step, providing better performance
        when you already have a Graph object (e.g., from CONSTRUCT queries
        or subgraph extraction).

        :param graph: Pre-parsed rdflib Graph
        :param target_class: Target Pydantic model class
        :param prefix_map: Optional prefix mappings
        :param root_subject: Optional URI string of the root subject to load.
            When provided, ``_find_root_subject`` is skipped and this URI is
            used directly.  Required when the graph contains multiple subjects
            with the same ``rdf:type`` as ``target_class``.
        :return: Pydantic model instance
        """
        return self.load(graph, target_class, prefix_map=prefix_map, root_subject=root_subject)

    def loads(
        self,
        source: str,
        target_class: type[BaseModel],
        fmt: str = "turtle",
        prefix_map: dict[str, str] | None = None,
        *,
        root_subject: str | None = None,
    ) -> BaseModel:
        """
        Load RDF string into a Pydantic model instance.

        Thin wrapper around :meth:`loads_graph` that parses the string first.

        :param source: RDF string content
        :param target_class: Target Pydantic model class
        :param fmt: RDF format
        :param prefix_map: Optional prefix mappings
        :param root_subject: Optional URI string of the root subject to load.
            Forwarded to ``loads_graph()``.  Use when the graph contains
            multiple subjects with the same ``rdf:type`` as ``target_class``.
        :return: Pydantic model instance
        """
        graph = Graph()
        graph.parse(data=source, format=fmt)
        return self.loads_graph(graph, target_class, prefix_map=prefix_map, root_subject=root_subject)

    def load_any(
        self,
        source: str | dict | TextIO | Path,
        target_class: type[BaseModel | YAMLRoot],
        *,
        base_dir: str | None = None,
        metadata: FileInfo | None = None,
        fmt: str = "turtle",
        prefix_map: dict[str, str] | None = None,
        **_,
    ) -> BaseModel | YAMLRoot | list[BaseModel] | list[YAMLRoot]:
        """
        Load source as an instance of target_class

        :param source: Source file/text/url to load
        :param target_class: Target class
        :param base_dir: Base directory for relative paths
        :param metadata: File metadata
        :param fmt: RDF format
        :param prefix_map: Optional prefix mappings
        :return: Instance of target_class
        """
        # For now, only support Pydantic BaseModel classes
        if not issubclass(target_class, BaseModel):
            raise ValueError("PydanticRDFLoader only supports Pydantic BaseModel classes")

        return self.load(source, target_class, fmt=fmt, prefix_map=prefix_map)

    def _handle_multilingual_strings(self, model_data: dict[str, Any], target_class: type[BaseModel]) -> None:
        """Select preferred language from multilingual string fields.

        Applies to both scalar string fields (``str``, ``Optional[str]``) and
        list-of-string fields (``list[str]``, ``Optional[list[str]]``).
        Language-tagged tuples ``(text, lang)`` are resolved via
        ``preferred_languages``.
        """

        for field_name, field_info in target_class.model_fields.items():
            if field_name not in model_data:
                continue

            value = model_data[field_name]
            field_type = field_info.annotation

            origin = typing.get_origin(field_type)
            args = typing.get_args(field_type)

            # Detect the "inner" type, unwrapping Optional[...]
            inner_type = field_type
            if origin is typing.Union and args:
                non_none_args = [arg for arg in args if arg is not type(None)]
                if len(non_none_args) == 1:
                    inner_type = non_none_args[0]

            inner_origin = typing.get_origin(inner_type)
            inner_args = typing.get_args(inner_type)

            # Case 1: scalar string field (str / Optional[str])
            if inner_type is str:
                if isinstance(value, tuple) and len(value) == 2:
                    model_data[field_name] = value[0]
                elif isinstance(value, list) and len(value) > 1:
                    model_data[field_name] = self._select_preferred_language_from_tagged_literals(value)
                elif isinstance(value, list) and len(value) == 1 and isinstance(value[0], tuple):
                    model_data[field_name] = value[0][0]

            # Case 2: list-of-string field (list[str] / Optional[list[str]])
            elif inner_origin is list and inner_args and inner_args[0] is str:
                if isinstance(value, list) and value and isinstance(value[0], tuple):
                    # All items are language-tagged tuples — select preferred language
                    model_data[field_name] = [self._select_preferred_language_from_tagged_literals(value)]
                elif isinstance(value, list):
                    # Unwrap any stray tuples in the list
                    model_data[field_name] = [v[0] if isinstance(v, tuple) and len(v) == 2 else str(v) for v in value]

    def _select_preferred_language_from_tagged_literals(self, values: list[Any]) -> str:
        """
        Select preferred language from a list that may contain language-tagged literals.

        Real-world RDF data often mixes language-tagged literals (e.g. "Pflanze"@de)
        with untagged literals (e.g. "Grass").  Untagged literals are commonly the
        default/English value, so they should be preferred over non-matching tagged
        values.

        Args:
            values: List that may contain strings or (string, language) tuples

        Returns:
            Selected string value based on language preference
        """
        # Separate language-tagged and non-tagged values
        tagged_values: list[tuple[str, str]] = []
        non_tagged_values: list[str] = []

        for value in values:
            if isinstance(value, tuple) and len(value) == 2:
                tagged_values.append((value[0], value[1]))
            else:
                non_tagged_values.append(str(value))

        # 1. Try each preferred language in tagged values
        for preferred_lang in self.preferred_languages:
            for text, lang_code in tagged_values:
                if lang_code == preferred_lang:
                    return text

        # 2. Fall back to non-tagged values (often the default/English text)
        if non_tagged_values:
            return self._select_preferred_language(non_tagged_values)

        # 3. Last resort: first tagged value alphabetically by language
        if tagged_values:
            tagged_values.sort(key=lambda x: x[1])
            return tagged_values[0][0]

        return str(values[0]) if values else ""

    def _select_preferred_language(self, values: list[str]) -> str:
        """
        Select preferred language from a list of multilingual strings.

        Uses simple heuristics to identify English vs. other languages.
        Future enhancement: proper language detection based on RDF language tags.
        """
        if not values:
            return ""

        if len(values) == 1:
            return values[0]

        # Simple heuristic: prefer ASCII strings (likely English)
        for value in values:
            if all(ord(char) < 128 for char in value):
                return value

        # Fallback to first value
        return values[0]
