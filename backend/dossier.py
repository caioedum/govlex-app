import hashlib
import json
import re
import time
from datetime import date
from textwrap import wrap
from urllib.request import Request, urlopen

from .intelligence import normalized, verified_facts
from .rules import NAME_CONFLICT, accent_variant, name_key, proxy_key, without_accents

DOCUMENT_KINDS = {
    "contrato_social": {"appointment"},
    "alteracao": {"appointment"},
    "procuracao": {"proxy", "revocation"},
    "minuta": {"draft"},
}


def term_key(value):
    return normalized(without_accents(value.casefold(), "NFKD"))


def cnpj(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9./ -]+", value):
        raise ValueError("Informe um CNPJ numérico válido.")
    n = re.sub(r"[^0-9]", "", value)
    if len(n) != 14 or len(set(n)) == 1:
        raise ValueError("Informe um CNPJ numérico válido.")
    for size in (12, 13):
        total = sum(int(digit) * (2 + index % 8) for index, digit in enumerate(reversed(n[:size])))
        if int(n[size]) != (11 - total % 11) % 11 % 10:
            raise ValueError("Dígitos verificadores do CNPJ inválidos.")
    return n


def dossier_facts(raw, pages, source, document_type, company):
    if not isinstance(document_type, str) or document_type not in DOCUMENT_KINDS:
        raise ValueError("Escolha o tipo de documento.")
    facts = verified_facts(raw, pages, source)
    for fact in facts:
        fact["company"] = cnpj(fact["company"])
        if fact["company"] != company:
            raise ValueError("O CNPJ extraído não é o CNPJ deste dossiê.")
        if fact["kind"] not in DOCUMENT_KINDS[document_type]:
            raise ValueError("O fato não corresponde ao tipo do documento.")
        if "proxyId" in fact:
            fact["proxyId"] = proxy_key(fact["proxyId"])
        for field in ("signer", "grantor", "delegate", "act"):
            if field in fact:
                fact[field] = normalized(fact[field])
        if "act" in fact:
            fact["act"] = term_key(fact["act"])
        for field in ("admins", "acts"):
            if field in fact:
                fact[field] = [normalized(v) if field == "admins" else term_key(v) for v in fact[field]]
        if fact["kind"] == "draft":
            # The case ID identifies the precise PDF, even when no reference appears in the text.
            fact["caseId"] = source["docId"]
    if document_type == "minuta" and len(facts) != 1:
        raise ValueError("Cada minuta deve conter um ato e um signatário para este recorte.")
    return facts


def cases_for(documents):
    return {
        d["docId"]: d["name"].removesuffix(".pdf") for d in documents
        if d["status"] == "ready" and d.get("documentType") == "minuta"
    }


