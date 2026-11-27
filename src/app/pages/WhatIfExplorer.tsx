import { useEffect, useState, type FormEvent } from 'react';
import { Link } from 'react-router';
import { api, errorText, ParityError } from '../../services/api';
import type { Audit, ScenarioInput, ScenarioOptions, ScenarioResult } from '../../types/analysis';
import { AuditFrame, formatMetric, formatTime, metricNames } from '../components/AuditResult';
import { Field, ValueField } from '../components/AuditFields';

const impactLabels: Record<string, string> = { NO_MATCH: 'No matching rows', UNCHANGED: 'Unchanged', IMPROVED: 'Improved on measured comparisons',
  WORSENED: 'Worsened on measured comparisons', TRADE_OFF: 'Trade-off across metrics', INSUFFICIENT_EVIDENCE: 'Insufficient evidence' };

export function WhatIfExplorer() {
  return <AuditFrame title="What-If scenarios">{audit => audit.snapshot_version === 2 && audit.persistence.saved
    ? <Explorer key={audit.analysis_id} audit={audit} />
    : <section className="audit-panel"><p>What-If requires a saved audit with current metric provenance and its original scenario source.</p>
      <Link className="audit-button" to="/app/upload">Start an audit</Link></section>}</AuditFrame>;
}

function Explorer({ audit }: { audit: Audit }) {
  const [options, setOptions] = useState<ScenarioOptions | null>(null);
  const [sourceError, setSourceError] = useState<ParityError | Error | null>(null);
  const [error, setError] = useState('');
  const [history, setHistory] = useState<ScenarioResult[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [revision, reload] = useState(0);
  const [kind, setKind] = useState<ScenarioInput['kind']>('replace');
  const [column, setColumn] = useState('');
  const [oldValue, setOldValue] = useState<string | null>(null);
  const [missing, setMissing] = useState(false);
  const [newValue, setNewValue] = useState<string | null>(null);
  const [threshold, setThreshold] = useState(audit.configuration.score_threshold?.toString() ?? '');
  const [attachment, setAttachment] = useState<File | null>(null);
  const profile = options?.columns.find(item => item.column === column);
  const match = profile?.values.find(item => item.value === oldValue)?.count ??
    (profile && oldValue !== null && profile.distinct === profile.values.length ? 0 : undefined);
  const canAttach = audit.configuration.mode !== 'baseline' && sourceError instanceof ParityError && sourceError.status === 410;

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setSourceError(null);
    api.scenarioOptions(audit.analysis_id, controller.signal).then(value => {
      setOptions(value); setLoading(false);
    }, problem => {
      if (!controller.signal.aborted) { setSourceError(problem); setOptions(null); setLoading(false); }
    });
    api.scenarios(audit.analysis_id, controller.signal).then(result => setHistory(result.scenarios),
      problem => { if (!controller.signal.aborted) setError(errorText(problem)); });
    return () => controller.abort();
  }, [audit.analysis_id, revision]);

  async function run(event: FormEvent) {
    event.preventDefault(); setError('');
    if (kind === 'replace' && (!column || (!missing && oldValue === null) || !newValue?.trim())) {
      setError('Choose a column, a matching value or missing values, and a replacement.'); return;
    }
    if (kind === 'threshold' && (!threshold.trim() || !Number.isFinite(Number(threshold)))) {
      setError('Enter a finite threshold.'); return;
    }
    setBusy(true);
    try {
      const value = kind === 'threshold' ? { kind, threshold: Number(threshold) }
        : { kind, column, original_value: missing ? null : oldValue, new_value: newValue ?? '' };
      const outcome = await api.scenario(audit.analysis_id, value);
      setHistory(previous => [outcome, ...(previous ?? [])]);
    } catch (problem) { setError(errorText(problem)); }
    finally { setBusy(false); }
  }

  async function reattach() {
    if (!attachment) return;
    setBusy(true); setError('');
    try { await api.reattach(audit.analysis_id, attachment); reload(value => value + 1); }
    catch (problem) { setError(errorText(problem)); }
    finally { setBusy(false); }
  }

  return <div className="audit-stack">
    <section className="audit-panel"><h2>Compare a scenario estimate</h2>
      <p>Scenarios use the saved evaluation rows and reference groups. A sensitive-label edit changes group membership. A fitted-feature edit makes new predictions with the original model.</p>
      {loading && <p role="status">Checking scenario eligibility…</p>}
      {sourceError && <p className="audit-alert" role="alert">{sourceError.message}</p>}
      {canAttach && <div className="audit-actions">
        <Field name="reattach" label="Reattach the original CSV"><input id="reattach" type="file" accept=".csv,text/csv" onChange={e => setAttachment(e.target.files?.[0] ?? null)} /></Field>
        <button className="audit-button" disabled={!attachment || busy} onClick={() => void reattach()}>Reattach CSV</button>
      </div>}
      {sourceError && !canAttach && <Link className="audit-button" to="/app/upload">Run a new audit</Link>}
      {error && <p className="audit-alert" role="alert">{error}</p>}
      {options && <form onSubmit={run}>
        <fieldset className="audit-reset audit-stack" disabled={busy}>
          <div className="audit-grid audit-grid--two">
            <Field name="scenario-kind" label="Scenario type">
              <select id="scenario-kind" value={kind} onChange={e => setKind(e.target.value as ScenarioInput['kind'])}>
                <option value="replace">Replace a value</option>{options.score_threshold !== null && <option value="threshold">Change the score threshold</option>}
              </select>
            </Field>
            {kind === 'threshold' ? <Field name="scenario-threshold" label="New cutoff"
              help={`Original: ${options.score_direction === 'at_or_above' ? '≥' : '≤'} ${options.score_threshold}`}>
              <input id="scenario-threshold" type="number" step="any" value={threshold} onChange={e => setThreshold(e.target.value)} />
            </Field> : <>
              <Field name="scenario-column" label="Column to change">
                <select id="scenario-column" value={column} onChange={e => {
                  setColumn(e.target.value); setOldValue(null); setMissing(false); setNewValue(null);
                }}><option value="">Choose a column</option>{options.columns.map(item =>
                  <option key={item.column} value={item.column}>{item.column} · {item.kind}</option>)}</select>
              </Field>
              {profile && <>
                <div className="audit-stack">
                  <label className="audit-check"><input type="checkbox" checked={missing} onChange={e => setMissing(e.target.checked)} /> Match missing values</label>
                  {!missing && <ValueField name="scenario-old" label="Value to match" value={oldValue} options={profile.values}
                    change={setOldValue} help={match === undefined ? 'Choose from frequent source values or type an exact value.' : `Source profile: ${match} matching rows.`} />}
                  {missing && <small>{profile.missing} missing in the source profile.</small>}
                </div>
                <ValueField name="scenario-new" label="Replacement value" value={newValue} options={profile.values}
                  change={setNewValue} help={`${profile.type}. ${profile.unit}.`} />
              </>}
            </>}
          </div>
          <p>Temporary source expires {formatTime(options.expires_at)}.</p>
          <button className="audit-button" type="submit">{busy ? 'Calculating…' : 'Run scenario'}</button>
        </fieldset>
      </form>}
    </section>
    <section className="audit-panel"><h2>Scenario history</h2>
      {!history && !error && <p role="status">Loading scenarios…</p>}
      {history?.length === 0 && <p>No scenarios saved for this audit.</p>}
      {history?.map((item, index) => <details className="audit-subsection" key={item.scenario_id} open={index === 0 || undefined}>
        <summary>{impactLabels[item.impact] ?? item.impact} · {item.kind} · {formatTime(item.created_at)}</summary>
        <p>{item.rows_matched} rows matched. <strong>{item.rows_changed} rows changed.</strong> {item.evaluation_rows_changed} of {item.evaluation_rows} evaluation rows affected.
          {' '}{item.predictions_changed} evaluation predictions changed.</p>
        <p>Composite heuristic: {item.original_risk_score?.toFixed(1) ?? 'Unavailable'} → {item.modified_risk_score?.toFixed(1) ?? 'Unavailable'}. Change tolerance {item.tolerance}.</p>
        <div className="audit-scroll" role="region" aria-label="Scenario metric changes" tabIndex={0}>
          <table><thead><tr><th scope="col">Measure</th><th scope="col">Original</th><th scope="col">Scenario</th><th scope="col">Change</th><th scope="col">Status</th></tr></thead>
            <tbody>{item.deltas.map(delta => <tr key={delta.metric}><th scope="row">{metricNames[delta.metric]}</th>
              <td>{formatMetric(delta.metric, delta.before)}</td><td>{formatMetric(delta.metric, delta.after)}</td>
              <td>{formatMetric(delta.metric, delta.delta)}</td><td>{delta.status}</td></tr>)}</tbody></table>
        </div>
      </details>)}
    </section>
  </div>;
}
