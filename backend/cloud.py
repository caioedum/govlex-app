import base64
import json
import os
import time
from urllib.parse import unquote_plus
from uuid import uuid4

import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config
from botocore.exceptions import ClientError

from .service import Service, response

REGION = os.environ.get("AWS_REGION", "us-east-1")


class Cloud:
    def __init__(self):
        self.bucket = os.environ["DOCUMENTS_BUCKET"]
        self.s3 = boto3.client("s3", region_name=REGION, config=Config(signature_version="s3v4"))
        self.table = boto3.resource("dynamodb", region_name=REGION).Table(os.environ["CONTEXT_TABLE"])

    def put(self, session, key, row):
        self.table.put_item(Item=self.item(session, key, row))

    @staticmethod
    def item(session, key, row):
        return {"session": session, "key": key, "payload": json.dumps(row, ensure_ascii=False),
                "expires": int(time.time()) + 86400}

    def replace(self, session, key, expected, row, audit=None):
        put = dict(Item=self.item(session, key, row),
                   ConditionExpression="#payload = :expected AND #expires > :now",
                   ExpressionAttributeNames={"#payload": "payload", "#expires": "expires"},
                   ExpressionAttributeValues={":expected": json.dumps(expected, ensure_ascii=False),
                                              ":now": int(time.time())})
        try:
            if audit is None:
                self.table.put_item(**put)
            else:
                change = {"Put": dict(TableName=self.table.name, **put)}
                trail = {"Put": dict(TableName=self.table.name, Item=self.item(session, *audit))}
                self.table.meta.client.transact_write_items(TransactItems=[change, trail])
        except ClientError as error:
            code = error.response["Error"]["Code"]
            reasons = error.response.get("CancellationReasons") or []
            if (code == "ConditionalCheckFailedException" or
                    (code == "TransactionCanceledException" and reasons
                     and reasons[0].get("Code") == "ConditionalCheckFailed")):
                return False
            raise
        return True

    def get(self, session, key):
        result = self.table.get_item(Key={"session": session, "key": key}, ConsistentRead=True).get("Item")
        return json.loads(result["payload"]) if result and result["expires"] > time.time() else None

    def list(self, session, prefix):
        args = {"KeyConditionExpression": Key("session").eq(session) & Key("key").begins_with(prefix),
                "ConsistentRead": True, "ScanIndexForward": prefix != "audit#"}
        rows = []
        while True:
            result = self.table.query(**args)
            rows.extend(json.loads(row["payload"]) for row in result["Items"] if row["expires"] > time.time())
            if "LastEvaluatedKey" not in result or (prefix == "audit#" and len(rows) >= 25):
                return rows
            args["ExclusiveStartKey"] = result["LastEvaluatedKey"]

    @staticmethod
    def key(session, doc, queued=False):
        return f'{"incoming" if queued or doc.get("uploaded") else "baseline"}/{session}/{doc["docId"]}.pdf'

    def save(self, session, doc, data, queued=False):
        if queued:
            doc["uploaded"] = True
            self.put(session, "doc#" + doc["docId"], doc)
        result = self.s3.put_object(Bucket=self.bucket, Key=self.key(session, doc, queued),
                                    Body=data, ContentType="application/pdf")
        if not queued:
            self.put(session, "doc#" + doc["docId"], dict(doc, versionId=result["VersionId"]))

    def link(self, session, doc):
        return self.s3.generate_presigned_url("get_object", Params=self.object_params(session, doc), ExpiresIn=900)

    def object_params(self, session, doc):
        return {"Bucket": self.bucket, "Key": self.key(session, doc),
                **({"VersionId": doc["versionId"]} if doc.get("versionId") else {})}

    def pdf(self, session, doc):
        return self.s3.get_object(**self.object_params(session, doc))["Body"].read()

    def save_pages(self, session, doc, pages):
        key = f'review-text/{session}/{doc["docId"]}/{uuid4().hex}.json'
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=json.dumps(pages, ensure_ascii=False).encode(),
                           ContentType="application/json")
        return key

    def load_pages(self, session, doc):
        if "textKey" not in doc:
            return doc.get("pages", [])
        return json.load(self.s3.get_object(Bucket=self.bucket, Key=doc["textKey"])["Body"])


def service():
    model = boto3.client("bedrock-runtime", region_name=REGION,
                         config=Config(connect_timeout=4, read_timeout=18, retries={"total_max_attempts": 1}))
    return Service(Cloud(), model, os.environ.get("DEMO_KEY", ""), async_ingest=True)


def api(event, _context):
    request = event["requestContext"]["http"]
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body)
    status, payload = response(service(), request["method"], event["rawPath"], event.get("headers", {}), body)
    pdf = isinstance(payload, bytes)
    return {"statusCode": status, "headers": {"content-type": "application/pdf" if pdf else "application/json",
                                              "cache-control": "no-store", "x-content-type-options": "nosniff"},
            "body": base64.b64encode(payload).decode() if pdf else json.dumps(payload, ensure_ascii=False),
            "isBase64Encoded": pdf}


def ocr(bucket, key, version, page_count):
    client = boto3.client("textract", region_name=REGION)
    location = {"Bucket": bucket, "Name": key, **({"Version": version} if version else {})}
    job = client.start_document_text_detection(DocumentLocation={"S3Object": location})["JobId"]
    deadline = time.monotonic() + 65
    args = {"JobId": job}
    pages = [[] for _ in range(page_count)]
    while time.monotonic() < deadline:
        result = client.get_document_text_detection(**args)
        if result["JobStatus"] == "IN_PROGRESS":
            time.sleep(2)
            continue
        if result["JobStatus"] != "SUCCEEDED":
            break
        for block in result["Blocks"]:
            if block["BlockType"] == "LINE":
                pages[block["Page"] - 1].append(block["Text"])
        if "NextToken" not in result:
            return ["\n".join(p) for p in pages]
        args["NextToken"] = result["NextToken"]
    raise ValueError("OCR inconclusivo.")


def ingest(event, _context):
    app = service()
    for record in event["Records"]:
        obj = record["s3"]["object"]
        key = unquote_plus(obj["key"])
        _, session, filename = key.split("/")
        row = app.store.get(session, "doc#" + filename.removesuffix(".pdf"))
        if not row or row["status"] != "pending":
            continue
        version = obj["versionId"]
        item = dict(row, versionId=version)
        app.process(session, item, app.store.pdf(session, item),
                    lambda count: ocr(app.store.bucket, key, version, count), expected=row)
