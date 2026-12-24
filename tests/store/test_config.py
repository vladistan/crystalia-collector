from pathlib import Path

import pytest

from crystalia_collector.store.config import (
    StoreProfile,
    default_config_path,
    load_profile,
    safe_url,
)
from crystalia_collector.store.errors import StoreError

OXI = 'default_endpoint = "lab"\n[endpoints.lab]\nurl = "http://h:7878/query"\nendpoint_type = "oxigraph"\n'


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv("CRYSTALIA_STORE_CONFIG", raising=False)
    monkeypatch.delenv("CRYSTALIA_STORE_PROFILE", raising=False)


def write(tmp_path, text, mode=0o600, name="store.toml"):
    path = tmp_path / name
    path.write_text(text)
    path.chmod(mode)
    return path


def test_default_path_is_under_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert default_config_path() == Path(tmp_path) / ".config" / "crystalia" / "store.toml"


def test_env_overrides_path(monkeypatch, tmp_path):
    path = write(tmp_path, OXI, name="other.toml")
    monkeypatch.setenv("CRYSTALIA_STORE_CONFIG", str(path))
    assert default_config_path() == path
    profile = load_profile()
    assert isinstance(profile, StoreProfile)
    assert profile.name == "lab"


def test_default_path_is_read_when_no_path_given(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".config" / "crystalia").mkdir(parents=True)
    write(tmp_path / ".config" / "crystalia", OXI)
    assert isinstance(load_profile(), StoreProfile)


def test_env_profile_overrides_default_endpoint(monkeypatch, tmp_path):
    text = OXI + '[endpoints.second]\nurl = "http://other:7878/query"\nendpoint_type = "oxigraph"\n'
    path = write(tmp_path, text)
    monkeypatch.setenv("CRYSTALIA_STORE_PROFILE", "second")
    profile = load_profile(path)
    assert profile.name == "second"
    assert profile.url == "http://other:7878/query"


def test_unknown_profile_is_config_error_naming_it(tmp_path):
    path = write(tmp_path, OXI.replace('"lab"\n[', '"ghost"\n[', 1))
    err = load_profile(path)
    assert isinstance(err, StoreError)
    assert err.kind == "config"
    assert "ghost" in err.message


def test_missing_default_endpoint_is_config_error(tmp_path):
    err = load_profile(write(tmp_path, '[endpoints.lab]\nurl = "http://h/query"\n'))
    assert isinstance(err, StoreError)
    assert "default_endpoint" in err.message


def test_missing_file_is_config_error_naming_path(tmp_path):
    path = tmp_path / "absent.toml"
    err = load_profile(path)
    assert isinstance(err, StoreError)
    assert err.kind == "config"
    assert str(path) in err.message
    assert "CRYSTALIA_STORE_CONFIG" in err.message


def test_malformed_toml_is_config_error_with_line(tmp_path):
    err = load_profile(write(tmp_path, 'default_endpoint = "lab"\n[endpoints\nurl = 1\n'))
    assert isinstance(err, StoreError)
    assert err.kind == "config"
    assert "line 2" in err.message


@pytest.mark.parametrize(
    "url",
    ["", "not a url", "ftp://h/query", "http:///query"],
    ids=["empty", "no-scheme", "wrong-scheme", "no-host"],
)
def test_bad_url_is_config_error(tmp_path, url):
    text = f'default_endpoint = "lab"\n[endpoints.lab]\nurl = "{url}"\nendpoint_type = "oxigraph"\n'
    err = load_profile(write(tmp_path, text))
    assert isinstance(err, StoreError)
    assert err.kind == "config"


def test_missing_url_is_config_error(tmp_path):
    err = load_profile(write(tmp_path, 'default_endpoint = "lab"\n[endpoints.lab]\nendpoint_type = "oxigraph"\n'))
    assert isinstance(err, StoreError)
    assert "url" in err.message


def test_endpoints_table_wrong_shape_is_config_error(tmp_path):
    err = load_profile(write(tmp_path, 'default_endpoint = "lab"\nendpoints = 3\n'))
    assert isinstance(err, StoreError)
    assert err.kind == "config"


