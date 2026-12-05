import unicodedata
from datetime import date


def proxy_key(value):
    return " ".join(value.split())


def name_key(value):
    return " ".join(unicodedata.normalize("NFC", value.lower()).split())


def without_accents(value, form="NFD"):
    return "".join(c for c in unicodedata.normalize(form, value) if not unicodedata.combining(c))


def accent_variant(left, right):
    return left != right and without_accents(left) == without_accents(right)


NAME_CONFLICT = "grafia divergente, confirmar identidade"


def admin_keys(fact):
    return frozenset(name_key(name) for name in fact["admins"])


def act_key(value):
    key = name_key(value)
    if key in {"contrato de fornecimento", "contratos de fornecimento",
               "assinar contrato de fornecimento", "assinar contratos de fornecimento"}:
        return "fornecimento"
    return key


def proxy_values(fact):
    return {k: name_key(v) if k in ("grantor", "delegate")
            else frozenset(map(act_key, v)) if k == "acts" else v
            for k, v in fact.items() if k != "source"}


def evaluate(documents, company, case_id, on):
    """Evaluate a point-in-time decision over extracted, source-backed facts."""
    date.fromisoformat(on)
    facts = [
        fact for doc in documents if doc["status"] == "ready"
        for fact in doc["facts"] if fact["company"] == company
    ]
    facts = sorted(
        (dict(f, proxyId=proxy_key(f["proxyId"])) if "proxyId" in f else f for f in facts),
        key=lambda f: (f["source"]["docId"], f["source"]["page"], f["source"]["excerpt"]),
    )
    evidence, conflicts, gaps = {}, [], []
    result = {
        "company": company, "caseId": case_id, "date": on,
        "verdict": "PEDIR REVISÃO", "conflicts": conflicts, "gaps": gaps,
        "evidence": [], "draft": None,
    }

    def cite(*items):
        for fact in items:
            source = fact["source"]
            evidence[(source["docId"], source["page"], source["excerpt"])] = dict(source)

    def finish(verdict="PEDIR REVISÃO"):
        result.update(verdict=verdict, evidence=list(evidence.values()))
        return result

    if any(doc["status"] not in ("ready", "discarded", "review") for doc in documents):
        gaps.append("Há documentos em processamento ou com extração inconclusiva.")
    awaiting_review = {doc["name"] for doc in documents if doc["status"] == "review"}
    gaps.extend(f"Falta confirmação humana dos fatos de {name}." for name in sorted(awaiting_review))

    drafts = [f for f in facts if f["kind"] == "draft" and f["caseId"] == case_id]
    if len(drafts) != 1:
        cite(*drafts)
        if drafts:
            conflicts.append("Mais de uma minuta corresponde ao mesmo identificador.")
        else:
            gaps.append("Minuta não localizada para este caso.")
        return finish()
    draft = drafts[0]
    cite(draft)
    result["draft"] = {
        key: draft[key] for key in ("caseId", "signer", "act", "amountCents")
    }

    appointments = sorted(
        (f for f in facts if f["kind"] == "appointment" and f["effectiveOn"] <= on),
        key=lambda f: f["effectiveOn"],
    )
    if not appointments:
        gaps.append("Não há composição de administração vigente na data do ato.")
    else:
        current = [
            f for f in appointments if f["effectiveOn"] == appointments[-1]["effectiveOn"]
        ]
        cite(*current)
        compositions = {admin_keys(f) for f in current}
        if len(compositions) != 1:
            unaccented = {frozenset(map(without_accents, names)) for names in compositions}
            message = "Documentos da mesma vigência divergem sobre a administração"
            conflicts.append(f"{message}: {NAME_CONFLICT}." if len(unaccented) == 1 else message + ".")
    signer = name_key(draft["signer"])
    proxies = [
        f for f in facts if f["kind"] == "proxy" and name_key(f["delegate"]) == signer
    ]
    spelling_variants = [
        f for f in facts if f["kind"] == "proxy" and accent_variant(name_key(f["delegate"]), signer)
    ]
    def cite_spelling_variants():
        if spelling_variants:
            cite(*spelling_variants)
            conflicts.append(f"Signatário da minuta e outorgado: {NAME_CONFLICT}.")

    if not proxies and not spelling_variants:
        gaps.append("Nenhuma procuração foi localizada para o signatário da minuta.")
    if gaps or conflicts:
        cite(*proxies)
        cite_spelling_variants()
        return finish()

    review, blocked, candidate_gaps, identity_conflicts = [], [], [], []
    base_evidence = evidence.copy()
    rejected_evidence = {}
    valid_evidence = None
    for proxy in proxies:
        rejected_evidence.update(evidence)
        evidence = base_evidence.copy()
        cite(proxy)
        versions = [f for f in facts if f["kind"] == "proxy" and f["proxyId"] == proxy["proxyId"]]
        if any(proxy_values(f) != proxy_values(proxy) for f in versions):
            cite(*versions)
            review.append(f'{proxy["proxyId"]}: documentos divergem sobre a mesma procuração.')
            if any(accent_variant(name_key(f["grantor"]), name_key(proxy["grantor"]))
                   for f in versions):
                identity_conflicts.append(f'{proxy["proxyId"]}: outorgante com {NAME_CONFLICT}.')
            continue
        if not proxy["effectiveOn"] <= on <= proxy["expiresOn"]:
            review.append(f'{proxy["proxyId"]}: procuração fora da vigência na data do ato.')
            continue
        revocations = [
            f for f in facts if f["kind"] == "revocation" and
            f["proxyId"] == proxy["proxyId"] and f["effectiveOn"] <= on
        ]
        if revocations:
            cite(*revocations)
            review.append(f'{proxy["proxyId"]}: revogação vigente localizada.')
            continue
        admins_at_grant = [f for f in appointments if f["effectiveOn"] <= proxy["effectiveOn"]]
        if not admins_at_grant:
            candidate_gaps.append(f'{proxy["proxyId"]}: falta registro da administração na data da outorga.')
            continue
        inception = [
            f for f in admins_at_grant if f["effectiveOn"] == admins_at_grant[-1]["effectiveOn"]
        ]
        cite(*inception)
        grantor = name_key(proxy["grantor"])
        grant_admins = {admin_keys(f) for f in inception}
        current_admins = admin_keys(current[0])
        if any(grantor not in names and any(accent_variant(grantor, name) for name in names)
               for names in (*grant_admins, current_admins)):
            identity_conflicts.append(f'{proxy["proxyId"]}: outorgante e administração com {NAME_CONFLICT}.')
            continue
        if len(grant_admins) != 1 or grantor not in admin_keys(inception[0]):
            review.append(f'{proxy["proxyId"]}: outorgante não demonstrado na administração na data da outorga.')
            continue
        if grantor not in current_admins:
            review.append(f'{proxy["proxyId"]}: outorgante não consta na administração vigente; confirme se os poderes subsistem.')
            continue
        if act_key(draft["act"]) not in map(act_key, proxy["acts"]):
            blocked.append(f'{proxy["proxyId"]}: o poder específico para este ato não consta.')
            continue
        if draft["amountCents"] > proxy["limitCents"]:
            value = f'{proxy["limitCents"] / 100:,.2f}'.translate(str.maketrans(",.", ".,"))
            blocked.append(f'{proxy["proxyId"]}: valor da minuta excede o limite de R$ {value}.')
            continue
        if valid_evidence is None:
            valid_evidence = evidence.copy()

    if valid_evidence is not None and not identity_conflicts:
        evidence = valid_evidence
        return finish("APTO")
    evidence = rejected_evidence | evidence
    gaps.extend(dict.fromkeys(candidate_gaps))
    conflicts.extend(dict.fromkeys(identity_conflicts + review + blocked))
    if blocked and not (identity_conflicts or review or gaps):
        return finish("BLOQUEAR")
    cite_spelling_variants()
    return finish()
