import base64
import binascii
import hashlib
import hmac
import io
import json
import logging
import os
import re
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

from pypdf import PdfReader

from .fixtures import BASELINE, CASES, COMPANY, DOCUMENTS, TODAY
from .intelligence import explain, extract, verified_facts
from .rules import evaluate

LOG = logging.getLogger(__name__)
PDFS = Path(os.environ.get("DEMO_DOCS", Path(__file__).parents[1] / "demo-docs"))
MAX_PDF = 2 * 1024 * 1024
ID = re.compile(r"^[a-f0-9]{32}$")


def now():
    return datetime.now(timezone.utc).isoformat()


def pages_of(pdf):
    reader = PdfReader(io.BytesIO(pdf))
    if not 1 <= len(reader.pages) <= 12:
        raise ValueError("Envie um PDF com até 12 páginas.")
    return [p.extract_text() for p in reader.pages]


def source_of(doc):
    return {k: doc[k] for k in ("docId", "name", "sha256", "collectedAt")}


def fixture_facts(name, pdf, doc):
    if name not in DOCUMENTS or pdf != (PDFS / name).read_bytes():
        raise ValueError("O modo offline só extrai PDFs sintéticos idênticos ao corpus.")
    _, excerpt, fact = DOCUMENTS[name]
    return verified_facts([dict(fact, company=COMPANY, page=2, excerpt=excerpt)],
                          pages_of(pdf), source_of(doc))


class Memory:
    def __init__(self):
        self.rows = {}
        self.files = {}

    def put(self, session, key, row):
        self.rows[(session, key)] = row

    def get(self, session, key):
        return self.rows.get((session, key))

    def list(self, session, prefix):
        return [v for (s, k), v in list(self.rows.items()) if s == session and k.startswith(prefix)]

    def save(self, session, doc, data, queued=False):
        self.files[session, doc["docId"]] = data

    def link(self, session, doc):
        return f'/api/sessions/{session}/pdf/{doc["docId"]}'

    def pdf(self, session, doc):
        return self.files[session, doc["docId"]]


