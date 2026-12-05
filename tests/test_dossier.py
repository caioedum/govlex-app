import io
import json
import unittest
from unittest.mock import Mock, patch

from pypdf import PdfReader

from backend.dossier import cnpj, dossier_context, dossier_facts, public_qsa, report_pdf
from backend.service import Memory, Service, safe_proposal

CNPJ = "33000167000101"


class DossierTest(unittest.TestCase):
    def test_full_page_text_remains_reviewable_after_model_cutoff(self):
        store = Memory()
        app = Service(store, model=Mock())
        pages = ["x" * 24_100, "O mandato foi expressamente revogado nesta cláusula."]
        row = dict(docId="test", name="mandato.pdf", dossierCompany=CNPJ, status="pending")
        store.put("sessão", "doc#test", row)
        with patch("backend.service.pages_of", return_value=pages), patch("backend.service.classify") as classify:
            processed = app.process("sessão", row, b"pdf")
        self.assertEqual(classify.call_args.args[1], ["x" * 24_000])
        self.assertEqual(store.load_pages("sessão", processed), pages)
        self.assertIn("todas as páginas", processed["warnings"][0])

    def test_duplicate_ingestion_cannot_replace_confirmed_review(self):
        store = Memory()
        app = Service(store)
        original = dict(docId="test", name="mandato.pdf", dossierCompany=CNPJ, status="pending")
        store.put("sessão", "doc#test", original)
        with patch("backend.service.pages_of", return_value=["texto inteiro"]):
            review = app.process("sessão", dict(original, versionId="s3-v1"), b"pdf", expected=original)
            confirmed = dict(review, status="ready", facts=[{"reviewed": True}])
            self.assertTrue(store.replace("sessão", "doc#test", review, confirmed))
            duplicate = app.process("sessão", dict(original, versionId="s3-v1"), b"pdf", expected=original)
        self.assertEqual(duplicate, confirmed)
        self.assertEqual(store.get("sessão", "doc#test"), confirmed)
        self.assertEqual(len(store.list("sessão", "audit#")), 1)

    def test_discard_removes_unconfirmed_document_from_workspace(self):
        store = Memory()
        app = Service(store)
        session, doc_id = "1" * 32, "2" * 32
        store.put(session, "session", {"company": CNPJ})
        store.put(session, "doc#" + doc_id, {
            "docId": doc_id, "name": "empresa-errada.pdf", "sha256": "a" * 64,
            "collectedAt": "2026-12-05", "status": "review", "facts": [],
        })
        path = f"/api/sessions/{session}/documents/{doc_id}/discard"
        self.assertEqual(app.dispatch("POST", path, {}, {"reviewer": "Laura", "reason": "Outra empresa"}),
                         (200, {"status": "discarded"}))
        audit = store.list(session, "audit#")[0]
        self.assertEqual((audit["action"], audit["reviewer"], audit["reason"]),
                         ("Documento descartado", "Laura", "Outra empresa"))
        self.assertEqual(app.dispatch("GET", f"/api/sessions/{session}/pdf/{doc_id}", {}, {})[0], 404)
        self.assertEqual(app.dispatch("POST", path, {}, {"reviewer": "Laura", "reason": "Outra empresa"})[0], 409)
        self.assertEqual(store.list(session, "audit#"), [audit])

    def test_discard_does_not_apply_when_audit_cannot_be_written(self):
        store = Memory()
        app = Service(store)
        session, doc_id = "1" * 32, "2" * 32
        key = "doc#" + doc_id
        row = dict(docId=doc_id, name="empresa-errada.pdf", sha256="a" * 64,
                   collectedAt="2026-12-05", status="review", facts=[])
        store.put(session, "session", {"company": CNPJ})
        store.put(session, key, row)
        path = f"/api/sessions/{session}/documents/{doc_id}/discard"
        body = {"reviewer": "Laura", "reason": "Outra empresa"}
        with patch.object(app, "audit_entry", side_effect=RuntimeError("Auditoria indisponível")):
            with self.assertRaisesRegex(RuntimeError, "Auditoria indisponível"):
                app.dispatch("POST", path, {}, body)
        self.assertEqual(store.get(session, key), row)
        self.assertEqual(store.list(session, "audit#"), [])
        self.assertEqual(app.dispatch("POST", path, {}, body), (200, {"status": "discarded"}))
        self.assertEqual(store.list(session, "audit#")[0]["reason"], body["reason"])

    def test_invalid_model_kinds_do_not_enter_review_form(self):
        facts = [{"kind": "constructor"}, {"kind": []}, {"kind": "draft", "signer": "Camila"}]
        proposal = safe_proposal({"documentType": "minuta", "company": CNPJ, "facts": facts})
        self.assertEqual(proposal["facts"], [facts[-1]])

    def test_review_binds_tenant_type_and_literal_text(self):
        excerpt = "Laura Alves assume a administração em 01/01/2026."
        item = dict(kind="appointment", company=CNPJ, page=1, excerpt=excerpt,
                    admins=["Laura Alves"], effectiveOn="2026-01-01")
        with self.assertRaisesRegex(ValueError, "não é o CNPJ"):
            dossier_facts([item], [excerpt], {}, "alteracao", "12345678000195")
        with self.assertRaisesRegex(ValueError, "não corresponde ao tipo"):
            dossier_facts([item], [excerpt], {}, "procuracao", CNPJ)
        with self.assertRaisesRegex(ValueError, "não corresponde à página"):
            dossier_facts([item], ["Outro texto"], {}, "contrato_social", CNPJ)
        self.assertEqual(dossier_facts([item], [excerpt], {}, "contrato_social", CNPJ)[0]["admins"],
                         ["Laura Alves"])

    def test_cnpj_qsa_caches_success_and_failure(self):
        self.assertEqual(cnpj("33.000.167/0001-01"), CNPJ)
        with self.assertRaises(ValueError):
            cnpj("33.000.167/0001-11")
        store = Memory()
        data = dict(cnpj=CNPJ, qsa=[dict(nome_socio="Laura Alves", qualificacao_socio="Sócio-Administrador")])
        fetch = Mock(side_effect=lambda *a, **k: io.BytesIO(json.dumps(data).encode()))
        self.assertEqual(public_qsa(store, CNPJ, fetch, lambda: 10)["admins"], ["Laura Alves"])
        self.assertEqual(public_qsa(store, CNPJ, fetch, lambda: 20)["status"], "available")
        fetch.assert_called_once()
        fetch.side_effect = OSError()
        self.assertEqual(public_qsa(store, CNPJ, fetch, lambda: 3611)["status"], "unavailable")
        self.assertEqual(public_qsa(store, CNPJ, fetch, lambda: 3612)["status"], "unavailable")
        self.assertEqual(fetch.call_count, 2)

    def test_review_normalizes_proxy_identity_on_confirmation(self):
        excerpt = "O instrumento P-17 foi revogado em 1 de dezembro."
        item = dict(kind="revocation", company=CNPJ, page=1, excerpt=excerpt,
                    proxyId="  P-17  ", effectiveOn="2026-12-01")
        self.assertEqual(dossier_facts([item], [excerpt], {}, "procuracao", CNPJ)[0]["proxyId"], "P-17")

    def test_qsa_conflict_timeline_and_report(self):
        src = dict(name="social.pdf", docId="1", page=2, sha256="f" * 64, collectedAt="2026-03-01",
                   reviewer="Ana Revisora", reviewedAt="2026-03-01", excerpt="Helena administra a sociedade.")
        state = dict(company=CNPJ, verdict="APTO", date="2026-03-02", draft=None,
                     caseId="c1", conflicts=[], gaps=[], evidence=[src])
        docs = [{"status": "ready", "facts": [dict(kind="appointment", company=CNPJ, effectiveOn="2020-01-01",
                                                admins=["Helena"], source=src)]}]
        public = dict(status="available", admins=["Laura"], url="https://brasilapi.com.br/", collectedAt="2026-03-01")
        result = dossier_context(state, docs, public)
        self.assertEqual(result["verdict"], "PEDIR REVISÃO")
        self.assertIn("QSA", result["conflicts"][0])
        self.assertEqual([e["type"] for e in result["timeline"]], ["administração", "ato"])
        pdf = PdfReader(io.BytesIO(report_pdf(result, "Revisor de emissão", "2026-03-02")))
        text = "".join(p.extract_text() for p in pdf.pages)
        for expected in ("PEDIR REVISÃO", "Revisor de emissão", "Ana Revisora", "f" * 64):
            self.assertIn(expected, text)
        self.assertIn("Laudo de verificação", text)

    def test_qsa_accent_difference_requires_identity_review(self):
        context = dict(company=CNPJ, verdict="APTO", date="2026-03-02", draft=None,
                       conflicts=[], evidence=[])
        docs = [{"status": "ready", "facts": [dict(kind="appointment", company=CNPJ, effectiveOn="2020-01-01",
                                                admins=["João Costa"], source={})]}]
        public = dict(status="available", admins=["JOAO  COSTA"])
        result = dossier_context(context, docs, public)
        self.assertEqual(result["verdict"], "PEDIR REVISÃO")
        self.assertIn("grafia divergente, confirmar identidade", result["conflicts"][0])

        blocked = dict(context, verdict="BLOQUEAR", conflicts=["Limite excedido"], evidence=[])
        result = dossier_context(blocked, docs, public)
        self.assertEqual(result["verdict"], "BLOQUEAR")
        self.assertEqual(result["conflicts"][0], "Limite excedido")
        self.assertIn("grafia divergente, confirmar identidade", result["conflicts"][1])
