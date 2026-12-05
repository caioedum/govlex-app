import unittest
from unittest.mock import Mock

from backend.intelligence import ExcerptPageMismatch, explain, verified_facts


class IntelligenceTest(unittest.TestCase):
    def test_ingest_rejects_hallucinated_evidence(self):
        item = {"kind": "appointment", "company": "AURORA-01", "page": 2,
                "excerpt": "Lia Duarte assume a administração.", "effectiveOn": "2026-12-04",
                "admins": ["Lia Duarte"]}
        with self.assertRaisesRegex(ValueError, "não corresponde"):
            verified_facts([item], ["Capa", "Raul Menezes assume a administração."], {"docId": "pdf"})
        sources = verified_facts([item], ["Capa", item["excerpt"]], {"docId": "pdf"})
        self.assertEqual(sources[0]["source"], {"docId": "pdf", "page": 2, "excerpt": item["excerpt"]})
        with self.assertRaises(ExcerptPageMismatch) as error:
            verified_facts([item, dict(item, page=1)], ["Capa", item["excerpt"]], {"docId": "pdf"})
        self.assertEqual(error.exception.fact_index, 1)

    def test_context_is_only_retrieved_during_tool_call(self):
        client = Mock()
        first = {"output": {"message": {"role": "assistant", "content": [{"toolUse": {
            "toolUseId": "t1", "name": "check_signing_authority", "input": {},
        }}]}}}
        second = {"stopReason": "end_turn", "output": {"message": {"content": [{"text": "APTO"}]}}}
        client.converse.side_effect = [first, second]
        context = Mock(return_value={"verdict": "APTO"})
        result = explain(client, context)
        context.assert_called_once()
        tool_result = client.converse.call_args.kwargs["messages"][-1]["content"][0]["toolResult"]
        self.assertEqual(tool_result["content"], [{"json": {"verdict": "APTO"}}])
        self.assertEqual(result["tool"], "check_signing_authority")
