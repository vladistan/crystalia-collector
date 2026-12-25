import hashlib
import json
import math
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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
        self.fail_post_at = 0
        self.on_post = lambda request: None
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
        if self.post_status >= 300 or len(self.bodies("post")) == self.fail_post_at:
            return httpx.Response(self.post_status if self.post_status >= 300 else 500, text="no")
        self.store.load(request.content, format=pyoxigraph.RdfFormat.N_TRIPLES)
        return httpx.Response(self.post_status)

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


PREFIXES = (
    "@prefix crys: <https://w3id.org/crystalia/> .\n"
    "@prefix dct: <http://purl.org/dc/terms/> .\n"
    "@prefix prov: <http://www.w3.org/ns/prov#> .\n"
    "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
    "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
)


def header(tag="1"):
    """Survey and catalog heads whose IRIs end in `tag`."""
    return (
        PREFIXES
        + f"<https://w3id.org/crystalia/data/c{tag}> a crys:Catalog ;\n"
        + "  dct:conformsTo <https://w3id.org/crystalia/schema/4.0.0> ;\n"
        + f"  prov:wasGeneratedBy <https://w3id.org/crystalia/data/s{tag}> .\n"
        + f"<https://w3id.org/crystalia/data/s{tag}> a crys:Survey ;\n"
        + '  prov:endedAtTime "2026-01-01T00:00:00+00:00"^^xsd:dateTime .\n'
    )


HEADER = header()


def write_big_survey(folder, megabytes=None, size=None, name="big.ttl"):
    """Write a valid survey followed by Item lines until the file reaches the size."""
    limit = size if size is not None else int(megabytes * 1024 * 1024)
    path = folder / name
    with path.open("w", encoding="utf-8") as out:
        out.write(HEADER)
        number = 0
        while out.tell() < limit:
            out.write(f'<https://w3id.org/crystalia/data/i/{number:09d}> a crys:Item ; rdfs:label "item {number}" .\n')
            number += 1
    return path


def expected_body(path):
    """The N-Triples a push must send: every triple but the end time."""
    quads = pyoxigraph.parse(path=str(path), format=pyoxigraph.RdfFormat.TURTLE)
    kept = [f"{q.subject} {q.predicate} {q.object} .\n" for q in quads if not q.predicate.value.endswith("endedAtTime")]
    return "".join(kept).encode()


class Attempt:
    """One body upload seen by DigestServer."""

    def __init__(self):
        self.chunks = []
        self.size = 0
        self.kept = b""
        self.digest = hashlib.md5(usedforsecurity=False)

    def add(self, data, keep):
        self.chunks.append(len(data))
        self.size += len(data)
        self.digest.update(data)
        if keep:
            self.kept += data


class DigestServer:
    """A loopback store that demands HTTP digest auth and records each body upload."""

    def __init__(self, stale_first_post=False, keep_body=False):
        self.attempts = []
        self.stale_pending = stale_first_post
        self.keep_body = keep_body
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                return None

            def do_POST(self):
                outer.serve(self)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()

    def profile(self, **over):
        base = f"http://127.0.0.1:{self.port}"
        values = {
            "url": f"{base}/query",
            "update_url": f"{base}/update",
            "gsp_url": f"{base}/store",
            "auth_type": "digest",
            "username": "u",
            "password": "pw",
            "upload_timeout": 60.0,
        }
        values.update(over)
        return make_profile(**values)

    def serve(self, handler):
        attempt = Attempt()
        self.drain(handler, attempt)
        authorised = handler.headers.get("Authorization") is not None
        is_upload = handler.path.startswith("/store")
        if not authorised:
            self.challenge(handler, "n1", "")
        elif is_upload and self.stale_pending:
            self.stale_pending = False
            self.attempts.append(attempt)
            self.challenge(handler, "n2", ", stale=true")
        elif is_upload:
            self.attempts.append(attempt)
            self.reply(handler, 204, b"", "text/plain")
        elif attempt.size and b"COUNT" in attempt.kept:
            self.reply(handler, 200, COUNT_REPLY, "application/sparql-results+json")
        elif attempt.size and b"ASK" in attempt.kept:
            self.reply(handler, 200, b'{"head":{},"boolean":true}', "application/sparql-results+json")
        else:
            self.reply(handler, 204, b"", "text/plain")

    def drain(self, handler, attempt):
        keep = self.keep_body or not handler.path.startswith("/store")
        if handler.headers.get("Transfer-Encoding") == "chunked":
            while size := int(handler.rfile.readline().strip() or b"0", 16):
                attempt.add(handler.rfile.read(size), keep)
                handler.rfile.readline()
            handler.rfile.readline()
            return
        left = int(handler.headers.get("Content-Length", "0"))
        while left:
            data = handler.rfile.read(min(65536, left))
            attempt.add(data, keep)
            left -= len(data)

    def challenge(self, handler, nonce, extra):
        handler.send_response(401)
        header = f'Digest realm="r", nonce="{nonce}", qop="auth", algorithm=MD5, opaque="o"{extra}'
        handler.send_header("WWW-Authenticate", header)
        handler.send_header("Content-Length", "0")
        handler.end_headers()

    def reply(self, handler, status, body, kind):
        handler.send_response(status)
        handler.send_header("Content-Type", kind)
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)


