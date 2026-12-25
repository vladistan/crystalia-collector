import sys
import threading
import time
import types

import httpx
import pytest
from structlog.testing import capture_logs

from crystalia_collector.store.config import StoreProfile, load_profile
from crystalia_collector.store.errors import PushError, StoreError
from crystalia_collector.store.http import StoreClient
from crystalia_collector.store.push import push
from tests.store.support import write_survey
from tests.store.test_http import make_profile

SECRET = "ssm-s3cret-value"
PARAM = "/crystalia/store/lab/password"
TOML = (
    'default_endpoint = "lab"\n[endpoints.lab]\nurl = "http://h:7878/query"\nendpoint_type = "oxigraph"\n'
    'auth_type = "basic"\nusername = "bob"\n'
)
SSM_FIELDS = f'password_ssm_parameter = "{PARAM}"\naws_profile = "p1"\naws_region = "us-east-1"\n'


class FakeSsm:
    def __init__(self, error=None, delay=0.0):
        self.delay = delay
        self.calls = []
        self.error = error
        self.lock = threading.Lock()

    def get_parameter(self, **kwargs):
        with self.lock:
            self.calls.append(kwargs)
        time.sleep(self.delay)
        if self.error:
            raise self.error
        return {"Parameter": {"Value": SECRET}}


def write(tmp_path, text, mode=0o600):
    path = tmp_path / "store.toml"
    path.write_text(text)
    path.chmod(mode)
    return path


def ssm_profile(**over):
    values = {"auth_type": "basic", "username": "bob", "password_ssm_parameter": PARAM}
    values.update(over)
    return make_profile(**values)


def echo_auth(seen):
    def handler(request):
        seen.append(request.headers.get("authorization", ""))
        return httpx.Response(200, json={"boolean": True})

    return handler


def basic_header(password):
    return str(httpx.BasicAuth("bob", password)._auth_header)


def test_ssm_fields_load(tmp_path):
    profile = load_profile(write(tmp_path, TOML + SSM_FIELDS))
    assert isinstance(profile, StoreProfile)
    assert (profile.password_ssm_parameter, profile.aws_profile, profile.aws_region) == (PARAM, "p1", "us-east-1")
    assert profile.password == ""


def test_ssm_fields_default_empty(tmp_path):
    profile = load_profile(write(tmp_path, TOML))
    assert (profile.password_ssm_parameter, profile.aws_profile, profile.aws_region) == ("", "", "")


@pytest.mark.parametrize("key", ["password_ssm_parameter", "aws_profile", "aws_region"])
def test_ssm_field_must_be_string(tmp_path, key):
    err = load_profile(write(tmp_path, TOML + f"{key} = 5\n"))
    assert isinstance(err, StoreError)
    assert key in err.message


def test_password_and_ssm_together_is_refused(tmp_path):
    err = load_profile(write(tmp_path, TOML + SSM_FIELDS + 'password = "x"\n'))
    assert isinstance(err, StoreError)
    assert err.kind == "config"
    assert "not both" in err.message


def test_passwordless_file_with_wide_mode_loads(tmp_path):
    assert isinstance(load_profile(write(tmp_path, TOML + SSM_FIELDS, mode=0o644)), StoreProfile)


def test_load_profile_makes_no_aws_call(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "boto3", None)
    assert isinstance(load_profile(write(tmp_path, TOML + SSM_FIELDS)), StoreProfile)


@pytest.mark.parametrize("verb", ["ask", "select"])
def test_stub_supplies_password(verb):
    seen, ssm = [], FakeSsm()
    client = StoreClient(ssm_profile(), transport=httpx.MockTransport(echo_auth(seen)), ssm_client=ssm)
    if verb == "ask":
        assert client.ask("health") is True
    else:
        client.select("SELECT * {}", "x")
    assert seen == [basic_header(SECRET)]
    assert ssm.calls == [{"Name": PARAM, "WithDecryption": True}]


