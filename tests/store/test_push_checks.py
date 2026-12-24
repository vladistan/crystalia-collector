import pytest

from crystalia_collector.store.errors import PushError
from crystalia_collector.store.push import push
from tests.store.support import FakeStore, write_survey

V4 = "https://w3id.org/crystalia/schema/4.0.0"
END_LINE = '    prov:endedAtTime "2026-01-02T03:04:05+00:00"^^xsd:dateTime ;\n'


def lower_version(text):
    return text.replace(V4, "https://w3id.org/crystalia/schema/3.2.0")


def raise_version(text):
    return text.replace(V4, "https://w3id.org/crystalia/schema/5.0.0")


def drop_conforms(text):
    return text.replace(f"    dct:conformsTo <{V4}> ;\n", "")


def drop_survey(text):
    return text.replace("a crys:Survey", "a crys:Run")


def drop_catalog(text):
    return text.replace("a crys:Catalog", "a crys:Collection")


def add_blank_nodes(text):
    return text + '\n[] rdfs:label "one" .\n[] rdfs:label "two" .\n'


def drop_end(text):
    return text.replace(END_LINE, "")


def double_end(text):
    return text.replace(END_LINE, END_LINE + END_LINE.replace("03:04:05", "03:04:06"))


def text_end(text):
    return text.replace('"2026-01-02T03:04:05+00:00"^^xsd:dateTime', "<http://x/when>")


def garble(text):
    return text + "\n this is not turtle\n"


CASES = [
    (lower_version, "reharvest"),
    (raise_version, "update"),
    (drop_conforms, "reharvest"),
    (drop_catalog, "reharvest"),
    (drop_survey, "Survey"),
    (add_blank_nodes, "2 blank nodes"),
    (drop_end, "prov:endedAtTime"),
    (double_end, "more than one"),
    (text_end, "literal"),
    (garble, "not valid"),
]
IDS = [
    "pre-v4",
    "newer",
    "no-conforms",
    "no-catalog",
    "no-survey",
    "blank-nodes",
    "no-end",
    "two-ends",
    "iri-end",
    "syntax",
]


@pytest.mark.parametrize(("edit", "fix"), CASES, ids=IDS)
def test_failed_check_is_refused_before_any_request(tmp_path, temp_dir, edit, fix):
    path = write_survey(tmp_path, edit=edit)
    fake = FakeStore()
    result = push(path, fake.client().profile, client=fake.client())
    assert isinstance(result, PushError)
    assert result.kind == "refused"
    assert fix in result.message
    assert str(path) in result.message
    assert result.path == str(path)
    assert fake.requests == []
    assert list(temp_dir.iterdir()) == []


def test_missing_file_is_refused(tmp_path):
    fake = FakeStore()
    result = push(tmp_path / "absent.ttl", fake.client().profile, client=fake.client())
    assert isinstance(result, PushError)
    assert result.kind == "refused"
    assert "absent.ttl" in result.message
    assert fake.requests == []


def test_checking_reports_progress_up_to_file_size(tmp_path):
    path = write_survey(tmp_path, edit=drop_end)
    seen = []
    fake = FakeStore()
    push(path, fake.client().profile, lambda *step: seen.append(step), client=fake.client())
    assert seen
    assert {phase for phase, _, _ in seen} == {"checking"}
    assert seen[-1][1] == seen[-1][2] == path.stat().st_size