def public_qsa(store, company, fetch=urlopen, clock=time.time):
    ts = clock()
    cached = store.get("public-qsa", company)
    if cached and cached["cacheUntil"] > ts:
        return cached["source"]
    url = "https://brasilapi.com.br/api/cnpj/v1/" + company
    source = {"name": "BrasilAPI · QSA", "url": url, "company": company,
              "collectedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))}
    ttl = 300
    try:
        request = Request(url, headers={"Accept": "application/json", "User-Agent": "GovLexPoderes/1.1"})
        with fetch(request, timeout=4) as response:
            raw = response.read(512_001)
        data = json.loads(raw)
        if len(raw) > 512_000 or cnpj(data["cnpj"]) != company or not isinstance(data["qsa"], list):
            raise ValueError("Resposta QSA incompatível.")
        admins = sorted({
            s["nome_socio"] for s in data["qsa"]
            if "administrador" in term_key(s.get("qualificacao_socio") or "")
            and isinstance(s.get("nome_socio"), str) and s["nome_socio"].strip()
        })
        source.update(status="available", admins=admins, sha256=hashlib.sha256(raw).hexdigest())
        ttl = 3600
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        source.update(status="unavailable", admins=[])
    store.put("public-qsa", company, {"cacheUntil": ts + ttl, "source": source})
    return source


def dossier_context(result, documents, public):
    on = result["date"]
    company = result["company"]
    facts = [f for d in documents if d["status"] == "ready" for f in d["facts"] if f["company"] == company]
    signer = name_key((result["draft"] or {}).get("signer", ""))
    proxies = [f for f in facts if signer and f["kind"] == "proxy"
               and (name_key(f["delegate"]) == signer or accent_variant(name_key(f["delegate"]), signer))]
    proxy_ids = {proxy_key(p["proxyId"]) for p in proxies}
    events = [{"date": on, "type": "ato", "label": "Data do ato em análise"}]

    def event(fact, date_field, category, label):
        events.append({"date": fact[date_field], "type": category, "label": label, "source": fact["source"]})

    appointments = [f for f in facts if f["kind"] == "appointment"]
    for fact in appointments:
        event(fact, "effectiveOn", "administração", "Administração: " + ", ".join(fact["admins"]))
    for fact in proxies:
        event(fact, "effectiveOn", "procuração", "Início da procuração " + fact["proxyId"])
        event(fact, "expiresOn", "procuração", "Último dia de vigência: " + fact["proxyId"])
    for fact in facts:
        if fact["kind"] == "revocation" and proxy_key(fact["proxyId"]) in proxy_ids:
            event(fact, "effectiveOn", "revogação", "Revogação: " + fact["proxyId"])
    result["timeline"] = sorted(events, key=lambda e: e["date"])
    result["publicRegistry"] = public
    current = [a for a in appointments if a["effectiveOn"] <= date.today().isoformat()]
    if public["status"] == "available" and public["admins"] and current:
        latest = max(a["effectiveOn"] for a in current)
        admins = {name_key(n) for a in current if a["effectiveOn"] == latest for n in a["admins"]}
        qsa = {name_key(n) for n in public["admins"]}
        if admins != qsa:
            accent_only = set(map(without_accents, admins)) == set(map(without_accents, qsa))
            result["conflicts"].append(f"QSA e administração societária: {NAME_CONFLICT}." if accent_only else
                                       "O QSA consultado hoje diverge da administração societária vigente hoje. Confirme a atualização cadastral e a representação.")
            for a in current:
                if a["effectiveOn"] == latest and a["source"] not in result["evidence"]:
                    result["evidence"].append(dict(a["source"]))
            if result["verdict"] == "APTO":
                result["verdict"] = "PEDIR REVISÃO"
    return result


def report_pdf(context, reviewer, issued):
    lines = [f"Veredito: {context['verdict']}", f"CNPJ: {context['company']}",
             f"Minuta: {context['caseId']}", f"Data do ato: {context['date']}",
             f"Emitido em (UTC): {issued}", f"Revisor declarado: {reviewer}", ""]
    draft = context.get("draft")
    if draft:
        lines += [f"Signatário: {draft['signer']}", f"Ato: {draft['act']}",
                  f"Valor em centavos: {draft['amountCents']}", ""]
    public = context.get("publicRegistry")
    if public:
        lines += [f"BrasilAPI QSA: {public['status']} | coleta {public['collectedAt']}", public["url"]]
        if public.get("sha256"):
            lines += ["SHA-256 (resposta QSA): " + public["sha256"]]
        if public.get("admins"):
            lines += ["Administradores no QSA: " + ", ".join(public["admins"])]
        lines += [""]
    lines += ["Conflito: " + x for x in context["conflicts"]]
    lines += ["Lacuna: " + x for x in context["gaps"]]
    for source in context["evidence"]:
        lines += ["", f"{source['name']} | página {source['page']} | {source['docId']}",
                  f"SHA-256: {source['sha256']}", "Coleta: " + source["collectedAt"],
                  "Confirmação: " + source.get("reviewer", "acervo de exemplo") + " " + source.get("reviewedAt", ""),
                  source["excerpt"]]
    lines += ["", "Apoio à revisão, sem assinatura digital. Não substitui parecer jurídico."]
    lines = [chunk for line in lines for chunk in (wrap(line, 85) or [""])]
    batches = [lines[i:i + 49] for i in range(0, len(lines), 49)]
    kids = " ".join(f"{5 + 2 * i} 0 R" for i in range(len(batches)))
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Count {len(batches)} /Kids [{kids}] >>".encode(),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"]
    for i, batch in enumerate(batches):
        title = "Laudo de verificação".encode("cp1252").hex().encode()
        stream = (b"0.08 0.14 0.22 rg BT /F1 9 Tf 48 801 Td (GOVLEX PODERES) Tj ET\n"
                  b"BT /F2 22 Tf 48 773 Td <" + title + b"> Tj ET\n"
                  b"0.22 0.30 0.72 RG 48 759 m 547 759 l S\n"
                  b"0.13 0.17 0.23 rg BT /F1 10 Tf 13 TL 48 738 Td\n")
        for line in batch:
            stream += b"<" + line.encode("cp1252", "replace").hex().encode() + b"> Tj T*\n"
        stream += b"ET"
        objects += [f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {6 + 2 * i} 0 R >>".encode(),
                    f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [b"0000000000 65535 f \n"]
    for i, obj in enumerate(objects, 1):
        offsets.append(f"{len(pdf):010d} 00000 n \n".encode())
        pdf.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n".encode() + b"".join(offsets))
    pdf.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(pdf)
