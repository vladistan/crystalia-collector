from pathlib import Path

import httpx
import pyoxigraph

from crystalia_collector.store.http import StoreClient
from tests.store.test_http import make_profile

SURVEY_FILE = Path(__file__).parent / "data" / "survey_v4.ttl"
DIGEST = 'Digest realm="r", nonce="n1", qop="auth", algorithm=MD5'
JSON = pyoxigraph.QueryResultsFormat.JSON


class FakeStore:
    """An in-process store behind an httpx.MockTransport; records each request."""

    def __init__(self, preload=0):
        self.store = pyoxigraph.Store()
        for n in range(preload):
            self.store.add(
                pyoxigraph.Quad(
                    pyoxigraph.NamedNode(f"http://seed/{n}"),
                    pyoxigraph.NamedNode("http://seed/p"),
                    pyoxigraph.Literal("x"),
                )
            )
        self.requests = []
        self.post_status = 204
        self.update_status = 204
        self.count_status = 200
        self.challenge_post = False
        self.fail_count_number = 0
        self.ask_status = 200
        self.count_calls = 0
        self.count_body = None

    def kinds(self):
        return [kind for kind, _ in self.requests]

    def bodies(self, kind):
        return [body for k, body in self.requests if k == kind]

    def client(self, **over):
        return StoreClient(make_profile(**over), transport=httpx.MockTransport(self.handle))

    def handle(self, request):
        path = request.url.path
        if path == "/query":
            return self._query(request.content.decode())
        if path == "/update":
            self.requests.append(("update", request.content.decode()))
            if self.update_status >= 300:
                return httpx.Response(self.update_status, text="no")
            self.store.update(request.content.decode())
            return httpx.Response(204)
        self.requests.append(("post", request.content))
        self.on_post(request)
        if self.challenge_post and len(self.bodies("post")) == 1:
            return httpx.Response(401, headers={"www-authenticate": DIGEST})
        if self.post_status >= 300:
            return httpx.Response(self.post_status, text="no")
        self.store.load(request.content, format=pyoxigraph.RdfFormat.N_TRIPLES)
        return httpx.Response(self.post_status)

    def on_post(self, request):
        return None

    def _query(self, text):
        kind = "ask" if text.startswith("ASK") else "count"
        self.requests.append((kind, text))
        if kind == "ask" and self.ask_status >= 300:
            return httpx.Response(self.ask_status, text="no")
        if kind == "count":
            self.count_calls += 1
        if kind == "count" and (self.count_status >= 300 or self.count_calls == self.fail_count_number):
            return httpx.Response(self.count_status if self.count_status >= 300 else 500, text="no")
        if kind == "count" and self.count_body is not None:
            return httpx.Response(200, content=self.count_body)
        body = self.store.query(text).serialize(format=JSON)
        return httpx.Response(200, content=body, headers={"content-type": "application/sparql-results+json"})

    def triples(self):
        return {(str(q.subject), str(q.predicate), str(q.object)) for q in self.store}


def survey_text():
    return SURVEY_FILE.read_text(encoding="utf-8")


def write_survey(folder, name="survey.ttl", edit=None):
    text = survey_text()
    if edit is not None:
        text = edit(text)
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


def file_triples(path):
    quads = pyoxigraph.parse(path=str(path), format=pyoxigraph.RdfFormat.TURTLE)
    return {(str(q.subject), str(q.predicate), str(q.object)) for q in quads}


def write_ntriples(folder, name="survey.nt"):
    quads = pyoxigraph.parse(path=str(SURVEY_FILE), format=pyoxigraph.RdfFormat.TURTLE)
    path = folder / name
    path.write_text("".join(f"{q.subject} {q.predicate} {q.object} .\n" for q in quads), encoding="utf-8")
    return path
