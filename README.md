# GovLex Poderes · Equipe GovFlex

**Quem pode assinar isto?** Antes de enviar uma minuta, o jurídico precisa comprovar que o signatário tem poderes para aquele ato, valor e data. O GovLex cruza contrato social, alterações, procuração, minuta e quadro societário público, com revisão humana dos fatos documentais e links para as fontes.

[Pitch de quatro slides](docs/pitch.pdf) · [Roteiro de quatro minutos](docs/demo.md)

## Fluxo do dossiê

1. Crie um **Novo dossiê** com nome e CNPJ da empresa representada. A API valida os dígitos verificadores.
2. Arraste ou selecione vários PDFs: contrato social, alterações, procurações e minutas. Até 12 documentos de 2 MB e 12 páginas por dossiê/documento, respectivamente. Bedrock sugere tipo, CNPJ e fatos estruturados. Quando a sugestão é insuficiente, preencha os campos manualmente.
3. Em **Revisar**, confira o tipo, o CNPJ, os fatos e a página indicada. Corrija os campos, marque o trecho literal e confirme com o nome do revisor. O motor usa apenas os fatos confirmados; um arquivo pendente impede um `APTO`.
4. Escolha uma minuta confirmada e a data do ato. A decisão é atualizada após upload e confirmação. A linha do tempo mostra administração, outorga, vencimento, eventual revogação e data do ato, com acesso à página de cada documento.
5. Veja o **QSA** da BrasilAPI ao lado do acervo. A comparação usa administradores explicitamente identificados, não todos os sócios. Quando diverge da administração vigente hoje, cria um conflito com link; a divergência não reconstitui a situação cadastral em data passada. Falha da fonte é indicada e não substitui a evidência dos PDFs.
6. Gere o **laudo PDF** com veredito, pendências, fontes, páginas, trechos, hashes, data e revisor declarado. O laudo não tem assinatura digital.

Envie só documentos autorizados para processamento na AWS. Use **Abrir caso de exemplo** se quiser reproduzir o roteiro sem preparar PDFs.

## Caso de exemplo e regressão

Empresa, pessoas, valores e documentos são **simulados**. Comece com CT-400, consulte o assistente e abra a procuração na página 2. Troque o perfil para **Gestor**, baixe e envie `alteracao.pdf` na seção **Teste de mudança**; a minuta é reavaliada, sem trocar de caso. Use **Auditoria** para mostrar consultas e upload, ou **Reiniciar demo** para criar uma sessão limpa.

| Teste | Entrada | Esperado | Observado na API local e no API Gateway com Bedrock real | Fonte verificável |
| --- | --- | --- | --- | --- |
| T1 | CT-400, Helena, R$ 400 mil; P-017 cobre R$ 500 mil; Raul vigente | APTO | APTO | `minuta-400.pdf`, `procuracao.pdf` e `contrato-social.pdf`, p. 2 |
| T2a | Mesmo caso; upload de alteração que substitui Raul em 04/12/2026 | PEDIR REVISÃO, conflito de vigência | PEDIR REVISÃO | `alteracao.pdf`, p. 2, junto às fontes de T1 |
| T2b | CT-600, R$ 600 mil antes da alteração | BLOQUEAR por limite | BLOQUEAR | `minuta-600.pdf` e `procuracao.pdf`, p. 2 |
| T2c | CT-SEM, Bruno, sem procuração encontrada | PEDIR REVISÃO, lacuna | PEDIR REVISÃO | `minuta-sem.pdf`, p. 2; ausência sinalizada no acervo da sessão |

O E2E abre os PDFs vinculados, valida página e SHA-256, e prova as chamadas de ferramenta em T1/T2a. O gerador do corpus coloca as cláusulas na página 2 propositalmente. O E2E do dossiê gera outros quatro PDFs e valida classificação, estado não confirmado, reprovação de trecho em página errada, revisão humana, linha do tempo, laudo, fonte pública real e ausência de QSA no CNPJ sintético. Modelo exercitado: `us.amazon.nova-pro-v1:0`.

## COGFRA e arquitetura