def test_digest_auth_uses_resolved_password():
    ssm, calls = FakeSsm(), []

    def handler(request):
        calls.append(request.headers.get("authorization", ""))
        if len(calls) == 1:
            challenge = 'Digest realm="r", nonce="n1", qop="auth", algorithm=MD5'
            return httpx.Response(401, headers={"www-authenticate": challenge})
        return httpx.Response(200, json={"boolean": True})

    client = StoreClient(ssm_profile(auth_type="digest"), transport=httpx.MockTransport(handler), ssm_client=ssm)
    assert client.ask("health") is True
    assert calls[1].startswith("Digest ")
    assert 'username="bob"' in calls[1]


def test_literal_password_never_calls_ssm():
    seen, ssm = [], FakeSsm()
    profile = ssm_profile(password="literal")
    StoreClient(profile, transport=httpx.MockTransport(echo_auth(seen)), ssm_client=ssm).ask("health")
    assert ssm.calls == []
    assert seen == [basic_header("literal")]


def test_ssm_called_once_across_requests():
    seen, ssm = [], FakeSsm()
    client = StoreClient(ssm_profile(), transport=httpx.MockTransport(echo_auth(seen)), ssm_client=ssm)
    for _ in range(5):
        client.ask("health")
    assert len(ssm.calls) == 1
    assert seen == [basic_header(SECRET)] * 5


def test_ssm_called_once_across_threads():
    seen, ssm = [], FakeSsm(delay=0.05)
    client = StoreClient(ssm_profile(), transport=httpx.MockTransport(echo_auth(seen)), ssm_client=ssm)
    start_line = threading.Barrier(8)

    def work():
        start_line.wait()
        client.ask("health")

    threads = [threading.Thread(target=work) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(ssm.calls) == 1
    assert seen == [basic_header(SECRET)] * 8


class BoomError(Exception):
    pass


def failing_client():
    ssm = FakeSsm(error=BoomError(f"denied for {SECRET}"))
    never = httpx.MockTransport(lambda request: pytest.fail("request sent"))
    return StoreClient(ssm_profile(aws_profile="p1", aws_region="eu-west-1"), transport=never, ssm_client=ssm), ssm


def test_failure_is_config_error_naming_target():
    client, _ = failing_client()
    err = client.ask("health")
    assert isinstance(err, StoreError)
    assert err.kind == "config"
    for part in ("lab", PARAM, "p1", "eu-west-1", "BoomError"):
        assert part in err.message
    assert SECRET not in err.message


def test_failure_is_remembered_not_retried():
    client, ssm = failing_client()
    client.ask("health")
    client.ask("health")
    assert len(ssm.calls) == 1


def test_failure_surfaces_as_push_config_error(tmp_path):
    client, _ = failing_client()
    out = push(write_survey(tmp_path), client.profile, client=client)
    assert isinstance(out, PushError)
    assert out.kind == "config"
    assert PARAM in out.message


def test_secret_absent_from_repr_logs_and_errors():
    seen, ssm = [], FakeSsm()
    client = StoreClient(ssm_profile(), transport=httpx.MockTransport(echo_auth(seen)), ssm_client=ssm)
    with capture_logs() as logs:
        client.ask("health")
        bad, _ = failing_client()
        err = bad.ask("health")
    shown = [repr(client), str(client), repr(client.profile), str(client.profile), repr(logs), repr(err)]
    assert all(SECRET not in text for text in shown)
    assert SECRET not in repr(vars(client.profile))


def test_default_client_builds_session_from_profile_fields(monkeypatch):
    made = {}
    ssm = FakeSsm()

    class Session:
        def __init__(self, profile_name=None):
            made["profile"] = profile_name

        def client(self, name, region_name=None):
            made["client"] = (name, region_name)
            return ssm

    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(Session=Session))
    seen = []
    profile = ssm_profile(aws_profile="p9", aws_region="ap-south-1")
    StoreClient(profile, transport=httpx.MockTransport(echo_auth(seen))).ask("health")
    assert made == {"profile": "p9", "client": ("ssm", "ap-south-1")}
    assert seen == [basic_header(SECRET)]


def test_default_client_uses_none_for_empty_fields(monkeypatch):
    made = {}

    class Session:
        def __init__(self, profile_name=None):
            made["profile"] = profile_name

        def client(self, name, region_name=None):
            made["region"] = region_name
            return FakeSsm()

    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(Session=Session))
    StoreClient(ssm_profile(), transport=httpx.MockTransport(echo_auth([]))).ask("health")
    assert made == {"profile": None, "region": None}
