import { useEffect, useRef, useState } from 'react';
import { ArrowDownToLine, ArrowLeft, ArrowRight, ArrowUpRight, Building2, Check, CircleAlert, FileText, History, Layers3, Plus, Scale, ShieldCheck, Sparkles, Upload } from 'lucide-react';
import ActDateInput, { displayDate, parseActDate } from './ActDateInput';

type Source = { docId: string; name: string; page: number; excerpt: string; sha256: string; collectedAt: string; reviewer?: string; url: string };
type Fact = { kind: string; company: string; page: number; excerpt: string; [key: string]: unknown };
type ReviewData = { documentType: string; reviewer: string; facts: Fact[] };
type FactError = { index: number; message: string };
type Doc = { docId: string; name: string; status: 'pending' | 'review' | 'ready' | 'failed' | 'discarded'; documentType?: string; reviewer?: string };
type Detail = Doc & { pages: string[]; url: string; warnings: string[]; proposal: { documentType?: string; company?: string; facts?: Fact[] }; facts: (Record<string, unknown> & { source: Source })[] };
type Session = { id: string; label: string; company: string; cases: Record<string, string>; date: string };
type Registry = { name: string; status: 'available' | 'unavailable'; url: string; collectedAt: string; admins: string[]; sha256?: string };
type Decision = {
  date: string;
  verdict: 'APTO' | 'PEDIR REVISÃO' | 'BLOQUEAR'; conflicts: string[]; gaps: string[];
  draft: { signer: string; act: string; amountCents: number } | null;
  evidence: Source[]; publicRegistry: Registry;
  timeline: { date: string; type: string; label: string; source?: Source }[];
};
type Audit = { at: string; action: string; name?: string; reviewer?: string; reason?: string };
const types: Record<string, string> = { contrato_social: 'Contrato social', alteracao: 'Alteração societária', procuracao: 'Procuração ou revogação', minuta: 'Minuta' };
const kinds: Record<string, string[]> = { contrato_social: ['appointment'], alteracao: ['appointment'], procuracao: ['proxy', 'revocation'], minuta: ['draft'] };
const fields: Record<string, [string, string, string][]> = {
  appointment: [['effectiveOn', 'Vigente desde', 'date'], ['admins', 'Administradores vigentes (um por linha)', 'list']],
  proxy: [['proxyId', 'Identificador da procuração', 'text'], ['grantor', 'Outorgante', 'text'], ['delegate', 'Outorgado', 'text'], ['effectiveOn', 'Vigente desde', 'date'], ['expiresOn', 'Vigente até', 'date'], ['limitCents', 'Limite (em centavos)', 'number'], ['acts', 'Poderes autorizados (um por linha)', 'list']],
  draft: [['signer', 'Signatário', 'text'], ['act', 'Tipo de ato', 'text'], ['amountCents', 'Valor da minuta (em centavos)', 'number']],
  revocation: [['proxyId', 'Identificador da procuração revogada', 'text'], ['effectiveOn', 'Revogação vigente desde', 'date']],
};
const statusLabel = { pending: 'Processando PDF', review: 'Aguardando revisão', ready: 'Confirmado', failed: 'Extração inconclusiva', discarded: 'Descartado' };
const errorText = (e: unknown) => e instanceof Error ? e.message : 'Não foi possível concluir a operação.';
const money = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });
const pause = (ms: number) => new Promise(r => setTimeout(r, ms));

async function request(route: string, body?: object) {
  const res = await fetch('/api' + route, {
    method: body ? 'POST' : 'GET',
    headers: { 'Content-Type': 'application/json' },
    body: body && JSON.stringify(body),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw Object.assign(new Error(data.error ?? 'Não foi possível completar a operação.'), { status: res.status, factIndex: data.factIndex });
  }
  return res;
}

const json = async <T,>(route: string, body?: object): Promise<T> => (await request(route, body)).json();
function encoded(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',')[1]);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

