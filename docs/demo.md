# Roteiro de banca — 4 minutos

Abra a URL da aplicação diretamente: não há chave nem login. Use somente os documentos sintéticos da apresentação.

1. **0:00–0:40 · Dor.** “São 16h50. Compras pede para enviar a minuta. Mas quem consultou a alteração societária mais recente? Uma procuração assinada não responde sozinha se o ato de hoje está coberto.”
2. **0:40–1:20 · Proposta.** Mostre o fluxo no [deck](pitch.pdf): dossiê por CNPJ → PDFs → classificação e revisão humana → decisão, cruzamento com QSA, linha do tempo e laudo. O vínculo é administração na outorga e na data do ato → procuração → signatário, ato e limite.
3. **1:20–2:15 · Caso normal.** Abra o dossiê Horizonte preparado com os PDFs sintéticos novos do teste E2E. Diga “Esperamos APTO: R$ 540 mil com limite de R$ 720 mil”. Mostre a procuração, página 2, e a linha do tempo. Consulte o assistente. O CNPJ da prova não tem QSA na BrasilAPI; abra também uma consulta separada a um CNPJ público para mostrar uma resposta real, sem anexar documentos de terceiros.
4. **2:15–3:30 · Mudança.** Envie `alteracao-nova.pdf`. O novo PDF pede revisão, mas ainda não altera os fatos confirmados. Abra **Revisar**, confronte o nome proposto com o trecho, corrija se necessário e confirme. Mostre o conflito de administração vigente sem trocar de minuta. Abra a fonte na página 2.
5. **3:30–4:00 · Fechamento.** Baixe o laudo e mostre veredito, revisor, data, páginas e hashes. O sistema não presume revogação nem comprova completude do acervo ou regras de assinatura conjunta.

**Preparação:** rode `python3 scripts/e2e_dossier.py --write-pdfs demo-docs/dossie` e prepare um dossiê com o CNPJ `98.765.432/9999-69`, revisando os três PDFs iniciais. Guarde a alteração para o upload ao vivo. O **Caso de exemplo** é um caminho alternativo: CT-400 → Gestor → upload da alteração → abra a evidência. Rode `scripts/e2e_dossier.py` e `scripts/e2e.py` com a URL do ambiente para verificar ambas as rotas.
