import unittest

from backend.fixtures import COMPANY, DOCUMENTS, TODAY
from backend.rules import evaluate


def record(name):
    _, excerpt, fact = DOCUMENTS[name]
    return {"status": "ready", "facts": [
        dict(fact, company=COMPANY, source={"docId": name, "page": 2, "excerpt": excerpt})
    ]}


class RulesTest(unittest.TestCase):
    def setUp(self):
        self.admin = record("contrato-social.pdf")
        self.proxy = record("procuracao.pdf")
        self.draft = record("minuta-400.pdf")
        self.initial = [self.admin, self.proxy, self.draft]

    def evaluate(self, docs=None, case="CT-400", on=TODAY):
        return evaluate(self.initial if docs is None else docs, COMPANY, case, on)

    def test_t1_authorized_with_all_three_sources(self):
        result = self.evaluate()
        self.assertEqual(result["verdict"], "APTO")
        self.assertEqual({e["docId"] for e in result["evidence"]},
                         {"contrato-social.pdf", "procuracao.pdf", "minuta-400.pdf"})
        self.assertEqual(result["gaps"], [])

    def test_supply_act_accepts_explicit_equivalent_labels(self):
        self.proxy["facts"][0]["acts"] = ["assinar contratos de fornecimento"]
        self.assertEqual(self.evaluate()["verdict"], "APTO")
        other = record("procuracao.pdf")
        self.draft["facts"][0]["act"] = "contrato de fornecimento"
        self.assertEqual(self.evaluate([other, *self.initial])["verdict"], "APTO")
        self.draft["facts"][0]["amountCents"] = 50_000_001
        self.assertEqual(self.evaluate()["verdict"], "BLOQUEAR")

    def test_supply_act_does_not_match_restricted_or_other_powers(self):
        for act in ("não pode assinar contratos de fornecimento",
                    "assinar contratos de fornecimento de água", "prestação de serviços"):
            with self.subTest(act=act):
                self.proxy["facts"][0]["acts"] = [act]
                result = self.evaluate()
                self.assertEqual(result["verdict"], "BLOQUEAR")
                self.assertIn("poder específico", result["conflicts"][0])

    def test_t2a_current_appointment_beats_ingestion_order(self):
        docs = [record("alteracao.pdf"), *self.initial]
        result = self.evaluate(docs)
        self.assertEqual(result["verdict"], "PEDIR REVISÃO")
        self.assertIn("administração vigente", result["conflicts"][0])
        self.assertIn("alteracao.pdf", {e["docId"] for e in result["evidence"]})
        self.assertEqual(self.evaluate(docs, on="2026-12-03")["verdict"], "APTO")

    def test_t2b_limit_exceeded_and_inclusive_boundary(self):
        result = self.evaluate([self.admin, self.proxy, record("minuta-600.pdf")], "CT-600")
        self.assertEqual(result["verdict"], "BLOQUEAR")
        self.assertIn("500.000,00", result["conflicts"][0])
        self.draft["facts"][0]["amountCents"] = 50_000_000
        self.assertEqual(self.evaluate()["verdict"], "APTO")

    def test_t2c_missing_proxy_is_gap(self):
        result = self.evaluate([*self.initial, record("minuta-sem.pdf")], "CT-SEM")
        self.assertEqual(result["verdict"], "PEDIR REVISÃO")
        self.assertEqual(result["conflicts"], [])
        self.assertIn("Nenhuma procuração", result["gaps"][0])

    def test_revoked_and_expired(self):
        revocation = dict(self.proxy["facts"][0], kind="revocation", effectiveOn="2026-12-01")
        result = self.evaluate([*self.initial, {"status": "ready", "facts": [revocation]}])
        self.assertEqual(result["verdict"], "PEDIR REVISÃO")
        self.assertIn("revogação", result["conflicts"][0])
        self.assertIn("fora da vigência", self.evaluate(on="2027-01-01")["conflicts"][0])

    def test_pending_document_never_approves(self):
        self.assertEqual(self.evaluate([*self.initial, {"status": "pending"}])["verdict"], "PEDIR REVISÃO")

    def test_review_gap_names_documents_awaiting_human_confirmation(self):
        waiting = {"status": "review", "name": "alteracao.pdf"}
        result = self.evaluate([*self.initial, waiting])
        self.assertEqual(result["verdict"], "PEDIR REVISÃO")
        self.assertEqual(result["gaps"], ["Falta confirmação humana dos fatos de alteracao.pdf."])

    def test_discarded_document_does_not_block_valid_evidence(self):
        result = self.evaluate([*self.initial, {"status": "discarded", "facts": []}])
        self.assertEqual(result["verdict"], "APTO")
        self.assertEqual(result["gaps"], [])

    def test_revocation_matches_whitespace_in_historical_proxy_ids(self):
        self.proxy["facts"][0]["proxyId"] = "P-   017 "
        revocation = dict(self.proxy["facts"][0], kind="revocation", proxyId=" P- 017", effectiveOn="2026-12-01")
        result = self.evaluate([*self.initial, {"status": "ready", "facts": [revocation]}])
        self.assertIn("revogação", result["conflicts"][0])

    def test_conflicting_proxy_is_not_approved(self):
        other = record("procuracao.pdf")
        other["facts"][0]["limitCents"] = 12
        self.assertIn("divergem", self.evaluate([other, *self.initial])["conflicts"][0])

    def test_gap_in_one_proxy_never_overrides_separate_valid_proxy(self):
        incomplete = record("procuracao.pdf")
        incomplete["facts"][0].update(proxyId="INCOMPLETA", effectiveOn="2025-12-01")
        incomplete["facts"][0]["source"]["docId"] = "a-incompleta.pdf"
        forward = self.evaluate([incomplete, *self.initial])
        backward = self.evaluate([*reversed(self.initial), incomplete])
        self.assertEqual(forward, backward)
        self.assertEqual(forward["verdict"], "APTO")
        self.assertEqual(forward["gaps"], [])
        self.assertNotIn("a-incompleta.pdf", {e["docId"] for e in forward["evidence"]})
        no_valid = self.evaluate([self.admin, self.draft, incomplete])
        self.assertIn("falta registro", no_valid["gaps"][0])

    def test_other_company_proxy_does_not_apply(self):
        self.proxy["facts"][0]["company"] = "OUTRA"
        self.assertIn("Nenhuma procuração", self.evaluate()["gaps"][0])

    def test_person_name_comparison_preserves_display_and_ignores_formatting(self):
        self.admin["facts"][0]["admins"] = [" RAUL   MENEZES "]
        self.proxy["facts"][0].update(grantor="Raul Menezes", delegate="  HELENA COSTA")
        duplicate = record("contrato-social.pdf")
        result = self.evaluate([duplicate, *self.initial])
        self.assertEqual(result["verdict"], "APTO")
        self.assertEqual(result["draft"]["signer"], "Helena Costa")

    def test_signer_accent_difference_is_a_conflict_with_evidence(self):
        self.draft["facts"][0]["signer"] = "João Costa"
        self.proxy["facts"][0]["delegate"] = " JOAO  COSTA "
        result = self.evaluate()
        self.assertEqual(result["verdict"], "PEDIR REVISÃO")
        self.assertIn("grafia divergente, confirmar identidade", result["conflicts"][0])
        self.assertIn("procuracao.pdf", {e["docId"] for e in result["evidence"]})
        self.proxy["facts"][0]["delegate"] = " JOA\u0303O  COSTA "
        self.assertEqual(self.evaluate()["verdict"], "APTO")

    def test_grantor_accent_difference_is_a_conflict(self):
        variant = record("procuracao.pdf")
        variant["facts"][0].update(grantor="Raúl Menezes", proxyId="P-018")
        variant["facts"][0]["source"]["docId"] = "variant.pdf"
        result = self.evaluate([*self.initial, variant])
        self.assertEqual(result["verdict"], "PEDIR REVISÃO")
        self.assertIn("grafia divergente, confirmar identidade", result["conflicts"][0])
        self.assertIn("variant.pdf", {e["docId"] for e in result["evidence"]})

    def test_signer_spelling_variant_does_not_override_exact_verdict(self):
        variant = record("procuracao.pdf")
        variant["facts"][0].update(delegate="Heléna Costa", proxyId="P-018", expiresOn="2026-11-01")
        variant["facts"][0]["source"]["docId"] = "a-variant.pdf"
        for amount, expected in ((40_000_000, "APTO"), (60_000_000, "BLOQUEAR")):
            with self.subTest(expected=expected):
                self.draft["facts"][0]["amountCents"] = amount
                result = self.evaluate([variant, *self.initial])
                self.assertEqual(result["verdict"], expected)
                self.assertNotIn("a-variant.pdf", {e["docId"] for e in result["evidence"]})
