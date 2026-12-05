import argparse
import base64
import hashlib
import io
import json
import os
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urldefrag, urljoin
from urllib.request import Request, urlopen

from pypdf import PdfReader
from reportlab.pdfgen.canvas import Canvas

CNPJ = "98765432999969"
DISPLAY_CNPJ = "98.765.432/9999-69"
REVIEWER = "Mariana, analista de testes"
FILES = {
    "societario-novo.pdf": ("Contrato social", "Em 10/01/2020, Eduardo Nunes assume a administração integral da sociedade.",
                           "contrato_social", dict(kind="appointment", effectiveOn="2020-01-10", admins=["Eduardo Nunes"])),
    "mandato-novo.pdf": ("Procuração PR-82", "PR-82: Eduardo Nunes outorga a Camila Reis poderes para fornecimento até R$ 720.000,00, de 01/06/2025 a 31/12/2031.",
                         "procuracao", dict(kind="proxy", proxyId="PR-82", grantor="Eduardo Nunes", delegate="Camila Reis",
                                           effectiveOn="2025-06-01", expiresOn="2031-12-31", acts=["fornecimento"], limitCents=72_000_000)),
    "minuta-nova.pdf": ("Minuta comercial MN-82", "MN-82: Camila Reis assinará contrato de fornecimento no valor de R$ 540.000,00.",
                        "minuta", dict(kind="draft", caseId="MN-82", signer="Camila Reis", act="fornecimento", amountCents=54_000_000)),
    "alteracao-nova.pdf": ("Alteração do contrato social", "Desde 15/11/2026, Alice Ramos assume integralmente a administração e substitui Eduardo Nunes.",
                           "alteracao", dict(kind="appointment", effectiveOn="2026-11-15", admins=["Alice Ramos"])),
}


def pdf_for(title, clause, cnpj=DISPLAY_CNPJ):
    data = io.BytesIO()
    pdf = Canvas(data, invariant=True)
    for page in (1, 2):
        pdf.drawString(48, 780, title + " - DOCUMENTO SINTÉTICO PARA TESTE")
        pdf.drawString(48, 752, "Horizonte Laboratórios Fictícios Ltda. - CNPJ " + cnpj)
        if page == 2:
            words = clause.split()
            split = 12 if len(words) > 12 else len(words)
            pdf.drawString(48, 707, " ".join(words[:split]))
            if words[split:]:
                pdf.drawString(48, 684, " ".join(words[split:]))
        pdf.showPage()
    pdf.save()
    return data.getvalue()


