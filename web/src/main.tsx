import { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  ArrowDownToLine, ArrowRight, ArrowUpRight, BookOpen, Building2, Check, ChevronDown,
  CircleAlert, FileSignature, FileText, History, Layers3, LoaderCircle, RotateCcw,
  ScanLine, ShieldCheck, Sparkles, Upload,
} from 'lucide-react';
import './style.css';
import Dossier from './Dossier';
import ActDateInput, { displayDate, parseActDate } from './ActDateInput';

type Role = 'analista' | 'gestor';
type Source = { docId: string; name: string; sha256: string; collectedAt: string; page: number; excerpt: string; url: string };
type Verdict = 'APTO' | 'PEDIR REVISÃO' | 'BLOQUEAR';
type Decision = {
  date: string;
  verdict: Verdict; conflicts: string[]; gaps: string[]; evidence: Source[];
  draft: { signer: string; act: string; amountCents: number } | null;
};
type Session = { id: string; cases: Record<string, string>; date: string };
type DocumentRow = { docId: string; name: string; status: 'pending' | 'ready' | 'failed' };
type Audit = { at: string; action: string; caseId?: string; verdict?: Verdict; name?: string; method?: string };
type Explanation = { text: string; model: string; tool: string; context: Decision };
type Panel = 'Decisão' | 'Documentos' | 'Auditoria';

const money = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });
const meta = {
  APTO: { title: 'Poderes demonstrados', note: 'As fontes sustentam os poderes para este ato, no valor e na data informados.', tone: 'good', Icon: Check },
  'PEDIR REVISÃO': { title: 'Revisão humana necessária', note: 'Confirme os pontos sinalizados antes de encaminhar a minuta.', tone: 'warn', Icon: CircleAlert },
  BLOQUEAR: { title: 'Minuta fora dos poderes', note: 'Os poderes documentados não autorizam o ato nas condições desta minuta.', tone: 'bad', Icon: CircleAlert },
};

async function api<T>(route: string, key: string, role: Role, body?: object): Promise<T> {
  const res = await fetch('/api' + route, {
    method: body ? 'POST' : 'GET',
    headers: { 'Content-Type': 'application/json', 'x-demo-key': key, 'x-demo-role': role },
    body: body && JSON.stringify(body),
  });
  const result = await res.json();
  if (!res.ok) throw Object.assign(new Error(result.error ?? 'Não foi possível completar a operação.'), { status: res.status });
  return result;
}

function base64(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = reject;
    reader.onload = () => resolve(String(reader.result).split(',')[1]);
    reader.readAsDataURL(file);
  });
}

const failure = (error: unknown) => error instanceof Error ? error.message : 'Não foi possível concluir a operação.';

