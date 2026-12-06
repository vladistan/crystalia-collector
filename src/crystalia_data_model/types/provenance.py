"""Provenance nodes: methods, agents, associations, locations, the survey and its catalog.

``Method``, ``Collector``, operator ``Agent``, ``Association``, ``Host`` and ``StorageLocation`` nodes are content-addressed, so one
node is reused across every survey that shares it. A ``Survey`` gets a fresh, unique IRI per run
and links the methods, root items, agents and host of that run; its ``Catalog`` shares that IRI's
suffix and holds what the run wrote. None of these is a ``Descriptor``, so they are minted here
rather than through :mod:`crystalia_data_model.types.canonical`.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from datetime import datetime
from uuid import uuid4

from crystalia_data_model.datamodel import linkml_crystalia as _model
from crystalia_data_model.datamodel.linkml_crystalia import (
    Agent,
    Association,
    Catalog,
    Collector,
    Survey,
    Host,
    Item,
    Location,
    Method,
    Person,
    Role,
    SoftwareAgent,
    StorageLocation,
)
from crystalia_data_model.types.registry import CRYD_CURIE_PREFIX

_METHOD_NAMESPACE = "method/"
_SURVEY_NAMESPACE = "survey/"
_CATALOG_NAMESPACE = "catalog/"

SCHEMA_IRI = f"https://w3id.org/crystalia/schema/{_model.version}"
"""The data model version a catalog conforms to, written as ``Catalog.conformsTo``."""
_AGENT_NAMESPACE = "agent/"
_LOCATION_NAMESPACE = "location/"
_ASSOCIATION_NAMESPACE = "association/"
_ROLE_NAMESPACE = "role/"


def _digest(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()  # noqa: S324 - identity digest, not security


def _line(key: str, value: str) -> str:
    return f"{key}={len(value.encode())}:{value}"


def canonical_parameters(parameters: Mapping[str, str] | None) -> str:
    """The canonical parameter string: sorted, length-prefixed ``key=len:value`` lines."""
    lines = sorted(_line(key, value) for key, value in (parameters or {}).items())
    return "\n".join(lines)


def mint_method(name: str, parameters: Mapping[str, str] | None = None, *, comment: str | None = None) -> Method:
    """One ``Method`` node per (name, parameters); param order and dict identity are irrelevant."""
    params = canonical_parameters(parameters)
    payload = (_line("name", name) + "\n" + _line("parameters", params)).encode()
    method_id = f"{CRYD_CURIE_PREFIX}{_METHOD_NAMESPACE}{_digest(payload)}"
    return Method(id=method_id, label=name, comment=comment, parameters=params or None)


def mint_collector(
    version: str | None,
    name: str = "crystalia-collector",
    *,
    build: str | None = None,
    repository: str | None = None,
    revision_of: SoftwareAgent | None = None,
    on_behalf_of: Iterable[Agent] = (),
) -> Collector:
    """One ``Collector`` node per (name, version, build).

    ``build`` pins the exact code: a commit id, a package URL or a Software
    Heritage id. ``repository`` is the URL of the source. ``revision_of`` is the
    release this one replaces and ``on_behalf_of`` the agents it acted for;
    neither is part of the id.
    """
    payload = "\n".join((_line("name", name), _line("version", version or ""), _line("build", build or ""))).encode()
    agent_id = f"{CRYD_CURIE_PREFIX}{_AGENT_NAMESPACE}{_digest(payload)}"
    principals = [str(a.id) for a in on_behalf_of]
    return Collector(
        id=agent_id,
        label=name,
        softwareVersion=version,
        identifier=[build] if build else None,
        codeRepository=repository,
        wasRevisionOf=[str(revision_of.id)] if revision_of is not None else None,
        actedOnBehalfOf=principals or None,
    )


def mint_operator(name: str, *, uri: str | None = None, host: Host | None = None) -> Person:
    """The human who started a survey.

    The id is ``uri`` when the person has one, such as an ORCID. Otherwise it
    comes from the account name and, when given, the host of that account, so
    one name on two machines is two nodes.
    """
    if uri is not None:
        return Person(id=uri, label=name)
    payload = "\n".join((_line("operator", name), _line("host", str(host.id) if host is not None else ""))).encode()
    return Person(id=f"{CRYD_CURIE_PREFIX}{_AGENT_NAMESPACE}{_digest(payload)}", label=name)


def mint_software_agent(
    name: str,
    version: str | None = None,
    *,
    build: str | None = None,
    repository: str | None = None,
    on_behalf_of: Iterable[Agent] = (),
) -> SoftwareAgent:
    """A software agent other than the collector, such as an AI agent that started a survey.

    One node per (name, version, build). ``on_behalf_of`` names the agents it
    acted for, usually the person who launched it; it is not part of the id.
    """
    payload = "\n".join(
        (_line("software", name), _line("version", version or ""), _line("build", build or ""))
    ).encode()
    principals = [str(a.id) for a in on_behalf_of]
    return SoftwareAgent(
        id=f"{CRYD_CURIE_PREFIX}{_AGENT_NAMESPACE}{_digest(payload)}",
        label=name,
        softwareVersion=version,
        identifier=[build] if build else None,
        codeRepository=repository,
        actedOnBehalfOf=principals or None,
    )


def mint_role(name: str) -> Role:
    """One ``Role`` node per name, such as ``collector`` or ``operator``."""
    payload = _line("role", name).encode()
    return Role(id=f"{CRYD_CURIE_PREFIX}{_ROLE_NAMESPACE}{_digest(payload)}", label=name)


def mint_host(name: str, locator: str | None = None, *, operating_system: str | None = None) -> Host:
    """One ``Host`` node per hostname.

    ``locator`` is an optional address such as ``ssh://name``. Neither it nor
    ``operating_system`` is part of the id, so an upgraded host stays one node.
    """
    payload = _line("host", name).encode()
    host_id = f"{CRYD_CURIE_PREFIX}{_LOCATION_NAMESPACE}{_digest(payload)}"
    return Host(id=host_id, label=name, locator=locator, operatingSystem=operating_system)


def mint_storage_location(
    locator: str,
    label: str | None = None,
    *,
    host: Host | None = None,
    part_of: Location | None = None,
) -> StorageLocation:
    """One ``StorageLocation`` node per locator, the full URI of one copy of a dataset.

    The id comes from the locator alone, so ``label`` is free for a display name.
    ``host`` is the machine a local or mounted path lives on; ``part_of`` is a
    larger place that contains this one.
    """
    payload = _line("locator", locator).encode()
    location_id = f"{CRYD_CURIE_PREFIX}{_LOCATION_NAMESPACE}{_digest(payload)}"
    return StorageLocation(
        id=location_id,
        label=label or locator,
        locator=locator,
        onHost=str(host.id) if host is not None else None,
        isPartOf=str(part_of.id) if part_of is not None else None,
    )


def mint_association(agent: Agent, method: Method | None = None, *, role: Role | None = None) -> Association:
    """One ``Association`` node per (agent, method, role).

    The agent had that role in the activity and, when a method is given,
    followed it as its plan.
    """
    plan = str(method.id) if method is not None else ""
    part = str(role.id) if role is not None else ""
    payload = "\n".join((_line("agent", str(agent.id)), _line("plan", plan), _line("role", part))).encode()
    association_id = f"{CRYD_CURIE_PREFIX}{_ASSOCIATION_NAMESPACE}{_digest(payload)}"
    label = agent.label
    if role is not None:
        label += f" as {role.label}"
    if method is not None:
        label += f" following {method.label}"
    return Association(id=association_id, label=label, agent=str(agent.id), hadPlan=plan or None, hadRole=part or None)


def _default_label(kind: str, roots: list[Item], started: datetime | None) -> str:
    parts = [kind]
    if roots:
        parts.append("of " + ", ".join(r.label for r in roots))
    if started is not None:
        parts.append("at " + started.isoformat())
    return " ".join(parts)


def record_survey(
    started: datetime | None,
    ended: datetime | None,
    methods: Iterable[Method] = (),
    roots: Iterable[Item] = (),
    *,
    agents: Iterable[Agent] = (),
    associations: Iterable[Association] = (),
    host: Host | None = None,
    cli_options: str | None = None,
    label: str | None = None,
    runtime_platform: str | None = None,
) -> Survey:
    """A new, uniquely-IRI'd ``Survey`` linking its methods, root items, agents and host.

    The caller mints the linked nodes and writes them next to the survey. The
    place the survey read from goes on each root item as a ``StorageLocation``.
    ``associations`` repeat ``agents`` and ``methods`` in PROV's qualified form.
    Without ``label`` the survey is named after its roots and start time.
    ``runtime_platform`` is the interpreter the run used, such as ``Python 3.12.4``.
    Pass the result to :func:`mint_catalog` to describe what the run wrote.
    """
    survey_id = f"{CRYD_CURIE_PREFIX}{_SURVEY_NAMESPACE}{uuid4()}"
    methods = list(methods)
    roots = list(roots)
    uses_method = [str(m.id) for m in methods]
    uses_root = [str(r.id) for r in roots]
    associated = [str(a.id) for a in agents]
    qualified = [str(a.id) for a in associations]
    return Survey(
        id=survey_id,
        label=label or _default_label("survey", roots, started),
        startedAtTime=started,
        endedAtTime=ended,
        usesMethod=uses_method or None,
        usesRoot=uses_root or None,
        wasAssociatedWith=associated or None,
        qualifiedAssociation=qualified or None,
        atLocation=str(host.id) if host is not None else None,
        cliOptions=cli_options,
        runtimePlatform=runtime_platform,
    )


def mint_catalog(
    survey: Survey | None,
    roots: Iterable[Item] = (),
    *,
    item_count: int | None = None,
    descriptor_count: int | None = None,
    label: str | None = None,
    derived_from: Iterable[Catalog] = (),
    identifiers: Iterable[str] = (),
    license: str | None = None,
) -> Catalog:
    """The ``Catalog`` a survey wrote, or a merged catalog derived from others.

    A surveyed catalog takes the IRI suffix of its survey. A merged catalog
    has no survey: pass ``None`` and its sources as ``derived_from``.
    Without ``label`` the catalog takes the labels of its roots. ``identifiers``
    and ``license`` describe the dataset; ``conformsTo`` is always :data:`SCHEMA_IRI`.
    """
    roots = list(roots)
    if survey is not None:
        suffix = str(survey.id).removeprefix(f"{CRYD_CURIE_PREFIX}{_SURVEY_NAMESPACE}")
    else:
        suffix = str(uuid4())
    has_root = [str(r.id) for r in roots]
    sources = [str(c.id) for c in derived_from]
    external_ids = list(identifiers)
    return Catalog(
        id=f"{CRYD_CURIE_PREFIX}{_CATALOG_NAMESPACE}{suffix}",
        label=label or ", ".join(r.label for r in roots) or "catalog",
        wasGeneratedBy=str(survey.id) if survey is not None else None,
        wasDerivedFrom=sources or None,
        hasRoot=has_root or None,
        itemCount=item_count,
        descriptorCount=descriptor_count,
        identifier=external_ids or None,
        license=license,
        conformsTo=SCHEMA_IRI,
    )


__all__ = [
    "SCHEMA_IRI",
    "canonical_parameters",
    "mint_association",
    "mint_catalog",
    "mint_collector",
    "mint_host",
    "mint_method",
    "mint_operator",
    "mint_role",
    "mint_software_agent",
    "mint_storage_location",
    "record_survey",
]