def test_profile_table_wrong_shape_is_config_error(tmp_path):
    err = load_profile(write(tmp_path, 'default_endpoint = "lab"\n[endpoints]\nlab = 3\n'))
    assert isinstance(err, StoreError)
    assert "lab" in err.message


@pytest.mark.parametrize(
    ("body", "update", "gsp"),
    [
        ('endpoint_type = "oxigraph"\nurl = "http://h:7878/query"', "http://h:7878/update", "http://h:7878/store"),
        (
            'endpoint_type = "marklogic"\nurl = "http://h:8000/v1/graphs/sparql"',
            "http://h:8000/v1/graphs/sparql",
            "http://h:8000/v1/graphs",
        ),
        (
            'endpoint_type = "generic"\nurl = "http://h/sparql"\ngsp_url = "http://h/gsp"',
            "http://h/sparql",
            "http://h/gsp",
        ),
    ],
    ids=["oxigraph", "marklogic", "generic"],
)
def test_url_derivation_per_type(tmp_path, body, update, gsp):
    profile = load_profile(write(tmp_path, f'default_endpoint = "lab"\n[endpoints.lab]\n{body}\n'))
    assert isinstance(profile, StoreProfile)
    assert (profile.update_url, profile.gsp_url) == (update, gsp)


def test_explicit_urls_win(tmp_path):
    body = (
        'url = "http://h:7878/query"\nendpoint_type = "oxigraph"\nupdate_url = "http://u/up"\ngsp_url = "http://g/gs"'
    )
    profile = load_profile(write(tmp_path, f'default_endpoint = "lab"\n[endpoints.lab]\n{body}\n'))
    assert (profile.update_url, profile.gsp_url) == ("http://u/up", "http://g/gs")


def test_generic_without_gsp_url_is_config_error(tmp_path):
    body = 'url = "http://h/sparql"\nendpoint_type = "generic"'
    err = load_profile(write(tmp_path, f'default_endpoint = "lab"\n[endpoints.lab]\n{body}\n'))
    assert isinstance(err, StoreError)
    assert "gsp_url" in err.message


def test_oxigraph_url_not_ending_in_query_needs_explicit_urls(tmp_path):
    body = 'url = "http://h/sparql"\nendpoint_type = "oxigraph"'
    err = load_profile(write(tmp_path, f'default_endpoint = "lab"\n[endpoints.lab]\n{body}\n'))
    assert isinstance(err, StoreError)
    assert "/query" in err.message


def test_unknown_endpoint_type_is_config_error(tmp_path):
    body = 'url = "http://h/query"\nendpoint_type = "neo4j"'
    err = load_profile(write(tmp_path, f'default_endpoint = "lab"\n[endpoints.lab]\n{body}\n'))
    assert isinstance(err, StoreError)
    assert "neo4j" in err.message


def test_timeout_defaults(tmp_path):
    profile = load_profile(write(tmp_path, OXI))
    assert (profile.timeout, profile.upload_timeout) == (30.0, 1800.0)


def test_file_defaults_then_profile_values_win(tmp_path):
    text = (
        'default_endpoint = "a"\ndefault_timeout = 5.0\ndefault_upload_timeout = 60.0\n'
        '[endpoints.a]\nurl = "http://h/query"\nendpoint_type = "oxigraph"\n'
        '[endpoints.b]\nurl = "http://h/query"\nendpoint_type = "oxigraph"\ntimeout = 7\nupload_timeout = 9\n'
    )
    path = write(tmp_path, text)
    a = load_profile(path)
    assert (a.timeout, a.upload_timeout) == (5.0, 60.0)
    b = load_profile(path, env={"CRYSTALIA_STORE_PROFILE": "b"})
    assert (b.timeout, b.upload_timeout) == (7.0, 9.0)


@pytest.mark.parametrize("field", ["timeout", "upload_timeout"])
@pytest.mark.parametrize("value", ["0", "-1", '"fast"'])
def test_bad_timeout_is_config_error(tmp_path, field, value):
    body = f'url = "http://h/query"\nendpoint_type = "oxigraph"\n{field} = {value}'
    err = load_profile(write(tmp_path, f'default_endpoint = "lab"\n[endpoints.lab]\n{body}\n'))
    assert isinstance(err, StoreError)
    assert field in err.message


