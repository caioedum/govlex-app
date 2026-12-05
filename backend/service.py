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
from threading import Lock
from uuid import uuid4

from pypdf import PdfReader

from .dossier import DOCUMENT_KINDS, cases_for, cnpj, dossier_context, dossier_facts, public_qsa, report_pdf
from .fixtures import BASELINE, CASES, COMPANY, DOCUMENTS, TODAY
from .intelligence import EXTRACTION_LIMIT, SCHEMAS, ExcerptPageMismatch, classify, explain, extract, verified_facts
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
        self.text = {}
        self.lock = Lock()

    def put(self, session, key, row):
        with self.lock:
            self.rows[(session, key)] = row

    def replace(self, session, key, expected, row, audit=None):
        with self.lock:
            if self.rows.get((session, key)) != expected:
                return False
            updates = {(session, key): row}
            if audit is not None:
                audit_key, entry = audit
                updates[session, audit_key] = entry
            self.rows.update(updates)
            return True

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

    def save_pages(self, session, doc, pages):
        key = uuid4().hex
        self.text[session, key] = pages
        return key

    def load_pages(self, session, doc):
        if "textKey" not in doc:
            return doc.get("pages", [])
        return self.text[session, doc["textKey"]]


class Service:
    def __init__(self, store, model=None, access_key="", async_ingest=False):
        self.store, self.model, self.access_key = store, model, access_key
        self.async_ingest = async_ingest

    def document(self, session, name, pdf, baseline=False, company=None):
        row = dict(docId=uuid4().hex, name=name, sha256=hashlib.sha256(pdf).hexdigest(),
                   collectedAt=now(), status="pending", facts=[])
        if company:
            row["dossierCompany"] = company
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

    def process(self, session, row, pdf, ocr=None, expected=None):
        if row.get("dossierCompany"):
            return self.process_dossier(session, row, pdf, ocr, row if expected is None else expected)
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

    def process_dossier(self, session, row, pdf, ocr, expected):
        pages, proposal = [], {}
        warnings = []
        try:
            pages = pages_of(pdf)
            if ocr and any(len(p.strip()) < 20 for p in pages):
                pages = ocr(len(pages))
        except Exception as error:
            LOG.warning("Leitura inconclusiva doc=%s tipo=%s", row["docId"], type(error).__name__)
            warnings.append("O texto do PDF não pôde ser recuperado com segurança.")
        if pages and self.model:
            try:
                model_pages = []
                remaining = EXTRACTION_LIMIT
                for page in pages:
                    if not remaining:
                        break
                    model_pages.append(page[:remaining])
                    remaining -= len(model_pages[-1])
                if len(model_pages) < len(pages) or remaining == 0 and sum(map(len, pages)) > EXTRACTION_LIMIT:
                    warnings.append("A sugestão da IA cobre apenas o início; todas as páginas estão disponíveis para revisão.")
                parsed = classify(self.model, model_pages)
                if isinstance(parsed, dict):
                    proposal = safe_proposal(parsed)
            except Exception as error:
                LOG.warning("Sugestão inconclusiva doc=%s tipo=%s", row["docId"], type(error).__name__)
        if not proposal.get("facts"):
            warnings.append("A extração não retornou fatos completos. Preencha os campos a partir do PDF.")
        if proposal.get("company") and proposal["company"] != row["dossierCompany"]:
            warnings.append("O CNPJ sugerido não coincide com o CNPJ do dossiê. Confirme a empresa representada.")
        text_key = self.store.save_pages(session, row, pages)
        row = dict(row, status="review", textKey=text_key, proposal=proposal, warnings=warnings)
        key = "doc#" + row["docId"]
        if not self.store.replace(session, key, expected, row):
            return self.store.get(session, key)
        self.audit(session, "Documento aguardando revisão", docId=row["docId"], name=row["name"])
        return row

    @staticmethod
    def audit_entry(action, **data):
        stamp = now()
        return "audit#" + stamp + "#" + uuid4().hex, dict(action=action, at=stamp, **data)

    def audit(self, session, action, **data):
        self.store.put(session, *self.audit_entry(action, **data))

    def context(self, session, case, on, company=None):
        documents = self.store.list(session, "doc#")
        result = evaluate(documents, company or COMPANY, case, on)
        if company:
            dossier_context(result, documents, public_qsa(self.store, company))
        for event in result.get("timeline", []):
            if event.get("source"):
                event["source"] = dict(event["source"])
        for ev in result["evidence"] + [e["source"] for e in result.get("timeline", []) if e.get("source")]:
            doc = self.store.get(session, "doc#" + ev["docId"])
            ev["url"] = self.store.link(session, doc) + f'#page={ev["page"]}'
        return result

    def dispatch(self, method, path, headers, body):
        headers = {k.lower(): v for k, v in headers.items()}
        if self.access_key and not hmac.compare_digest(
                headers.get("x-demo-key", "").encode(), self.access_key.encode()):
            return 401, {"error": "Informe a chave de acesso ao workspace."}
        parts = path.strip("/").split("/")
        if parts[:1] != ["api"]:
            return 404, {"error": "Rota inexistente."}
        if parts == ["api", "sessions"] and method == "POST":
            sid = uuid4().hex
            if body.get("mode") == "dossier":
                try:
                    company = cnpj(body.get("company"))
                    label = reviewer_name(body.get("label"))
                except ValueError as e:
                    return 400, {"error": str(e)}
                session = {"id": sid, "mode": "dossier", "company": company, "label": label}
                self.store.put(sid, "session", session)
                self.audit(sid, "Dossiê criado")
                return 201, dict(session, cases={}, date=date.today().isoformat())
            for name in BASELINE:
                self.document(sid, name, (PDFS / name).read_bytes(), baseline=True)
            self.audit(sid, "Caso de demonstração iniciado")
            self.store.put(sid, "session", {"id": sid})
            return 201, {"id": sid, "cases": CASES, "date": TODAY}
        if len(parts) < 3 or parts[1] != "sessions" or not ID.fullmatch(parts[2]):
            return 404, {"error": "Rota inexistente."}
        sid = parts[2]
        session = self.store.get(sid, "session")
        if not session:
            return 404, {"error": "Sessão não encontrada."}
        company = session.get("company")
        target = parts[3:]
        if company and not target and method == "GET":
            return 200, dict(session, cases=cases_for(self.store.list(sid, "doc#")), date=date.today().isoformat())
        if company and target == ["registry"] and method == "GET":
            return 200, public_qsa(self.store, company)
        if target == ["documents"] and method == "GET":
            return 200, [dict(source_of(d), status=d["status"],
                              documentType=d.get("documentType") or d.get("proposal", {}).get("documentType"),
                              reviewer=d.get("reviewer"))
                         for d in self.store.list(sid, "doc#")]
        if target == ["audit"] and method == "GET":
            return 200, sorted(self.store.list(sid, "audit#"), key=lambda x: x["at"], reverse=True)[:25]
        if target == ["documents"] and method == "POST":
            if not company and headers.get("x-demo-role") != "gestor":
                return 403, {"error": "A inclusão de documentos é reservada ao perfil Gestor da demo."}
            if sum(d["status"] != "discarded" for d in self.store.list(sid, "doc#")) >= 12:
                return 409, {"error": "Limite de 12 documentos por dossiê."}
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
            doc = self.document(sid, name, raw, company=company)
            self.audit(sid, "PDF recebido", name=name, docId=doc["docId"])
            return 202, dict(source_of(doc), status=doc["status"])
        if (company and len(target) == 3 and target[0] == "documents" and ID.fullmatch(target[1])
                and target[2] == "discard" and method == "POST"):
            key = "doc#" + target[1]
            doc = self.store.get(sid, key)
            if not doc:
                return 404, {"error": "Documento não localizado."}
            if doc["status"] not in ("pending", "review", "failed"):
                return 409, {"error": "Apenas documentos não confirmados podem ser descartados."}
            reason = body.get("reason")
            if not isinstance(reason, str) or not 3 <= len(reason.strip()) <= 200 or not reason.strip().isprintable():
                return 422, {"error": "Informe um motivo de 3 a 200 caracteres."}
            try:
                reviewer = reviewer_name(body.get("reviewer"))
            except ValueError as e:
                return 422, {"error": str(e)}
            discarded = dict(source_of(doc), status="discarded", facts=[], reviewer=reviewer)
            audit = self.audit_entry("Documento descartado", name=doc["name"], docId=doc["docId"],
                                     reviewer=reviewer, reason=reason.strip())
            if not self.store.replace(sid, key, doc, discarded, audit=audit):
                return 409, {"error": "O documento mudou. Atualize antes de descartar."}
            return 200, {"status": "discarded"}
        if company and len(target) == 2 and target[0] == "documents" and ID.fullmatch(target[1]):
            key = "doc#" + target[1]
            doc = self.store.get(sid, key)
            if not doc:
                return 404, {"error": "Documento não localizado."}
            if method == "GET" and doc["status"] in ("review", "ready"):
                return 200, dict(source_of(doc), status=doc["status"], pages=self.store.load_pages(sid, doc),
                                 proposal=doc.get("proposal", {}), warnings=doc.get("warnings", []),
                                 facts=doc["facts"], reviewer=doc.get("reviewer"),
                                 documentType=doc.get("documentType"), url=self.store.link(sid, doc))
            if method == "POST" and doc["status"] == "review":
                try:
                    reviewer = reviewer_name(body.get("reviewer"))
                    reviewed = now()
                    document_type = body.get("documentType")
                    facts = dossier_facts(body.get("facts"), self.store.load_pages(sid, doc),
                                          dict(source_of(doc), reviewer=reviewer, reviewedAt=reviewed),
                                          document_type, company)
                except ExcerptPageMismatch as e:
                    return 422, {"error": str(e), "factIndex": e.fact_index}
                except (ValueError, KeyError, TypeError, AttributeError) as e:
                    return 422, {"error": str(e) if isinstance(e, ValueError) else "Preencha os campos obrigatórios."}
                if not self.store.replace(sid, key, doc, dict(doc, status="ready", facts=facts,
                                                            documentType=document_type, reviewer=reviewer,
                                                            reviewedAt=reviewed)):
                    return 409, {"error": "O documento mudou. Atualize antes de confirmar."}
                self.audit(sid, "Fatos confirmados por revisão humana", docId=doc["docId"],
                           name=doc["name"], reviewer=reviewer)
                return 200, {"status": "ready"}
            return 409, {"error": "O documento não está disponível para edição."}
        if target in (["check"], ["agent"], ["report"]) and method == "POST":
            case, on = body.get("caseId"), body.get("date", date.today().isoformat() if company else TODAY)
            available = cases_for(self.store.list(sid, "doc#")) if company else CASES
            if not isinstance(case, str) or case not in available or not isinstance(on, str):
                return 400, {"error": "Caso ou data inválidos."}
            try:
                if date.fromisoformat(on).isoformat() != on:
                    raise ValueError()
            except ValueError:
                return 400, {"error": "Use uma data ISO (AAAA-MM-DD)."}
            if target == ["report"]:
                try:
                    reviewer = reviewer_name(body.get("reviewer"))
                except ValueError as e:
                    return 400, {"error": str(e)}
                result = self.context(sid, case, on, company)
                issued = now()
                self.audit(sid, "Laudo emitido", caseId=case, verdict=result["verdict"], reviewer=reviewer)
                return 200, report_pdf(result, reviewer, issued)
            if target == ["check"]:
                result = self.context(sid, case, on, company)
                self.audit(sid, "Verificação determinística", caseId=case, verdict=result["verdict"],
                           documents=sorted({e["docId"] for e in result["evidence"]}))
                return 200, result
            if not self.model:
                return 503, {"error": "IA indisponível no modo offline; o motor de regras permanece ativo."}
            context = {}

            def retrieve():
                context.update(self.context(sid, case, on, company))
                return dict(context, evidence=[
                    {k: v for k, v in e.items() if k != "url"} for e in context["evidence"]
                ], timeline=[{k: v for k, v in event.items() if k != "source"}
                             for event in context.get("timeline", [])])

            try:
                agent = explain(self.model, retrieve)
            except Exception as error:
                LOG.warning("Explicação indisponível tipo=%s", type(error).__name__)
                return 503, {"error": "IA indisponível; use o resultado rastreável do motor de regras."}
            self.audit(sid, "IA consultou a camada", caseId=case, tool=agent["tool"], model=agent["model"])
            return 200, dict(agent, context=context)
        if len(target) == 2 and target[0] == "pdf" and method == "GET":
            doc = self.store.get(sid, "doc#" + target[1])
            if doc and doc["status"] != "discarded":
                return 200, self.store.pdf(sid, doc)
        return 404, {"error": "Rota inexistente."}


def reviewer_name(value):
    if not isinstance(value, str) or not 2 <= len(value.strip()) <= 100 or not value.strip().isprintable():
        raise ValueError("Informe um nome de 2 a 100 caracteres.")
    return value.strip()


def safe_proposal(parsed):
    value = parsed.get("documentType")
    company = parsed.get("company")
    try:
        company = cnpj(company)
    except ValueError:
        company = ""
    facts = parsed.get("facts")
    if not isinstance(facts, list) or len(facts) > 12 or len(json.dumps(facts)) > 32_000:
        facts = []
    facts = [f for f in facts if isinstance(f, dict) and isinstance(f.get("kind"), str) and f["kind"] in SCHEMAS]
    return {"documentType": value if isinstance(value, str) and value in DOCUMENT_KINDS else "",
            "company": company, "facts": facts}


def response(service, method, path, headers, raw):
    try:
        body = json.loads(raw) if raw else {}
        if not isinstance(body, dict):
            raise ValueError()
    except (ValueError, UnicodeDecodeError):
        return 400, {"error": "Corpo JSON inválido."}
    return service.dispatch(method, path, headers, body)
