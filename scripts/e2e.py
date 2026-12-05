import argparse
import base64
import hashlib
import json
import os
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urldefrag, urljoin
from urllib.request import Request, urlopen


def run(root, key, offline):
    root = root.rstrip("/")

    def call(path, body=None, role="analista"):
        headers = {"content-type": "application/json", "x-demo-key": key, "x-demo-role": role}
        req = Request(root + "/api" + path, data=json.dumps(body).encode() if body is not None else None,
                      headers=headers)
        with urlopen(req, timeout=35) as result:
            return json.load(result)

    sid = "/sessions/" + call("/sessions", {})["id"]

    def check(label, case, expected, expected_files):
        data = {"caseId": case}
        result = call(sid + "/check", data)
        assert result["verdict"] == expected, result
        assert set(expected_files) <= {e["name"] for e in result["evidence"]}, result["evidence"]
        for e in result["evidence"]:
            link, fragment = urldefrag(urljoin(root + "/", e["url"]))
            assert fragment == "page=2" and e["page"] == 2 and e["excerpt"] and e["collectedAt"]
            headers = {"x-demo-key": key} if link.startswith(root + "/api/") else {}
            with urlopen(Request(link, headers=headers), timeout=12) as pdf:
                assert hashlib.sha256(pdf.read()).hexdigest() == e["sha256"]
        print(f"{label}: esperado={expected}; observado={result['verdict']}; fontes=" +
              ", ".join(f"{e['name']} p.{e['page']}" for e in result["evidence"]), flush=True)
        if not offline and case == "CT-400":
            agent = call(sid + "/agent", data)
            assert agent["tool"] == "check_signing_authority" and agent["context"]["verdict"] == expected
            assert agent["text"] and agent["model"]
            print(f"  IA em execução: {agent['model']} → {agent['tool']} → {agent['text']}", flush=True)
        return result

    check("T1", "CT-400", "APTO", ["contrato-social.pdf", "procuracao.pdf", "minuta-400.pdf"])
    check("T2b", "CT-600", "BLOQUEAR", ["procuracao.pdf", "minuta-600.pdf"])
    missing = check("T2c", "CT-SEM", "PEDIR REVISÃO", ["minuta-sem.pdf"])
    assert any("Nenhuma procuração" in g for g in missing["gaps"])
    name = "alteracao.pdf"
    pdf = Path("demo-docs", name).read_bytes()
    payload = {"name": name, "pdf": base64.b64encode(pdf).decode()}
    try:
        call(sid + "/documents", payload)
        raise AssertionError("Analista conseguiu inserir documento")
    except HTTPError as error:
        assert error.code == 403, error
    new_id = call(sid + "/documents", payload, role="gestor")["docId"]
    deadline = time.monotonic() + 90
    while True:
        new_doc = next(d for d in call(sid + "/documents") if d["docId"] == new_id)
        if new_doc["status"] != "pending":
            assert new_doc["status"] == "ready", new_doc
            break
        assert time.monotonic() < deadline, "Ingestão não terminou"
        time.sleep(2)
    after = check("T2a", "CT-400", "PEDIR REVISÃO", ["alteracao.pdf", "procuracao.pdf", "minuta-400.pdf"])
    assert any("administração vigente" in c for c in after["conflicts"])
    audit = call(sid + "/audit")
    actions = [a["action"] for a in audit]
    assert "PDF recebido" in actions and "Verificação determinística" in actions
    assert offline or "IA consultou a camada" in actions
    print("  Ingestão do novo documento: " + next(a["method"] for a in audit if a["action"] == "Extração concluída"))
    print("E2E OK: perfis, upload, evidências por hash e página, vigência e trilha de auditoria.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", help="URL base do site ou do API Gateway, sem /api")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    run(args.root, os.environ.get("GOVLEX_DEMO_KEY", ""), args.offline)