ML = (
    'default_endpoint = "ml"\n[endpoints.ml]\nurl = "http://h:8000/v1/graphs/sparql"\n'
    'endpoint_type = "marklogic"\nauth_type = "digest"\nusername = "bob"\npassword = "s3cret"\ndatabase = "db1"\n'
)


def test_credentials_and_database_are_read(tmp_path):
    profile = load_profile(write(tmp_path, ML))
    assert (profile.auth_type, profile.username, profile.password, profile.database) == (
        "digest",
        "bob",
        "s3cret",
        "db1",
    )


@pytest.mark.parametrize(
    "mode", [0o644, 0o660, 0o604, 0o700], ids=["group-other-read", "group-write", "other-read", "exec"]
)
def test_password_file_with_wide_mode_is_refused(tmp_path, mode):
    path = write(tmp_path, ML, mode=mode)
    err = load_profile(path)
    assert isinstance(err, StoreError)
    assert err.kind == "config"
    assert "chmod 600" in err.message
    assert str(path) in err.message
    assert "s3cret" not in err.message


@pytest.mark.parametrize("mode", [0o600, 0o400], ids=["600", "400"])
def test_password_file_with_narrow_mode_is_read(tmp_path, mode):
    assert isinstance(load_profile(write(tmp_path, ML, mode=mode)), StoreProfile)


def test_wide_mode_without_password_is_read(tmp_path):
    assert isinstance(load_profile(write(tmp_path, OXI, mode=0o644)), StoreProfile)


def test_wide_mode_with_password_in_unused_profile_is_refused(tmp_path):
    text = OXI + '[endpoints.other]\nurl = "http://h/query"\nendpoint_type = "oxigraph"\npassword = "x"\n'
    err = load_profile(write(tmp_path, text, mode=0o644))
    assert isinstance(err, StoreError)
    assert "chmod 600" in err.message


def test_auth_needs_a_username(tmp_path):
    body = 'url = "http://h/query"\nendpoint_type = "oxigraph"\nauth_type = "basic"'
    err = load_profile(write(tmp_path, f'default_endpoint = "lab"\n[endpoints.lab]\n{body}\n'))
    assert isinstance(err, StoreError)
    assert "username" in err.message


def test_unknown_auth_type_is_config_error(tmp_path):
    body = 'url = "http://h/query"\nendpoint_type = "oxigraph"\nauth_type = "kerberos"'
    err = load_profile(write(tmp_path, f'default_endpoint = "lab"\n[endpoints.lab]\n{body}\n'))
    assert isinstance(err, StoreError)
    assert "kerberos" in err.message


def test_repr_str_and_describe_hide_password(tmp_path):
    profile = load_profile(write(tmp_path, ML))
    for text in (repr(profile), str(profile), profile.describe(), f"{profile}"):
        assert "s3cret" not in text
    assert profile.describe() == "ml http://h:8000/v1/graphs/sparql"


def test_describe_strips_userinfo_from_url(tmp_path):
    body = 'url = "http://bob:s3cret@h:7878/query"\nendpoint_type = "oxigraph"'
    profile = load_profile(write(tmp_path, f'default_endpoint = "lab"\n[endpoints.lab]\n{body}\n', mode=0o600))
    assert isinstance(profile, StoreProfile)
    for text in (repr(profile), profile.describe(), safe_url(profile.url)):
        assert "s3cret" not in text
        assert "bob" not in text
    assert profile.describe() == "lab http://h:7878/query"


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("http://u:p@h:1/q", "http://h:1/q"),
        ("http://u@h/q", "http://h/q"),
        ("https://h/q?a=1", "https://h/q?a=1"),
        ("http://[::1]:7878/q", "http://[::1]:7878/q"),
    ],
)
def test_safe_url(raw, clean):
    assert safe_url(raw) == clean


def test_unreadable_file_is_config_error(tmp_path):
    err = load_profile(tmp_path)
    assert isinstance(err, StoreError)
    assert err.kind == "config"


def test_non_utf8_file_is_config_error(tmp_path):
    path = tmp_path / "store.toml"
    path.write_bytes(b"\xff\xfe\x00")
    path.chmod(0o600)
    err = load_profile(path)
    assert isinstance(err, StoreError)
    assert err.kind == "config"
