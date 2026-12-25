"""Endpoint profiles read from a TOML file outside the repositories."""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from crystalia_collector.store.errors import StoreError

CONFIG_ENV = "CRYSTALIA_STORE_CONFIG"
PROFILE_ENV = "CRYSTALIA_STORE_PROFILE"
DEFAULT_TIMEOUT = 30.0
DEFAULT_UPLOAD_TIMEOUT = 1800.0
ENDPOINT_TYPES = ("oxigraph", "marklogic", "generic")
AUTH_TYPES = ("none", "basic", "digest")


def safe_url(url: str) -> str:
    """Return `url` without user:password@."""
    parts = urlsplit(url)
    host = parts.netloc.rpartition("@")[2]
    return urlunsplit(parts._replace(netloc=host))


@dataclass(frozen=True, repr=False)
class StoreProfile:
    """One store endpoint; repr and str never show the password.

    `password_ssm_parameter` names an AWS Systems Manager (SSM) SecureString read at connect time.
    """

    name: str
    url: str
    update_url: str
    gsp_url: str
    endpoint_type: str
    timeout: float
    upload_timeout: float
    auth_type: str
    username: str
    password: str
    database: str
    password_ssm_parameter: str = ""
    aws_profile: str = ""
    aws_region: str = ""

    def describe(self) -> str:
        """Profile name and query URL, without credentials."""
        return f"{self.name} {safe_url(self.url)}"

    def __repr__(self) -> str:
        return f"StoreProfile({self.describe()!r}, type={self.endpoint_type!r}, auth={self.auth_type!r})"


def default_config_path(env: Mapping[str, str] | None = None) -> Path:
    """The path named by CRYSTALIA_STORE_CONFIG, else ~/.config/crystalia/store.toml."""
    env = os.environ if env is None else env
    named = env.get(CONFIG_ENV)
    if named:
        return Path(named).expanduser()
    return Path.home() / ".config" / "crystalia" / "store.toml"


def load_profile(path: Path | None = None, env: Mapping[str, str] | None = None) -> StoreProfile | StoreError:
    """Read the active profile; a bad file gives a config StoreError, never a raise."""
    env = os.environ if env is None else env
    path = default_config_path(env) if path is None else path
    where = str(path)

    def fail(message: str) -> StoreError:
        return StoreError("config", "config", where, None, message, "")

    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return fail(f"No store config at {where}. Create it or set {CONFIG_ENV}.")
    except (OSError, UnicodeDecodeError) as exc:
        return fail(f"Cannot read store config {where}: {exc}")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        return fail(f"Store config {where} is not valid TOML: {exc}")

    endpoints = data.get("endpoints", {})
    if not isinstance(endpoints, dict):
        return fail(f"Store config {where}: endpoints must be a table of profiles.")
    for key, value in endpoints.items():
        if not isinstance(value, dict):
            return fail(f"Store config {where}: profile {key!r} must be a table.")
    try:
        wide = bool(path.stat().st_mode & 0o177)
    except OSError as exc:
        return fail(f"Cannot read store config {where}: {exc}")
    if wide and _holds_password(endpoints):
        return fail(f"Store config {where} holds a password and is readable by others. Run: chmod 600 {where}")

    name = env.get(PROFILE_ENV) or data.get("default_endpoint")
    if not isinstance(name, str) or not name:
        return fail(f"Store config {where} has no default_endpoint and {PROFILE_ENV} is unset.")
    table = endpoints.get(name)
    if table is None:
        return fail(f"Store config {where} has no profile named {name!r}.")
    return _build(name, table, data, where)


def _holds_password(endpoints: dict[str, Any]) -> bool:
    return any(t.get("password") for t in endpoints.values())


def _build(name: str, table: dict[str, Any], data: dict[str, Any], where: str) -> StoreProfile | StoreError:
    def fail(message: str) -> StoreError:
        return StoreError("config", "config", where, None, f"Profile {name!r}: {message}", "")

    url = table.get("url")
    parts = urlsplit(url if isinstance(url, str) else "")
    if not isinstance(url, str) or parts.scheme not in ("http", "https") or not parts.hostname:
        shown = safe_url(url) if isinstance(url, str) else url
        return fail(f"url must be an http or https URL, got {shown!r}.")
    etype = table.get("endpoint_type", "generic")
    if etype not in ENDPOINT_TYPES:
        return fail(f"endpoint_type {etype!r} is not one of {', '.join(ENDPOINT_TYPES)}.")
    auth = table.get("auth_type", "none")
    if auth not in AUTH_TYPES:
        return fail(f"auth_type {auth!r} is not one of {', '.join(AUTH_TYPES)}.")
    username = str(table.get("username", ""))
    ssm: dict[str, str] = {}
    for key in ("password_ssm_parameter", "aws_profile", "aws_region"):
        value = table.get(key, "")
        if not isinstance(value, str):
            return fail(f"{key} must be a string.")
        ssm[key] = value
    if table.get("password") and ssm["password_ssm_parameter"]:
        return fail("set either password or password_ssm_parameter, not both.")
    if auth != "none" and not username:
        return fail(f"auth_type {auth} needs a username.")
    timeouts: dict[str, float] = {}
    for key, fallback in (("timeout", DEFAULT_TIMEOUT), ("upload_timeout", DEFAULT_UPLOAD_TIMEOUT)):
        value = table.get(key, data.get(f"default_{key}", fallback))
        if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
            return fail(f"{key} must be a positive number, got {value!r}.")
        timeouts[key] = float(value)
    derived = _derive(etype, url, table)
    if isinstance(derived, str):
        return fail(derived)
    return StoreProfile(
        name=name,
        url=url,
        update_url=derived[0],
        gsp_url=derived[1],
        endpoint_type=etype,
        timeout=timeouts["timeout"],
        upload_timeout=timeouts["upload_timeout"],
        auth_type=auth,
        username=username,
        password=str(table.get("password", "")),
        database=str(table.get("database", "")),
        **ssm,
    )


def _derive(etype: str, url: str, table: dict[str, Any]) -> tuple[str, str] | str:
    """Update and Graph Store Protocol (GSP) URLs, or a message when they cannot be derived."""
    update = table.get("update_url")
    gsp = table.get("gsp_url")
    parts = urlsplit(url)
    if etype == "oxigraph":
        if not parts.path.endswith("/query") and not (update and gsp):
            return "oxigraph url must end in /query, or set update_url and gsp_url."
        root = urlunsplit(parts._replace(path=parts.path.removesuffix("/query"), query="", fragment=""))
        return update or f"{root}/update", gsp or f"{root}/store"
    if etype == "marklogic":
        root = urlunsplit(parts._replace(path="/v1/graphs", query="", fragment=""))
        return update or url, gsp or root
    if not gsp:
        return "generic endpoint_type needs gsp_url."
    return update or url, gsp
