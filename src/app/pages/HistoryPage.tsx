import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { useAnalysis } from '../../context/AnalysisContext';
import { api, errorText } from '../../services/api';
import type { HistoryItem } from '../../types/analysis';
import { formatTime, modeNames } from '../components/AuditResult';
import { Navbar } from '../components/Navbar';

export function HistoryPage() {
  const { audit, selectedId, selectAudit, jobId } = useAnalysis();
  const [items, setItems] = useState<HistoryItem[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [revision, refresh] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const [confirmation, setConfirmation] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api.history(controller.signal).then(result => {
      setItems(result.analyses); setCursor(result.next_cursor); setError(''); setLoading(false);
    }, problem => {
      if (!controller.signal.aborted) { setError(errorText(problem)); setLoading(false); }
    });
    return () => controller.abort();
  }, [revision]);

  async function advance() {
    if (!cursor || loading) return;
    setLoading(true); setError('');
    try {
      const result = await api.history(undefined, cursor);
      setItems(old => [...old, ...result.analyses]); setCursor(result.next_cursor);
    } catch (problem) { setError(errorText(problem)); }
    finally { setLoading(false); }
  }

  async function remove(id: string) {
    setDeleting(true); setError('');
    try {
      await api.remove(id);
      if (audit?.analysis_id === id || selectedId === id) selectAudit(null);
      setStatus('Audit deleted.'); setConfirmation(null); refresh(value => value + 1);
    } catch (problem) { setError(errorText(problem)); }
    finally { setDeleting(false); }
  }

  return <>
    <Navbar variant="app" />
    <main className="audit-shell" id="main-content">
      <header className="audit-header"><h1>Recent audits</h1><p>Reopen a local audit by its saved ID.</p></header>
      {jobId && <p><Link className="audit-link" to="/app/upload">Check audit status</Link></p>}
      {error && <p className="audit-alert" role="alert">{error} <button className="audit-link" onClick={() => refresh(value => value + 1)}>Reload history</button></p>}
      {status && <p role="status">{status}</p>}
      {loading && <p role="status">Loading saved audits…</p>}
      {!loading && items.length === 0 && !error && <section className="audit-panel"><p>No audits saved yet.</p>
        <Link className="audit-button" to="/app/onboard">Start an audit</Link></section>}
      {items.length > 0 && <section className="audit-panel">
        <ul className="audit-history">{items.map(item => <li key={item.analysis_id}>
          <div><strong>{item.filename}</strong><small>{item.event_name ?? 'Historical audit'} · {item.mode ? modeNames[item.mode] : 'Original metrics'} · {formatTime(item.created_at)}</small>
            <small>{item.analysis_id}</small></div>
          <div className="audit-actions"><Link className="audit-button secondary" to={`/app/analyses/${item.analysis_id}`}>Open audit</Link>
            <Link className="audit-link" to={`/app/analyses/${item.analysis_id}/report`}>Report</Link>
            {confirmation === item.analysis_id ? <>
              <button className="audit-button danger" disabled={deleting} onClick={() => void remove(item.analysis_id)}>Confirm delete</button>
              <button className="audit-link" disabled={deleting} onClick={() => setConfirmation(null)}>Keep audit</button>
            </> : <button className="audit-link" aria-label={`Delete ${item.filename}`} onClick={() => setConfirmation(item.analysis_id)}>Delete</button>}
          </div>
        </li>)}</ul>
        {cursor && <button className="audit-button secondary" disabled={loading} onClick={() => void advance()}>Load older audits</button>}
      </section>}
    </main>
  </>;
}