COUNT_REPLY = b'{"head":{"vars":["n"]},"results":{"bindings":[{"n":{"type":"literal","value":"0"}}]}}'


SHARED = "https://w3id.org/crystalia/data/d/shared"
SURVEY_IRI = "https://w3id.org/crystalia/data/s1"
CATALOG_IRI = "https://w3id.org/crystalia/data/c1"
ITEM_IRI = "https://w3id.org/crystalia/data/i/{:09d}"


def write_sized(folder, triples, name="sized.ttl", tag="1", notes=0):
    """Write a survey whose push body holds exactly `triples` triples, one shared descriptor first."""
    items, extra = divmod(triples - 7 - notes, 2)
    path = folder / name
    survey = f"https://w3id.org/crystalia/data/s{tag}"
    with path.open("w", encoding="utf-8") as out:
        out.write(header(tag))
        for number in range(notes):
            out.write(f'<{survey}> rdfs:comment "note {number}" .\n')
        if extra:
            out.write(f'<{survey}> rdfs:comment "extra" .\n')
        out.write(f'<{SHARED}> a crys:Descriptor ; rdfs:label "shared" .\n')
        for number in range(items):
            link = f" ; crys:hasDescriptor <{SHARED}>" if number == 0 else ""
            out.write(f'<{ITEM_IRI.format(number)}> a crys:Item ; rdfs:label "item {number}"{link} .\n')
    return path


def parse_nt(data):
    quads = pyoxigraph.parse(data, format=pyoxigraph.RdfFormat.N_TRIPLES)
    return {(str(q.subject), str(q.predicate), str(q.object)) for q in quads}


def preload_second_survey(fake):
    """Add a complete survey that uses the shared descriptor."""
    crys = "https://w3id.org/crystalia/"
    rdf_type = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
    label = "http://www.w3.org/2000/01/rdf-schema#label"
    survey = f"{crys}data/s2"
    rows = [
        f"<{survey}> <{rdf_type}> <{crys}Survey> .",
        f'<{survey}> <http://www.w3.org/ns/prov#endedAtTime> "2026-02-02T00:00:00Z" .',
        f"<{crys}data/i/other> <{crys}hasDescriptor> <{SHARED}> .",
        f'<{SHARED}> <{label}> "shared" .',
        f"<{SHARED}> <{rdf_type}> <{crys}Descriptor> .",
    ]
    fake.store.load("\n".join(rows).encode(), format=pyoxigraph.RdfFormat.N_TRIPLES)


def batch_count(triples, size=10_000):
    return math.ceil(triples / size)


class ToyStore:
    """A loopback store over an in-memory graph; `hold` keeps every batch open until `release`."""

    def __init__(self, hold=False):
        self.store = pyoxigraph.Store()
        self.release = threading.Event()
        if not hold:
            self.release.set()
        self.lock = threading.Lock()
        self.started = 0
        self.requests = 0
        self.updates = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                return None

            def do_POST(self):
                outer.serve(self)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.release.set()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()

    def config_text(self, name="lab"):
        base = f"http://127.0.0.1:{self.port}"
        return (
            f'default_endpoint = "{name}"\n[endpoints.{name}]\nurl = "{base}/query"\n'
            f'update_url = "{base}/update"\ngsp_url = "{base}/store"\nendpoint_type = "generic"\n'
        )

    def serve(self, handler):
        body = self.read(handler)
        with self.lock:
            self.requests += 1
        if handler.path.startswith("/store"):
            with self.lock:
                self.started += 1
            self.release.wait(timeout=60)
            self.store.load(body, format=pyoxigraph.RdfFormat.N_TRIPLES)
            self.reply(handler, 204, b"")
        elif handler.path == "/update":
            with self.lock:
                self.updates.append(body.decode())
            self.store.update(body.decode())
            self.reply(handler, 204, b"")
        elif body.startswith(b"ASK"):
            self.reply(handler, 200, b'{"head":{},"boolean":true}')
        else:
            self.reply(handler, 200, self.store.query(body.decode()).serialize(format=JSON))

    def read(self, handler):
        data = b""
        if handler.headers.get("Transfer-Encoding") == "chunked":
            while size := int(handler.rfile.readline().strip() or b"0", 16):
                data += handler.rfile.read(size)
                handler.rfile.readline()
            handler.rfile.readline()
            return data
        return handler.rfile.read(int(handler.headers.get("Content-Length", "0")))

    def reply(self, handler, status, body):
        handler.send_response(status)
        handler.send_header("Content-Type", "application/sparql-results+json")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)


def jsonl(text):
    return [json.loads(line) for line in text.splitlines()]