function RegistryCard({ registry }: { registry?: Registry }) {
  if (!registry) return null;
  return <article className="card product-card">
    <div className="section-label"><Building2 size={15} /> FONTE PÚBLICA</div>
    <h2>Quadro societário (QSA)</h2>
    <p>{registry.status === 'available'
      ? registry.admins.length ? 'Administradores no cadastro: ' + registry.admins.join(', ') : 'A fonte não listou administradores explicitamente.'
      : 'Fonte indisponível ou CNPJ não localizado. Não foi possível fazer o cruzamento.'}</p>
    <a className="text-link" href={registry.url} target="_blank" rel="noreferrer">Abrir BrasilAPI <ArrowUpRight size={14} /></a>
    <small>Consulta: {new Date(registry.collectedAt).toLocaleString('pt-BR')}</small>
  </article>;
}

function Evidence({ source }: { source: Source }) {
  return <div className="source"><div className="source-head"><FileText size={16} /><strong>{source.name}</strong>
    <a href={source.url} target="_blank" rel="noreferrer">Pág. {source.page} <ArrowUpRight size={14} /></a></div>
    <blockquote>“{source.excerpt}”</blockquote><details><summary>Proveniência</summary><dl>
      <dt>ID</dt><dd>{source.docId}</dd><dt>SHA-256</dt><dd>{source.sha256}</dd>
      <dt>Revisor</dt><dd>{source.reviewer}</dd><dt>Coleta</dt><dd>{new Date(source.collectedAt).toLocaleString('pt-BR')}</dd>
    </dl></details></div>;
}

