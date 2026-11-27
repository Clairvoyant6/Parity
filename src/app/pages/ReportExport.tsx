import { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router';
import { auditPath, useAnalysis } from '../../context/AnalysisContext';
import { api, download, errorText } from '../../services/api';
import type { Explanation, Snapshot } from '../../types/analysis';
import { AuditFrame, formatTime, GroupComparison, Historical, MeasurementSummary, Population, Screening } from '../components/AuditResult';

export function ReportExport() {
  return <AuditFrame title="Audit report">{audit => <Report key={audit.analysis_id} audit={audit} />}</AuditFrame>;
}

function Report({ audit }: { audit: Snapshot }) {
  const { selectAudit } = useAnalysis();
  const navigate = useNavigate();
  const [working, setWorking] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [confirmSource, setConfirmSource] = useState(false);
  const [sourceRemoved, setSourceRemoved] = useState(false);
  const [provider, setProvider] = useState(false);
  const [versions, setVersions] = useState<Explanation[]>([]);
  const [parameters, setParameters] = useSearchParams();
  const requestedVersion = Number(parameters.get('explanation') ?? 1);
  const selectedVersion = Number.isSafeInteger(requestedVersion) && requestedVersion > 0 ? requestedVersion : 1;
  const canEnrich = audit.persistence.saved && audit.snapshot_version === 2;
  const chosen = versions.find(item => item.version === selectedVersion);
  const visibleAudit = audit.snapshot_version === 2 && chosen
    ? { ...audit, results: { ...audit.results, explanation: chosen } } : audit;

  useEffect(() => {
    if (!canEnrich) return;
    const controller = new AbortController();
    api.limits(controller.signal).then(value => setProvider(value.provider_available), () => undefined);
    api.explanations(audit.analysis_id, controller.signal).then(setVersions, problem => {
      if (!controller.signal.aborted) setError(errorText(problem));
    });
    return () => controller.abort();
  }, [audit.analysis_id, canEnrich]);

  function chooseVersion(value: number) {
    setParameters(value === 1 ? {} : { explanation: String(value) }, { replace: true, preventScrollReset: true });
  }

  async function action(name: string, work: () => Promise<void>) {
    setWorking(name); setError(''); setMessage('');
    try { await work(); }
    catch (problem) { setError(errorText(problem)); }
    finally { setWorking(''); }
  }

  async function save(format: 'pdf' | 'json') {
    if (!audit.persistence.saved) {
      const local = { ...audit, exported_at: new Date().toISOString(), persistence: { saved: false, warning: audit.persistence.warning } };
      download(new Blob([JSON.stringify(local, null, 2)], { type: 'application/json' }), `parity-audit-${audit.analysis_id}.json`);
    } else {
      download(await api.report(audit.analysis_id, format, selectedVersion), `parity-audit-${audit.analysis_id}.${format}`);
    }
    setMessage(`${format.toUpperCase()} download started.`);
  }

  return <div className="audit-stack">
    <section className="audit-panel">
      <h2>Export this audit</h2>
      <dl className="audit-facts">
        <div><dt>Audit ID</dt><dd>{audit.analysis_id}</dd></div><div><dt>Audit time</dt><dd>{formatTime(audit.created_at)}</dd></div>
        <div><dt>Save status</dt><dd>{audit.persistence.saved ? 'Saved locally' : 'Completed, unsaved'}</dd></div>
        {audit.snapshot_version === 2 && <div><dt>Input SHA-256</dt><dd>{audit.input_fingerprint}</dd></div>}
      </dl>
      <div className="audit-actions">
        <button className="audit-button" disabled={Boolean(working) || !audit.persistence.saved}
          onClick={() => void action('pdf', () => save('pdf'))}>{working === 'pdf' ? 'Preparing PDF…' : 'Download PDF'}</button>
        <button className="audit-button secondary" disabled={Boolean(working)}
          onClick={() => void action('json', () => save('json'))}>Download JSON</button>
        {audit.persistence.saved && <button className="audit-button secondary" disabled={Boolean(working)}
          onClick={() => void action('copy', async () => {
            const link = new URL(auditPath(audit, 'report'), location.origin);
            if (selectedVersion !== 1) link.searchParams.set('explanation', String(selectedVersion));
            await navigator.clipboard.writeText(link.toString());
            setMessage('Local report link copied.');
          })}>Copy local link</button>}
        {(audit.persistence.recovery_token || audit.persistence.recovery_job_id) && <button className="audit-button secondary" disabled={Boolean(working)}
          onClick={() => void action('retry', async () => {
            const saved = audit.persistence.recovery_job_id
              ? await api.recoverJob(audit.persistence.recovery_job_id)
              : await api.recover(audit.persistence.recovery_token!);
            selectAudit(saved);
            if (saved.persistence.saved) navigate(auditPath(saved, 'report'), { replace: true });
            else setMessage('The audit remains unsaved. Keep the JSON copy.');
          })}>Retry saving</button>}
      </div>
      {canEnrich && (versions.length > 1 || provider) && <div className="audit-actions">
        {versions.length > 1 && <label className="audit-field"><span>Explanation version for this report</span>
          <select value={selectedVersion} onChange={event => chooseVersion(Number(event.target.value))}>
            {versions.map(item => <option key={item.version} value={item.version}>Version {item.version} · {item.provider}</option>)}
          </select></label>}
        {provider && <button className="audit-button secondary" disabled={Boolean(working)}
          onClick={() => void action('explanation', async () => {
            const item = await api.explain(audit.analysis_id);
            setVersions(previous => [item, ...previous]); chooseVersion(item.version);
            setMessage(item.model ? 'Provider follow-up saved.' : 'Provider unavailable. A deterministic explanation was saved.');
          })}>{working === 'explanation' ? 'Generating follow-up…' : 'Generate follow-up'}</button>}
      </div>}
      {message && <p role="status">{message}</p>}
      {error && <p className="audit-alert" role="alert">{error}</p>}
      {audit.persistence.saved && audit.snapshot_version === 2 && !sourceRemoved && <>
        {confirmSource ? <div className="audit-actions">
          <span>Remove any retained CSV and model for this audit?</span>
          <button className="audit-button danger" disabled={Boolean(working)} onClick={() => void action('source', async () => {
            await api.removeSource(audit.analysis_id); setConfirmSource(false); setSourceRemoved(true); setMessage('Scenario source removed.');
          })}>Remove source</button>
          <button className="audit-button secondary" onClick={() => setConfirmSource(false)}>Keep source</button>
        </div> : <button className="audit-link audit-action" onClick={() => setConfirmSource(true)}>Remove temporary scenario source</button>}
      </>}
    </section>
    {visibleAudit.snapshot_version === 1 ? <Historical audit={visibleAudit} /> : <>
      <MeasurementSummary audit={visibleAudit} /><GroupComparison audit={visibleAudit} details /><Population audit={visibleAudit} /><Screening audit={visibleAudit} />
      <section className="audit-panel"><h2>Dataset provenance</h2>
        <p>{visibleAudit.provenance.kind}{visibleAudit.provenance.version ? ` · ${visibleAudit.provenance.version}` : ''}</p>
        {visibleAudit.provenance.cohort && <p>{visibleAudit.provenance.cohort}</p>}
        {visibleAudit.provenance.outcome_meaning && <p>Observed outcome: {visibleAudit.provenance.outcome_meaning}.</p>}
        {visibleAudit.provenance.redistribution && <p>{visibleAudit.provenance.redistribution}</p>}
        {visibleAudit.provenance.source && <a className="audit-link" href={visibleAudit.provenance.source}>Source data repository</a>}
        {visibleAudit.provenance.methodology && <p><a className="audit-link" href={visibleAudit.provenance.methodology}>Published methodology</a></p>}
      </section>
    </>}
  </div>;
}
