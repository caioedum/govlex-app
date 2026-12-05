COMPANY = "AURORA-01"
TODAY = "2026-12-05"
CASES = {
    "CT-400": "Fornecimento de equipamentos",
    "CT-600": "Ampliação do fornecimento",
    "CT-SEM": "Fornecimento com signatário sem procuração",
}
DOCUMENTS = {
    "contrato-social.pdf": (
        "Contrato social", "Em 01/01/2026, Raul Menezes assume a administração da sociedade.",
        {"kind": "appointment", "effectiveOn": "2026-01-01", "admins": ["Raul Menezes"]},
    ),
    "procuracao.pdf": (
        "Procuração P-017",
        "P-017: Raul Menezes outorga a Helena Costa poderes para contrato de fornecimento, até R$ 500.000,00, de 01/02/2026 a 31/12/2026.",
        {"kind": "proxy", "proxyId": "P-017", "grantor": "Raul Menezes", "delegate": "Helena Costa",
         "acts": ["fornecimento"], "limitCents": 50_000_000, "effectiveOn": "2026-02-01", "expiresOn": "2026-12-31"},
    ),
    "minuta-400.pdf": (
        "Minuta CT-400", "CT-400: Helena Costa assinará contrato de fornecimento no valor de R$ 400.000,00.",
        {"kind": "draft", "caseId": "CT-400", "signer": "Helena Costa", "act": "fornecimento", "amountCents": 40_000_000},
    ),
    "minuta-600.pdf": (
        "Minuta CT-600", "CT-600: Helena Costa assinará contrato de fornecimento no valor de R$ 600.000,00.",
        {"kind": "draft", "caseId": "CT-600", "signer": "Helena Costa", "act": "fornecimento", "amountCents": 60_000_000},
    ),
    "minuta-sem.pdf": (
        "Minuta CT-SEM", "CT-SEM: Bruno Lima assinará contrato de fornecimento no valor de R$ 400.000,00.",
        {"kind": "draft", "caseId": "CT-SEM", "signer": "Bruno Lima", "act": "fornecimento", "amountCents": 40_000_000},
    ),
    "alteracao.pdf": (
        "Alteração contratual 02",
        "Em 04/12/2026, Lia Duarte assume a administração da sociedade e substitui integralmente Raul Menezes.",
        {"kind": "appointment", "effectiveOn": "2026-12-04", "admins": ["Lia Duarte"]},
    ),
}
BASELINE = tuple(name for name in DOCUMENTS if name != "alteracao.pdf")
HEADER = "Aurora Equipamentos Ltda. — ID empresarial AURORA-01"