function App({ onBack }: { onBack: () => void }) {
  const [session, setSession] = useState<Session>();
  const [key, setKey] = useState(() => sessionStorage.getItem('govlex-key') ?? '');
  const [locked, setLocked] = useState(false);
  const [role, setRole] = useState<Role>('analista');
  const [caseId, setCaseId] = useState('CT-400');
  const [dateText, setDateText] = useState('05/12/2026');
  const on = parseActDate(dateText);
  const [panel, setPanel] = useState<Panel>('Decisão');
  const [verification, setDecision] = useState<Decision>();
  const decision = verification?.date === on ? verification : undefined;
  const [previous, setPrevious] = useState<Verdict>();
  const [agent, setAgent] = useState<Explanation>();
  const [documents, setDocuments] = useState<DocumentRow[]>([]);
  const [audit, setAudit] = useState<Audit[]>([]);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const file = useRef<HTMLInputElement>(null);

  function route(s: Session) { return '/sessions/' + s.id; }

  async function check(s: Session, id: string, date: string, activeKey = key) {
    const result = await api<Decision>(route(s) + '/check', activeKey, role, { caseId: id, date });
    setDecision(result);
  }

  async function start(activeKey: string) {
    setBusy('Preparando o caso');
    setError('');
    try {
      const s = await api<Session>('/sessions', activeKey, role, {});
      sessionStorage.setItem('govlex-key', activeKey);
      setLocked(false);
      setSession(s);
      setCaseId('CT-400');
      setDateText(displayDate(s.date));
      setPanel('Decisão');
      setDecision(undefined);
      setPrevious(undefined);
      setAgent(undefined);
      setDocuments([]);
      setAudit([]);
      await check(s, 'CT-400', s.date, activeKey);
    } catch (e) {
      setError(failure(e));
      setLocked((e as { status?: number }).status === 401);
    } finally { setBusy(''); }
  }

  useEffect(() => { void start(key); }, []);

  async function changeCase(id: string, date: string | undefined) {
    if (!session || !date) return;
    setCaseId(id);
    setPanel('Decisão');
    setDecision(undefined);
    setAgent(undefined);
    setPrevious(undefined);
    setError('');
    setBusy('Verificando poderes');
    try { await check(session, id, date); }
    catch (e) { setError(failure(e)); }
    finally { setBusy(''); }
  }

  async function show(next: Panel) {
    if (!session) return;
    setPanel(next);
    setError('');
    if (next === 'Decisão') return;
    setBusy('Carregando');
    try {
      if (next === 'Documentos') setDocuments(await api(route(session) + '/documents', key, role));
      else setAudit(await api(route(session) + '/audit', key, role));
    } catch (e) { setError(failure(e)); }
    finally { setBusy(''); }
  }

  async function ask() {
    if (!session || !on) return;
    setBusy('Consultando o assistente');
    setError('');
    setAgent(undefined);
    try {
      const result = await api<Explanation>(route(session) + '/agent', key, role, { caseId, date: on });
      setAgent(result);
      setDecision(result.context);
    } catch (e) { setError(failure(e)); }
    finally { setBusy(''); }
  }

  async function upload(pdf?: File) {
    if (!session || !pdf || !on) return;
    setError('');
    if (pdf.size > 2 * 1024 * 1024) { setError('Envie um PDF de até 2 MB.'); return; }
    setBusy('Processando novo PDF');
    setPrevious(decision?.verdict);
    setAgent(undefined);
    try {
      const added = await api<DocumentRow>(route(session) + '/documents', key, role, { name: pdf.name, pdf: await base64(pdf) });
      const deadline = Date.now() + 90_000;
      let status = added.status;
      while (status === 'pending' && Date.now() < deadline) {
        await new Promise(r => setTimeout(r, 1500));
        const docs = await api<DocumentRow[]>(route(session) + '/documents', key, role);
        status = docs.find(d => d.docId === added.docId)?.status ?? 'pending';
      }
      setPanel('Decisão');
      await check(session, caseId, on);
      if (status !== 'ready') setError('O PDF ainda não produziu evidências verificáveis. Encaminhe para revisão.');
    } catch (e) { setError(failure(e)); }
    finally { setBusy(''); }
  }

  const view = decision ? meta[decision.verdict] : undefined;
  const panels = [{ label: 'Decisão', Icon: ScanLine }, { label: 'Documentos', Icon: Layers3 }, { label: 'Auditoria', Icon: History }] as const;

  return <div className="app">
    <aside className="sidebar">
      <div className="brand"><span className="logo"><ShieldCheck size={23} /></span><div><strong>GovLex<span>.</span></strong><small>PODERES</small></div></div>
      <div className="nav-caption">ESPAÇO DE TRABALHO</div>
      <nav aria-label="Painéis">
        {panels.map(({ label, Icon }) => <button key={label} className={panel === label ? 'active' : ''} aria-current={panel === label ? 'page' : undefined}
          disabled={!session || !!busy} onClick={() => void show(label)}><Icon size={18} />{label}</button>)}
      </nav>
      <button className="button subtle workspace-back" onClick={onBack}>Voltar ao dossiê</button>
      <div className="sidebar-footer"><span className="small-dot" /> SANFRAN iLAB <b>·</b> Equipe GovFlex</div>
    </aside>
    <div className="stage">
      <header className="top"><span><Building2 size={16} /> Aurora Equipamentos Ltda.</span>
        <div className="top-right"><span className="chip simulated"><i /> DADOS SIMULADOS</span>
          <label className="role"><ShieldCheck size={16} /><select aria-label="Perfil simulado" disabled={!!busy} value={role} onChange={e => setRole(e.target.value as Role)}>
            <option value="analista">Analista</option><option value="gestor">Gestor</option>
          </select><ChevronDown size={13} /></label>
        </div>
      </header>
      <main>
        <div className="eyebrow"><span /> GOVERNANÇA DE ASSINATURAS</div>
        <div className="hero"><div><h1>Quem pode assinar isto?</h1><p>Verifique os poderes de representação antes de enviar a minuta.</p></div>
          <button className="button subtle reset" onClick={() => void start(key)} disabled={!session || !!busy}><RotateCcw size={15} /> Reiniciar demo</button>
        </div>
        {error && <div className="alert" role="alert"><CircleAlert size={17} />{error}</div>}
        {locked && <form className="card unlock" onSubmit={e => { e.preventDefault(); void start(key); }}>
          <label htmlFor="access">Chave da demonstração</label><input id="access" type="password" value={key} onChange={e => setKey(e.target.value)} required />
          <button className="button primary" disabled={!!busy}>Acessar <ArrowRight size={16} /></button>
        </form>}
        {!locked && !session && !busy && <button className="button primary" onClick={() => void start(key)}>Tentar novamente</button>}
        {session && <div className="casebar card">
          <span className="case-icon"><FileSignature size={20} /></span>
          <label><span>MINUTA EM ANÁLISE</span><select aria-label="Minuta em análise" value={caseId} disabled={!!busy || !on} onChange={e => void changeCase(e.target.value, on)}>
            {Object.entries(session.cases).map(([id, name]) => <option key={id} value={id}>{id} · {name}</option>)}
          </select></label>
          <label className="case-date"><span>DATA DO ATO</span><ActDateInput value={dateText} disabled={!!busy}
            onChange={setDateText} onCommit={date => { if (verification?.date !== date) void changeCase(caseId, date); }} /></label>
          <div className="case-amount"><span>VALOR DA MINUTA</span><strong>{decision?.draft ? money.format(decision.draft.amountCents / 100) : '—'}</strong></div>
        </div>}
        {busy && <div className="busy" role="status"><LoaderCircle size={16} />{busy}…</div>}
        {session && panel === 'Decisão' && <div className="layout">
          <section className="decision-col">
            {decision && view && <article className={`card outcome ${view.tone}`}>
              <div className="section-label"><span>01</span> RESULTADO DO MOTOR DE REGRAS</div>
              <div className="outcome-head"><div className="outcome-icon"><view.Icon size={26} /></div>
                <div><div className="verdict">{decision.verdict}</div><h2>{view.title}</h2></div>
              </div>
              <p>{view.note}</p>
              {previous && <div className="comparison"><History size={15} /> Antes: <strong>{previous}</strong><ArrowRight size={15} /> Depois: <strong>{decision.verdict}</strong></div>}
              <div className="result-detail"><span>SIGNATÁRIO</span><strong>{decision.draft?.signer ?? 'Não localizado'}</strong></div>
              {(decision.conflicts.length > 0 || decision.gaps.length > 0) && <ul className="findings">
                {decision.conflicts.map((item, i) => <li key={'c' + i}><b>Conflito</b> {item}</li>)}
                {decision.gaps.map((item, i) => <li key={'g' + i}><b>Lacuna</b> {item}</li>)}
              </ul>}
            </article>}
            <article className="card assistant">
              <div className="section-label"><span>02</span> ASSISTENTE DE CONTEXTO</div>
              <div className="section-head"><span className="square"><Sparkles size={18} /></span><div><h2>Explicação com IA</h2><p>A IA consulta o motor e explica o resultado. Ela não decide.</p></div></div>
              {agent && decision ? <><p className="agent-text">{agent.text}</p><small className="agent-model">{agent.model} · {agent.tool}</small></> :
                <button className="button primary" onClick={() => void ask()} disabled={!decision || !!busy}>Consultar assistente <ArrowRight size={15} /></button>}
            </article>
          </section>
          <section className="evidence-col">
            <article className="card evidence">
              <div className="section-label"><span>03</span> FONTES VERIFICÁVEIS</div>
              <div className="section-head"><span className="square"><BookOpen size={18} /></span><div><h2>Cadeia de evidências</h2><p>Abra o PDF na página da cláusula.</p></div></div>
              {decision?.evidence.map((e, i) => <div className="source" key={e.docId + i}>
                <div className="source-head"><FileText size={16} /><strong>{e.name}</strong><a href={e.url} target="_blank" rel="noreferrer" aria-label={`Abrir ${e.name} na página ${e.page}`}>Pág. {e.page} <ArrowUpRight size={14} /></a></div>
                <blockquote>“{e.excerpt}”</blockquote>
                <details><summary>Proveniência</summary><dl><dt>ID</dt><dd>{e.docId}</dd><dt>SHA-256</dt><dd>{e.sha256}</dd><dt>Coleta</dt><dd>{new Date(e.collectedAt).toLocaleString('pt-BR')}</dd></dl></details>
              </div>)}
              {decision && !decision.evidence.length && <p className="empty">Nenhuma fonte aplicável localizada.</p>}
            </article>
            <article className="card change">
              <div className="section-head"><span className="square"><Upload size={18} /></span><div><h2>Teste de mudança</h2><p>Adicione a alteração societária e compare antes/depois.</p></div></div>
              <div className="change-actions">
                <a className="button subtle" href="/alteracao.pdf" download><ArrowDownToLine size={15} /> Baixar PDF simulado</a>
                <button className="button subtle" disabled={role !== 'gestor' || !!busy || !on} onClick={() => file.current?.click()}><Upload size={15} /> Enviar PDF</button>
                <input hidden type="file" accept=".pdf,application/pdf" ref={file} onChange={e => { void upload(e.target.files?.[0]); e.target.value = ''; }} />
              </div>
              <small>{role === 'gestor' ? 'Use apenas documentos sintéticos, até 2 MB.' : 'Altere para o perfil Gestor para incluir documentos.'}</small>
            </article>
          </section>
        </div>}
        {session && panel === 'Documentos' && <section className="card list"><h2>Acervo da sessão</h2>
          {documents.map(d => <div className="list-row" key={d.docId}><FileText size={18} /><strong>{d.name}</strong><span>{({ pending: 'Processando', ready: 'Disponível', failed: 'Extração inconclusiva' })[d.status]}</span></div>)}
        </section>}
        {session && panel === 'Auditoria' && <section className="card list"><h2>Trilha de auditoria</h2>
          {audit.map((a, i) => <div className="list-row" key={a.at + i}><History size={18} /><strong>{a.action} {a.caseId ?? a.name}</strong><span>{(a.verdict ?? a.method) && (a.verdict ?? a.method) + ' · '}{new Date(a.at).toLocaleString('pt-BR')}</span></div>)}
        </section>}
        <footer className="foot"><ShieldCheck size={15} /> Protótipo de apoio à revisão. Não substitui parecer jurídico ou assinatura autorizada.</footer>
      </main>
    </div>
  </div>;
}

function Workspace() {
  const [example, setExample] = useState(false);
  return example ? <App onBack={() => setExample(false)} /> : <Dossier onExample={() => setExample(true)} />;
}

createRoot(document.getElementById('root')!).render(<Workspace />);