def run(root, key, offline=False):
    root = root.rstrip("/")
    headers = {"content-type": "application/json", "x-demo-key": key, "x-demo-role": "analista"}

    def call(path, body=None, binary=False):
        raw = json.dumps(body).encode() if body is not None else None
        with urlopen(Request(root + "/api" + path, headers=headers, data=raw), timeout=35) as response:
            return response.read() if binary else json.load(response)

    sm = call("/sessions", {"mode": "dossier", "company": DISPLAY_CNPJ, "label": "Horizonte | validação de documentos novos"})
    assert sm["company"] == CNPJ and sm["cases"] == {}
    sid = "/sessions/" + sm["id"]
    reg = call(sid + "/registry")
    assert reg["url"].endswith("/" + CNPJ) and reg["status"] == "unavailable", reg
    print("QSA para CNPJ sintético: indisponível, com link e sem bloquear a verificação documental.", flush=True)

    def upload(names):
        ids = {}
        for name in names:
            title, clause, _, _ = FILES[name]
            pdf = pdf_for(title, clause)
            uploaded = call(sid + "/documents", {"name": name, "pdf": base64.b64encode(pdf).decode()})
            assert uploaded["sha256"] == hashlib.sha256(pdf).hexdigest()
            ids[name] = uploaded["docId"]
        deadline = time.monotonic() + 110
        while True:
            docs = {d["docId"]: d for d in call(sid + "/documents")}
            if all(docs[id]["status"] == "review" for id in ids.values()):
                return ids
            assert time.monotonic() < deadline, docs
            time.sleep(2)

    def review(name, id):
        _, excerpt, kind, fact = FILES[name]
        path = sid + "/documents/" + id
        detail = call(path)
        assert detail["status"] == "review" and not detail["facts"]
        if not offline:
            assert detail["proposal"]["documentType"] == kind, (name, detail["proposal"], detail["warnings"])
            assert detail["proposal"]["company"] == CNPJ, (name, detail["proposal"])
        try:
            call(path, {"documentType": kind, "facts": [dict(fact, company=CNPJ, page=1, excerpt=excerpt)], "reviewer": REVIEWER})
            raise AssertionError("Trecho fora da página foi confirmado")
        except HTTPError as error:
            assert error.code == 422, error
            assert json.load(error) == {"error": "Trecho não corresponde à página.", "factIndex": 0}
        approved = call(path, {"documentType": kind, "facts": [dict(fact, company=CNPJ, page=2, excerpt=excerpt)], "reviewer": REVIEWER})
        assert approved["status"] == "ready"
        print("Revisado:", name, "→", kind, "(p.2)", flush=True)

    initial = upload(list(FILES)[:3])
    assert call(sid)["cases"] == {}
    for name, id in initial.items():
        review(name, id)
    case = initial["minuta-nova.pdf"]
    query = {"caseId": case, "date": "2026-12-05"}
    before = call(sid + "/check", query)
    assert before["verdict"] == "APTO", before
    assert {t["type"] for t in before["timeline"]} == {"administração", "procuração", "ato"}
    foreign = pdf_for("Contrato social de outra empresa", "Outra pessoa assume a administração.", "99.999.999/9999-62")
    wrong = call(sid + "/documents", {"name": "empresa-errada.pdf", "pdf": base64.b64encode(foreign).decode()})
    assert call(sid + "/check", query)["verdict"] == "PEDIR REVISÃO"
    discard_path = sid + "/documents/" + wrong["docId"] + "/discard"
    payload = {"reason": "Documento de outra empresa", "reviewer": REVIEWER}
    try:
        discarded = call(discard_path, payload)
    except HTTPError as error:
        assert error.code == 409, error
        discarded = call(discard_path, payload)
    assert discarded["status"] == "discarded"
    assert call(sid + "/check", query)["verdict"] == "APTO"
    assert any(a["action"] == "Documento descartado" and a["reason"] == payload["reason"]
               for a in call(sid + "/audit"))
    print("Descarte: documento de outra empresa removido da decisão com motivo e responsável registrados.", flush=True)
    docs = upload(["alteracao-nova.pdf"])
    pending = call(sid + "/check", query)
    assert pending["verdict"] == "PEDIR REVISÃO" and pending["gaps"] and not pending["conflicts"], pending
    assert pending["gaps"] == ["Falta confirmação humana dos fatos de alteracao-nova.pdf."], pending
    review("alteracao-nova.pdf", docs["alteracao-nova.pdf"])
    after = call(sid + "/check", query)
    assert after["verdict"] == "PEDIR REVISÃO" and any("administração vigente" in c for c in after["conflicts"]), after
    evidence = next(e for e in after["evidence"] if e["name"] == "alteracao-nova.pdf")
    link, fragment = urldefrag(urljoin(root, evidence["url"]))
    with urlopen(link, timeout=12) as pdf:
        assert fragment == "page=2" and hashlib.sha256(pdf.read()).hexdigest() == evidence["sha256"]
    pdf = call(sid + "/report", dict(query, reviewer=REVIEWER), binary=True)
    content = " ".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    for expected in ("PEDIR REVISÃO", REVIEWER, "alteracao-nova.pdf", evidence["sha256"]):
        assert expected in content, expected
    assert any(a["action"] == "Laudo emitido" and a["reviewer"] == REVIEWER for a in call(sid + "/audit"))
    real = call("/sessions", {"mode": "dossier", "company": "33.000.167/0001-01", "label": "Validação da fonte pública"})
    public = call("/sessions/" + real["id"] + "/registry")
    assert public["status"] == "available" and public["sha256"], public
    assert public == call("/sessions/" + real["id"] + "/registry"), "Consulta pública não reutilizou cache"
    print("BrasilAPI real: consulta disponível; cache reutilizado.", flush=True)
    print("Dossiê E2E OK: PDFs inéditos, revisão obrigatória, APTO → pendência → conflito, linha do tempo e laudo PDF.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("url", nargs="?")
    parser.add_argument("--offline", action="store_true", help="Não exige classificação Bedrock; QSA permanece online.")
    parser.add_argument("--write-pdfs", type=Path, help="Gera os quatro PDFs novos para apresentação.")
    args = parser.parse_args()
    if args.write_pdfs:
        args.write_pdfs.mkdir(parents=True, exist_ok=True)
        for name, (title, clause, _, _) in FILES.items():
            (args.write_pdfs / name).write_bytes(pdf_for(title, clause))
    elif args.url:
        run(args.url, os.environ.get("GOVLEX_DEMO_KEY", ""), args.offline)
    else:
        parser.error("Forneça a URL ou --write-pdfs")