| Pergunta | Implementação |
| --- | --- |
| **Capture** | PDF no S3 privado e versionado; ID, página, trecho literal, SHA-256 e data de coleta; link assinado para a versão por 15 minutos. |
| **Organize** | No DynamoDB os documentos e seus fatos são agrupados por sessão; o motor liga ID empresarial, procuração, outorgante, signatário e ato. |
| **Govern** | Chave compartilhada do workspace, trilha de consultas, uploads, confirmações e laudos. A revisão é obrigatória no dossiê. O nome informado e o seletor de perfis do exemplo **não são autenticação individual**. |
| **Freshness** | Regras comparam vigência na data do ato e administração na data da outorga. A data de coleta não determina qual cláusula está vigente. |
| **Retrieve** | Context API devolve veredito, evidências aplicáveis, lacunas e conflitos. Ausência de prova não equivale a prova de falta de poderes. |
| **Agents** | Bedrock Converse chama `check_signing_authority` durante a execução e explica o contexto. A resposta da ferramenta, não o texto gerado, alimenta os cartões. |

`React + Vite → CloudFront (origens S3 privado e HTTP API Gateway) → Lambda Python → DynamoDB/S3/Bedrock`.
Uploads gravam PDF no S3 e disparam a Lambda de ingestão: pypdf, Textract para páginas sem texto e Bedrock para classificação e extração estruturada. A decisão aguarda a confirmação do revisor, e cada trecho deve estar literalmente na página indicada. O dossiê **não usa anotações do corpus sintético**; elas ficam restritas ao caso de exemplo. O cache no DynamoDB guarda o recorte do QSA por 1 h em caso de sucesso e por 5 min em caso de falha. Só o CNPJ vai à BrasilAPI; os PDFs não saem para essa fonte.

## Executar localmente

Requer Python 3.10+ e Node.js 20+. Em uma instalação nova:

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
npm ci
python3 scripts/make_fixtures.py
python3 -m backend.local --bedrock
```

Em outro terminal, rode `npm run dev` e abra `http://127.0.0.1:5173`. A API local usa armazenamento em memória. `--bedrock` usa credenciais disponíveis no ambiente/perfil AWS com acesso ao modelo em `us-east-1`; não coloque chaves no projeto. Sem essa flag, os PDFs do corpus e as regras funcionam sem internet, mas o assistente fica explicitamente indisponível.

```sh
python3 -m unittest discover -s tests -v
python3 scripts/e2e.py http://127.0.0.1:8080
python3 scripts/e2e_dossier.py http://127.0.0.1:8080
python3 scripts/e2e_dossier.py --write-pdfs demo-docs/dossie
# Para a API iniciada sem --bedrock:
python3 scripts/e2e.py http://127.0.0.1:8080 --offline
```

## Release na AWS

O CDK usa as permissões da sessão de deploy e um bucket dedicado a artefatos, sem criar papéis de bootstrap administrativos. Requer acesso a CloudFormation, S3, IAM, Lambda, DynamoDB, API Gateway, CloudFront e permissões de invocação do modelo; o deploy não usa as credenciais do navegador. Em Bash, com as dependências acima instaladas:

```sh
npm run prepare:release
npm run cdk -- deploy GovLexPoderesRelease
read -rs GOVLEX_DEMO_KEY  # chave de demo com pelo menos 24 caracteres
export GOVLEX_DEMO_KEY
npm --silent run cdk -- deploy GovLexPoderes --parameters DemoKey="$GOVLEX_DEMO_KEY"
# Use o output SiteUrl, ou ApiUrl sem o sufixo /api:
python3 scripts/e2e.py "$SITE_URL"
python3 scripts/e2e_dossier.py "$SITE_URL"
```

`SiteUrl` e `ApiUrl` são outputs do stack de aplicação. Compartilhe a chave com a banca por canal privado, nunca em links, commits ou prints. CloudFront não guarda respostas da API em cache. Sessões do DynamoDB expiram em 24 horas; documentos passam por ciclo de vida do S3. A chave compartilhada e a retenção curta não substituem controles de acesso, identidade e governança exigidos para produção.

## Limitações

- **Política demonstrativa:** ex-administrador pede revisão, não implica revogação automática. Assinaturas conjuntas, poderes implícitos, cadeias de substabelecimento e completude do acervo não são comprovados pelo protótipo.
- A extração verifica a origem literal do trecho, não prova que sua interpretação pelo modelo está correta. A IA pode errar ao explicar; abra as fontes antes de agir.
- O recorte valida CNPJ numérico e uma minuta com um ato e um signatário. O QSA é uma fonte cadastral complementar e não substitui registro oficial, nem cobre data histórica. O OCR na AWS não faz parte da prova E2E, que usa PDFs com texto.