class Service:
    def __init__(self, store, model=None, access_key="", async_ingest=False):
        self.store, self.model, self.access_key = store, model, access_key
        self.async_ingest = async_ingest

    def document(self, session, name, pdf, baseline=False):
        row = dict(docId=uuid4().hex, name=name, sha256=hashlib.sha256(pdf).hexdigest(),
                   collectedAt=now(), status="pending", facts=[])
        if baseline:
            row.update(status="ready", facts=fixture_facts(name, pdf, row))
        self.store.put(session, "doc#" + row["docId"], row)
        try:
            self.store.save(session, row, pdf, queued=not baseline and self.async_ingest)
            if not baseline and not self.async_ingest:
                self.process(session, row, pdf)
        except Exception:
            self.store.put(session, "doc#" + row["docId"], dict(row, status="failed", facts=[]))
            raise
        return self.store.get(session, "doc#" + row["docId"])

    def process(self, session, row, pdf, ocr=None):
        try:
            method = "corpus sintético"
            if self.model:
                pages = pages_of(pdf)
                if ocr and any(len(p.strip()) < 20 for p in pages):
                    pages = ocr(len(pages))
                try:
                    facts = extract(self.model, pages, source_of(row))
                    method = "Bedrock"
                except (ValueError, KeyError, TypeError, IndexError):
                    facts = fixture_facts(row["name"], pdf, row)
            else:
                facts = fixture_facts(row["name"], pdf, row)
            row = dict(row, status="ready", facts=facts)
            self.audit(session, "Extração concluída", name=row["name"], docId=row["docId"], method=method)
        except Exception as error:
            LOG.warning("Extração inconclusiva doc=%s tipo=%s", row["docId"], type(error).__name__)
            row = dict(row, status="failed", facts=[])
        self.store.put(session, "doc#" + row["docId"], row)
        return row

    def audit(self, session, action, **data):
        stamp = now()
        self.store.put(session, "audit#" + stamp + "#" + uuid4().hex,
                       dict(action=action, at=stamp, **data))

    def context(self, session, case, on):
        result = evaluate(self.store.list(session, "doc#"), COMPANY, case, on)
        for ev in result["evidence"]:
            doc = self.store.get(session, "doc#" + ev["docId"])
            ev["url"] = self.store.link(session, doc) + f'#page={ev["page"]}'
        return result

    def dispatch(self, method, path, headers, body):
        headers = {k.lower(): v for k, v in headers.items()}
        if self.access_key and not hmac.compare_digest(
                headers.get("x-demo-key", "").encode(), self.access_key.encode()):
            return 401, {"error": "Informe a chave de acesso à demo."}
        parts = path.strip("/").split("/")
        if parts[:1] != ["api"]:
            return 404, {"error": "Rota inexistente."}
        if parts == ["api", "sessions"] and method == "POST":
            sid = uuid4().hex
            for name in BASELINE:
                self.document(sid, name, (PDFS / name).read_bytes(), baseline=True)
            self.audit(sid, "Caso de demonstração iniciado")
            self.store.put(sid, "session", {"id": sid})
            return 201, {"id": sid, "cases": CASES, "date": TODAY}
        if len(parts) < 3 or parts[1] != "sessions" or not ID.fullmatch(parts[2]):
            return 404, {"error": "Rota inexistente."}
        sid = parts[2]
        if not self.store.get(sid, "session"):
            return 404, {"error": "Sessão não encontrada."}
        target = parts[3:]
        if target == ["documents"] and method == "GET":
            return 200, [dict(source_of(d), status=d["status"])
                         for d in self.store.list(sid, "doc#")]
        if target == ["audit"] and method == "GET":
            return 200, sorted(self.store.list(sid, "audit#"), key=lambda x: x["at"], reverse=True)[:25]
        if target == ["documents"] and method == "POST":
            if headers.get("x-demo-role") != "gestor":
                return 403, {"error": "A inclusão de documentos é reservada ao perfil Gestor da demo."}
            if len(self.store.list(sid, "doc#")) >= 12:
                return 409, {"error": "Limite de 12 documentos por sessão sintética."}
            name = body.get("name")
            payload = body.get("pdf")
            if not isinstance(name, str) or not re.fullmatch(r"[\w .()-]{1,96}\.pdf", name, re.I):
                return 400, {"error": "Nome de PDF inválido."}
            if not isinstance(payload, str) or len(payload) > 4 * ((MAX_PDF + 2) // 3):
                return 400, {"error": "Envie um PDF com até 2 MB."}
            try:
                raw = base64.b64decode(payload, validate=True)
            except (ValueError, binascii.Error):
                return 400, {"error": "PDF inválido."}
            if len(raw) > MAX_PDF or not raw.startswith(b"%PDF-"):
                return 400, {"error": "Envie um PDF válido com até 2 MB."}
            doc = self.document(sid, name, raw)
            self.audit(sid, "PDF recebido", name=name, docId=doc["docId"])
            return 202, dict(source_of(doc), status=doc["status"])
        if target in (["check"], ["agent"]) and method == "POST":
            case, on = body.get("caseId"), body.get("date", TODAY)
            if not isinstance(case, str) or case not in CASES or not isinstance(on, str):
                return 400, {"error": "Caso ou data inválidos."}
            try:
                if date.fromisoformat(on).isoformat() != on:
                    raise ValueError()
            except ValueError:
                return 400, {"error": "Use uma data ISO (AAAA-MM-DD)."}
            if target == ["check"]:
                result = self.context(sid, case, on)
                self.audit(sid, "Verificação determinística", caseId=case, verdict=result["verdict"],
                           documents=sorted({e["docId"] for e in result["evidence"]}))
                return 200, result
            if not self.model:
                return 503, {"error": "IA indisponível no modo offline; o motor de regras permanece ativo."}
            context = {}

            def retrieve():
                context.update(self.context(sid, case, on))
                return dict(context, evidence=[
                    {k: v for k, v in e.items() if k != "url"} for e in context["evidence"]
                ])

            try:
                agent = explain(self.model, retrieve)
            except Exception as error:
                LOG.warning("Explicação indisponível tipo=%s", type(error).__name__)
                return 503, {"error": "IA indisponível; use o resultado rastreável do motor de regras."}
            self.audit(sid, "IA consultou a camada", caseId=case, tool=agent["tool"], model=agent["model"])
            return 200, dict(agent, context=context)
        if len(target) == 2 and target[0] == "pdf" and method == "GET":
            doc = self.store.get(sid, "doc#" + target[1])
            if doc:
                return 200, self.store.pdf(sid, doc)
        return 404, {"error": "Rota inexistente."}


def response(service, method, path, headers, raw):
    try:
        body = json.loads(raw) if raw else {}
        if not isinstance(body, dict):
            raise ValueError()
    except (ValueError, UnicodeDecodeError):
        return 400, {"error": "Corpo JSON inválido."}
    return service.dispatch(method, path, headers, body)