function Review({ detail, company, busy, onClose, onSubmit }: {
  detail: Detail; company: string; busy: boolean; onClose: () => void;
  onSubmit: (data: ReviewData, onFactError: (error: FactError) => void) => void;
}) {
  const [type, setType] = useState(detail.documentType || detail.proposal.documentType || '');
  const [reviewer, setReviewer] = useState(detail.reviewer || sessionStorage.getItem('govlex-reviewer') || '');
  const confirmed = detail.status === 'ready';
  const [facts, setFacts] = useState<Fact[]>(() => confirmed
    ? detail.facts.map(({ source, ...f }) => ({ ...f, page: source.page, excerpt: source.excerpt } as Fact))
    : (detail.proposal.facts ?? []).filter(f => f.kind in fields).map(f => ({ ...f,
      company: String(f.company || detail.proposal.company || company),
      page: Number(f.page) || 1, excerpt: typeof f.excerpt === 'string' ? f.excerpt : '',
    })));
  const [focus, setFocus] = useState(0);
  const selected = facts[focus];
  const page = Math.max(1, Number(selected?.page) || 1);
  const [snippet, setSnippet] = useState('');
  const [factError, setFactError] = useState<FactError>();
  function edit(i: number, key: string, value: unknown) {
    setFacts(current => current.map((f, index) => i === index ? { ...f, [key]: value } : f));
    if (factError?.index === i && (key === 'page' || key === 'excerpt')) setFactError(undefined);
  }
  function fresh(kind: string): Fact { return { kind, company: detail.proposal.company || company, page, excerpt: '', caseId: 'sem-referencia' }; }
  function changeType(next: string) {
    setType(next);
    setFacts(old => old.some(f => kinds[next]?.includes(f.kind))
      ? old.filter(f => kinds[next]?.includes(f.kind)) : next ? [fresh(kinds[next][0])] : []);
    setFocus(0);
    setFactError(undefined);
  }
  return <section className="card review">
    <div className="section-head"><span className="square"><FileText size={18} /></span><div>
      <h2>{confirmed ? 'Fatos confirmados' : 'Revisão da extração'}</h2><p>{detail.name}</p>
    </div><button className="button subtle right" type="button" onClick={onClose}>Fechar</button></div>
    {!confirmed && detail.warnings.map(w => <p className="review-warning" key={w}>{w}</p>)}
    <div className="review-grid">
      <form onSubmit={e => {
        e.preventDefault();
        setFactError(undefined);
        onSubmit({ documentType: type, reviewer, facts }, error => {
          setFactError(error); setFocus(error.index); setSnippet('');
        });
      }}>
        <fieldset disabled={busy || confirmed}>
          <label>Tipo de documento<select value={type} required onChange={e => changeType(e.target.value)}>
            <option value="">Selecione</option>{Object.entries(types).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
          {facts.map((f, i) => <div className={focus === i ? 'review-fact selected' : 'review-fact'} key={i} onFocus={() => { if (focus !== i) setSnippet(''); setFocus(i); }}>
            <div className="section-label">FATO {String(i + 1).padStart(2, '0')}
              {!confirmed && facts.length > 1 && <button type="button" className="button subtle right" onClick={() => { setFacts(list => list.filter((_, index) => index !== i)); setFocus(0); setFactError(undefined); }}>Remover</button>}</div>
            {kinds[type]?.length > 1 && <label>Natureza<select value={f.kind} onChange={e => edit(i, 'kind', e.target.value)}>
              <option value="proxy">Outorga</option><option value="revocation">Revogação</option></select></label>}
            <label>CNPJ representado<input required value={f.company} onChange={e => edit(i, 'company', e.target.value)} /></label>
            {fields[f.kind]?.map(([key, label, input]) => <label key={key}>{label}
              {input === 'list' ? <textarea required rows={2} value={Array.isArray(f[key]) ? f[key].join('\n') : ''} onChange={e => edit(i, key, e.target.value.split('\n'))} />
                : <input required type={input} min={input === 'number' ? 0 : undefined}
                    value={typeof f[key] === 'string' || typeof f[key] === 'number' ? String(f[key]) : ''}
                    onChange={e => edit(i, key, input === 'number' && e.target.value ? Number(e.target.value) : e.target.value)} />}</label>)}
            <label>Página da cláusula<input required type="number" min={1} max={detail.pages.length || 12} value={f.page} onChange={e => { setSnippet(''); edit(i, 'page', Number(e.target.value)); }} /></label>
            <label>Trecho literal<textarea value={f.excerpt} required rows={3} onChange={e => edit(i, 'excerpt', e.target.value)}
              aria-invalid={factError?.index === i || undefined} aria-describedby={factError?.index === i ? 'review-excerpt-error' : undefined} /></label>
            {factError?.index === i && <div className="alert" id="review-excerpt-error" role="alert"><CircleAlert size={15} /> {factError.message}</div>}
          </div>)}
          {!confirmed && type && type !== 'minuta' && <button type="button" className="button subtle" onClick={() => { setFocus(facts.length); setFacts([...facts, fresh(kinds[type][0])]); }}><Plus size={15} /> Adicionar fato</button>}
          {!confirmed && type === 'minuta' && !facts.length && <button type="button" className="button subtle" onClick={() => setFacts([fresh('draft')])}><Plus size={15} /> Adicionar fato</button>}
          <label>Nome do revisor<input required minLength={2} maxLength={100} value={reviewer} onChange={e => setReviewer(e.target.value)} /></label>
          {!confirmed && <button className="button primary" disabled={!facts.length || !detail.pages.length}><Check size={16} /> Confirmar fatos</button>}
        </fieldset>
      </form>
      <div className="review-preview">
        <h3>Fonte · página {page}</h3>
        {selected?.excerpt && <blockquote><mark>{selected.excerpt}</mark></blockquote>}
        <a className="text-link" href={detail.url + '#page=' + page} target="_blank" rel="noreferrer">Abrir página no PDF <ArrowUpRight size={14} /></a>
        <details open><summary>Texto da página</summary>
          <pre onMouseUp={e => {
            const s = window.getSelection();
            if (s?.anchorNode && s.focusNode && e.currentTarget.contains(s.anchorNode) && e.currentTarget.contains(s.focusNode)) setSnippet(s.toString().trim());
          }}>{detail.pages[page - 1] || 'Texto não disponível nesta página.'}</pre>
          {!confirmed && snippet && selected && <button className="button subtle" onClick={() => { edit(focus, 'excerpt', snippet); setSnippet(''); }}>Usar trecho selecionado</button>}
        </details>
      </div>
    </div>
  </section>;
}

export default function Dossier({ onExample }: { onExample: () => void }) {
  const [label, setLabel] = useState('');
  const [company, setCompany] = useState('');
  const [session, setSession] = useState<Session>();
  const [documents, setDocuments] = useState<Doc[]>([]);
  const [detail, setDetail] = useState<Detail>();
  const [discarding, setDiscarding] = useState<Doc>();
  const [discardReason, setDiscardReason] = useState('');
  const [decision, setDecision] = useState<Decision>();
  const [registry, setRegistry] = useState<Registry>();
  const [audit, setAudit] = useState<Audit[]>();
  const [agent, setAgent] = useState('');
  const [caseId, setCase] = useState('');
  const [dateText, setDateText] = useState('');
  const date = parseActDate(dateText);
  const matchesDecision = !!date && decision?.date === date;
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [drag, setDrag] = useState(false);
  const [emitter, setEmitter] = useState(sessionStorage.getItem('govlex-reviewer') || '');
  const pick = useRef<HTMLInputElement>(null);
  const route = (id: string) => '/sessions/' + id;

  async function action(label: string, run: () => Promise<void>) {
    setBusy(label); setError('');
    try { await run(); }
    catch (e) {
      setError(errorText(e));
    } finally { setBusy(''); }
  }
  async function refresh(current: Session, selected: string, on: string | undefined) {
    const path = route(current.id);
    const [s, docs] = await Promise.all([json<Session>(path), json<Doc[]>(path + '/documents')]);
    setSession(s); setDocuments(docs); setAgent(''); setAudit(undefined);
    const chosen = s.cases[selected] ? selected : Object.keys(s.cases)[0] || '';
    setCase(chosen);
    if (chosen && on) {
      const outcome = await json<Decision>(path + '/check', { caseId: chosen, date: on });
      setDecision(outcome); setRegistry(outcome.publicRegistry);
    } else {
      setDecision(undefined);
      setRegistry(await json<Registry>(path + '/registry'));
    }
  }
  useEffect(() => {
    const id = sessionStorage.getItem('govlex-dossier');
    if (id) void action('Recuperando dossiê', async () => {
      try {
        const s = await json<Session>(route(id));
        setDateText(displayDate(s.date));
        await refresh(s, '', s.date);
      } catch (e) {
        if ((e as { status?: number }).status === 404) sessionStorage.removeItem('govlex-dossier');
        throw e;
      }
    });
  }, []);
  function create() {
    return action('Abrindo dossiê', async () => {
      const s = await json<Session>('/sessions', { mode: 'dossier', label, company });
      sessionStorage.setItem('govlex-dossier', s.id);
      setDateText(displayDate(s.date));
      await refresh(s, '', s.date);
    });
  }
  function upload(files: FileList | null) {
    if (!files?.length || !session || busy) return;
    const batch = [...files];
    void action('Recebendo e classificando PDFs', async () => {
      if (batch.some(f => !f.name.toLowerCase().endsWith('.pdf') || f.size > 2 * 1024 * 1024)) throw new Error('Envie somente PDFs de até 2 MB.');
      if (documents.filter(d => d.status !== 'discarded').length + batch.length > 12) throw new Error('O dossiê aceita até 12 PDFs ativos.');
      const path = route(session.id) + '/documents';
      // Sequential upload prevents hitting the API burst limit with a large selection.
      setDetail(undefined);
      try {
        for (const f of batch) await json<Doc>(path, { name: f.name, pdf: await encoded(f) });
        await refresh(session, caseId, date);
        const deadline = Date.now() + 105_000;
        let docs = await json<Doc[]>(path);
        while (docs.some(d => d.status === 'pending') && Date.now() < deadline) {
          await pause(1800);
          docs = await json<Doc[]>(path);
          setDocuments(docs);
        }
      } finally { await refresh(session, caseId, date); }
    });
  }
  function open(doc: Doc) {
    if (!session) return;
    setDiscarding(undefined);
    void action('Carregando fonte', async () => setDetail(await json<Detail>(route(session.id) + '/documents/' + doc.docId)));
  }
  function discard() {
    if (!session || !discarding) return;
    void action('Descartando e reavaliando', async () => {
      await json(route(session.id) + '/documents/' + discarding.docId + '/discard', {
        reason: discardReason, reviewer: emitter,
      });
      sessionStorage.setItem('govlex-reviewer', emitter); setDiscarding(undefined);
      await refresh(session, caseId, date);
    });
  }
  function confirm(data: ReviewData, onFactError: (error: FactError) => void) {
    if (!session || !detail) return;
    void action('Confirmando e reavaliando', async () => {
      const facts = data.facts.map(f => ({
        ...f, caseId: f.caseId || 'sem-referencia',
        ...Object.fromEntries(fields[f.kind].filter(([k, , input]) => input === 'list' && Array.isArray(f[k]))
          .map(([k]) => [k, (f[k] as string[]).map(s => s.trim()).filter(Boolean)])),
      }));
      try {
        await json(route(session.id) + '/documents/' + detail.docId, { ...data, facts });
      } catch (e) {
        const { status, factIndex } = e as { status?: number; factIndex?: number };
        if (status !== 422 || factIndex === undefined || !Number.isInteger(factIndex) || !facts[factIndex]) throw e;
        onFactError({ index: factIndex, message: errorText(e) });
        return;
      }
      sessionStorage.setItem('govlex-reviewer', data.reviewer); setEmitter(data.reviewer); setDetail(undefined);
      await refresh(session, caseId, date);
    });
  }
  function check(selected: string, on: string | undefined) {
    if (!session || !on) return;
    setDecision(undefined);
    void action('Reavaliando poderes', () => refresh(session, selected, on));
  }
  async function report() {
    if (!session || !date || !matchesDecision || busy) return;
    await action('Emitindo laudo', async () => {
      const result = await request(route(session.id) + '/report', { caseId, date, reviewer: emitter });
      const href = URL.createObjectURL(await result.blob());
      const link = document.createElement('a');
      link.href = href; link.download = 'govlex-laudo.pdf'; link.click();
      setTimeout(() => URL.revokeObjectURL(href), 2000);
      setAudit(undefined);
    });
  }
  function reset() {
    sessionStorage.removeItem('govlex-dossier');
    setSession(undefined); setDocuments([]); setDetail(undefined); setDecision(undefined); setRegistry(undefined);
    setAudit(undefined); setDiscarding(undefined); setCase(''); setDateText(''); setLabel(''); setCompany(''); setError('');
  }
  function ask() {
    if (!session || !date || !matchesDecision || busy) return;
    void action('Consultando o assistente', async () => {
      const a = await json<{ text: string; context: Decision }>(route(session.id) + '/agent', { caseId, date });
      setAgent(a.text); setDecision(a.context); setRegistry(a.context.publicRegistry); setAudit(undefined);
    });
  }
  return <div className="product">
    <header className="product-top"><div className="brand"><span className="logo"><Scale size={22} /></span><div><strong>GovLex</strong><small>PODERES</small></div></div>
      <button className="button subtle" onClick={onExample}>Abrir caso de exemplo <ArrowUpRight size={15} /></button></header>
    <main>
      <div className="eyebrow"><span /> GOVERNANÇA DE ASSINATURAS</div>
      <div className="hero"><div><h1>{session ? session.label : 'Verifique quem pode assinar.'}</h1>
        <p>{session ? `Dossiê · CNPJ ${session.company}` : 'Reúna os documentos, confirme as informações e verifique os poderes para o ato.'}</p></div>
        {session && <button className="button subtle" disabled={!!busy} onClick={reset}><ArrowLeft size={15} /> Novo dossiê</button>}</div>
      {error && <div className="alert" role="alert"><CircleAlert size={17} /> {error}</div>}
      {busy && <div className="busy" role="status">{busy}…</div>}
      {!session ? <div className="onboarding"><form className="card product-card create-dossier" onSubmit={e => { e.preventDefault(); void create(); }}>
        <div className="section-head"><span className="square"><Layers3 size={19} /></span><div><h2>Novo dossiê</h2><p>Identifique a empresa representada nesta verificação.</p></div></div>
        <label>Nome do dossiê<input required minLength={2} maxLength={100} placeholder="Ex.: Fornecimento de equipamentos" value={label} onChange={e => setLabel(e.target.value)} /></label>
        <label>CNPJ<input inputMode="numeric" required placeholder="00.000.000/0000-00" value={company} onChange={e => setCompany(e.target.value)} /></label>
        <button className="button primary" disabled={!!busy}>Criar dossiê <ArrowRight size={15} /></button>
        <p className="support">Ambiente de demonstração sem login. Não envie documentos com dados pessoais ou informações sigilosas.</p>
      </form>
      <aside className="card workflow-card" aria-labelledby="workflow-heading">
        <div className="section-label"><ShieldCheck size={15} /> FLUXO DE VERIFICAÇÃO</div>
        <h2 id="workflow-heading">Como funciona</h2>
        <ol>
          <li><span className="workflow-step" aria-hidden="true">01</span><div><strong>Reúna os documentos</strong><p>Anexe a minuta, o contrato social, as alterações e as procurações aplicáveis.</p></div></li>
          <li><span className="workflow-step" aria-hidden="true">02</span><div><strong>Revise os fatos extraídos</strong><p>Confira cada informação no trecho e na página de origem antes de confirmar.</p></div></li>
          <li><span className="workflow-step" aria-hidden="true">03</span><div><strong>Verifique os poderes</strong><p>Consulte o resultado, as evidências e a linha do tempo. Exporte o laudo em PDF.</p></div></li>
        </ol>
      </aside></div> : <>
        <div className="layout">
          <section className="card product-card">
            <div className="section-label"><Layers3 size={15} /> ACERVO DO DOSSIÊ</div>
            <h2>Documentos e revisão</h2>
            <div className={drag ? 'dropzone dragging' : 'dropzone'} onDragOver={e => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
              onDrop={e => { e.preventDefault(); setDrag(false); upload(e.dataTransfer.files); }}>
              <span className="square" aria-hidden="true"><Upload size={20} /></span><div><strong>Arraste seus PDFs aqui</strong><p>Contrato social, alterações, procurações e minutas · até 2 MB cada</p></div>
              <button className="button subtle" disabled={!!busy} onClick={() => pick.current?.click()}>Selecionar PDFs</button>
              <input hidden ref={pick} type="file" multiple accept=".pdf,application/pdf" onChange={e => { upload(e.target.files); e.target.value = ''; }} />
            </div>
            {documents.map(d => <div className="list-row" key={d.docId}><FileText size={17} /><div><strong>{d.name}</strong>
              <p>{d.documentType ? types[d.documentType] + ' · ' : ''}{statusLabel[d.status]}</p></div>
              {['review', 'ready'].includes(d.status) && <button className="button subtle right" disabled={!!busy} onClick={() => open(d)}>{d.status === 'ready' ? 'Ver fatos' : 'Revisar'}</button>}
              {['pending', 'review', 'failed'].includes(d.status) && <button className="button subtle" disabled={!!busy}
                onClick={() => { setDetail(undefined); setDiscardReason(''); setDiscarding(d); }}>Descartar</button>}</div>)}
            {discarding && <form className="report-form" onSubmit={e => { e.preventDefault(); discard(); }}>
              <h3>Descartar {discarding.name}</h3>
              <p>O documento sai da avaliação. O descarte fica na auditoria.</p>
              <label>Motivo<input required minLength={3} maxLength={200} value={discardReason} onChange={e => setDiscardReason(e.target.value)} /></label>
              <label>Nome do responsável<input required minLength={2} maxLength={100} value={emitter} onChange={e => setEmitter(e.target.value)} /></label>
              <div className="change-actions"><button className="button primary" disabled={!!busy}>Confirmar descarte</button>
                <button className="button subtle" type="button" disabled={!!busy} onClick={() => setDiscarding(undefined)}>Cancelar</button></div>
            </form>}
            {!documents.length && <div className="empty-documents"><FileText size={16} aria-hidden="true" /><div><strong>Nenhum documento anexado</strong><p>Após o envio, revise os fatos extraídos para usá-los na verificação.</p></div></div>}
          </section>
          <div className="evidence-col"><RegistryCard registry={registry} />
            <section className="card product-card"><div className="section-label"><History size={15} /> TRILHA DE AUDITORIA</div>
              <button className="button subtle" disabled={!!busy} onClick={() => void action('Consultando auditoria', async () => setAudit(await json(route(session.id) + '/audit')))}>Ver atividades</button>
              {audit?.map((a, i) => <div className="list-row" key={i}><div><strong>{a.action}</strong><p>{a.name ?? ''} {a.reviewer ?? ''} {a.reason ?? ''}</p></div><span>{new Date(a.at).toLocaleString('pt-BR')}</span></div>)}
            </section></div>
        </div>
        {detail && <Review key={detail.docId} detail={detail} company={session.company} busy={!!busy} onClose={() => setDetail(undefined)} onSubmit={confirm} />}
        <section className="card product-card verification"><div className="section-label"><ShieldCheck size={15} /> VERIFICAÇÃO DO ATO</div>
          <form className="controls" onSubmit={e => { e.preventDefault(); check(caseId, date); }}><label>Minuta confirmada<select disabled={!Object.keys(session.cases).length || !!busy || !date} value={caseId} onChange={e => check(e.target.value, date)}>
            {!caseId && <option value="">Confirme uma minuta primeiro</option>}{Object.entries(session.cases).map(([id, title]) => <option key={id} value={id}>{title}</option>)}</select></label>
            <label>Data do ato<ActDateInput disabled={!!busy || !caseId} value={dateText} onChange={setDateText} /></label>
            <button className="button subtle" disabled={!caseId || !!busy || !date}>Reavaliar</button>
          </form>
          {decision && !matchesDecision && <p className="review-warning">Última verificação: {displayDate(decision.date)}. Reavalie para atualizar o resultado.</p>}
          {decision && <div className="layout verify-grid"><div><div className={`outcome badge-${decision.verdict === 'APTO' ? 'good' : decision.verdict === 'BLOQUEAR' ? 'bad' : 'warn'}`}>
            <div className="verdict">{decision.verdict}</div>
            {decision.draft && <p><strong>{decision.draft.signer}</strong> · {decision.draft.act} · {money.format(decision.draft.amountCents / 100)}</p>}
            <ul className="findings">{decision.conflicts.map(c => <li key={c}><b>Conflito</b> {c}</li>)}
              {decision.gaps.map(g => <li key={g}><b>Lacuna</b> {g}</li>)}</ul></div>
            <h3>Linha do tempo dos poderes</h3>
            <ol className="timeline">{decision.timeline.map((t, i) => <li key={i}><time>{displayDate(t.date)}</time><div>{t.label} {t.source && <a href={t.source.url} target="_blank" rel="noreferrer">Pág. {t.source.page}</a>}</div></li>)}</ol>
            <button className="button subtle" onClick={ask} disabled={!!busy || !matchesDecision}><Sparkles size={15} /> Consultar assistente</button>
            {agent && <p className="agent-text">{agent}</p>}
          </div><div><h3>Fontes da decisão</h3>{decision.evidence.map((e, i) => <Evidence key={i} source={e} />)}
            <form className="report-form report-panel" onSubmit={e => { e.preventDefault(); void report(); }}>
              <h3>Laudo de verificação</h3><p>Registra a decisão, as fontes e a identificação do revisor.</p>
              <label>Revisor responsável pelo laudo<input required minLength={2} maxLength={100} value={emitter} onChange={e => setEmitter(e.target.value)} /></label>
              <button className="button primary" disabled={!!busy || !matchesDecision}><ArrowDownToLine size={16} /> Baixar laudo PDF</button>
            </form></div></div>}
        </section>
      </>}
      <footer className="foot"><ShieldCheck size={15} /> Apoio à revisão jurídica. Não substitui parecer nem efetua assinaturas.</footer>
    </main>
  </div>;
}
