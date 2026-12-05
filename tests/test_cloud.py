import json
import unittest
from unittest.mock import Mock, patch

import boto3
from botocore.exceptions import ClientError

from backend.cloud import Cloud


class CloudTest(unittest.TestCase):
    def test_discard_writes_condition_and_audit_in_one_transaction(self):
        store = Cloud.__new__(Cloud)
        store.table = boto3.resource("dynamodb", region_name="us-east-1",
                                     aws_access_key_id="test", aws_secret_access_key="test").Table("context")
        original = {"status": "review"}
        discarded = {"status": "discarded"}
        audit = ("audit#1", {"reason": "Outra empresa", "reviewer": "Laura"})
        client = store.table.meta.client
        with patch.object(client._endpoint, "make_request", return_value=(Mock(status_code=200), {})) as send:
            self.assertTrue(store.replace("session", "doc#1", original, discarded, audit=audit))
        send.assert_called_once()
        operation, request = send.call_args.args
        self.assertEqual(operation.name, "TransactWriteItems")
        change, trail = (item["Put"] for item in json.loads(request["body"])["TransactItems"])
        self.assertEqual(change["Item"]["key"], {"S": "doc#1"})
        self.assertEqual(json.loads(change["Item"]["payload"]["S"]), discarded)
        self.assertEqual(change["ConditionExpression"], "#payload = :expected AND #expires > :now")
        self.assertEqual(json.loads(change["ExpressionAttributeValues"][":expected"]["S"]), original)
        self.assertEqual(trail["Item"]["key"], {"S": audit[0]})
        self.assertEqual(json.loads(trail["Item"]["payload"]["S"]), audit[1])

        with patch.object(client, "transact_write_items", side_effect=ClientError({
            "Error": {"Code": "TransactionCanceledException"},
            "CancellationReasons": [{"Code": "ConditionalCheckFailed"}, {"Code": "None"}],
        }, "TransactWriteItems")):
            self.assertFalse(store.replace("session", "doc#1", original, discarded, audit=audit))
