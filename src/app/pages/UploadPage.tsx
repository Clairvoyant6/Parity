import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router';
import { UploadCloud } from 'lucide-react';
import { auditPath, blankConfig, useAnalysis } from '../../context/AnalysisContext';
import { api, errorText, ParityError } from '../../services/api';
import type { AuditConfig, Dataset, Job, Limits, Mode } from '../../types/analysis';
import { ColumnField, Field, PopulationFields, ValueField } from '../components/AuditFields';
import { Navbar } from '../components/Navbar';
import { modes } from './OnboardPage';

const domains = [['general', 'General'], ['hiring', 'Hiring'], ['lending', 'Lending'], ['healthcare', 'Healthcare'],
  ['education', 'Education'], ['criminal_justice', 'Criminal justice']];
const stages: Record<string, string> = { queued: 'Waiting in the local audit queue', validating: 'Validating the CSV',
  fitting: 'Fitting the baseline', evaluating: 'Calculating metrics', explaining: 'Preparing the explanation',
  saving: 'Saving the audit', 'cancel-requested': 'Cancelling at the next safe stage' };

function demoConfig(item: Dataset): AuditConfig {
  return { ...blankConfig(item.suggested_mode, item.domain), outcome_column: item.suggested_target_column,
    sensitive_columns: item.suggested_sensitive_columns, positive_label: item.suggested_positive_label,
    event_name: item.suggested_event_name, event_direction: item.suggested_event_direction,
    score_column: item.suggested_score_column, score_threshold: item.suggested_score_threshold,
    group_bands: item.suggested_group_bands };
}

export function UploadPage() {
  const { draft, setDraft, selectAudit, jobId, setJobId } = useAnalysis();
  const { config, file, preview } = draft;
  const navigate = useNavigate();
  const [limits, setLimits] = useState<Limits | null>(null);
  const [datasets, setDatasets] = useState<Dataset[] | null>(null);
  const [catalogError, setCatalogError] = useState('');
  const [catalogRevision, reloadCatalog] = useState(0);
  const [previewing, setPreviewing] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [job, setJob] = useState<Job | null>(null);
  const [pollRevision, retryStatus] = useState(0);
  const [review, setReview] = useState(false);
  const [scoreText, setScoreText] = useState(config.score_threshold?.toString() ?? '');
  const [usesScore, setUsesScore] = useState(config.score_column !== null);
  const [bands, setBands] = useState<Record<string, string>>(
    Object.fromEntries(Object.entries(config.group_bands).map(([name, values]) => [name, values.join(', ')])),
  );
  const previewRequest = useRef<AbortController | null>(null);
  const submitKey = useRef<string | null>(null);
  const mounted = useRef(true);
  const errorBox = useRef<HTMLParagraphElement>(null);
  const busy = submitting || Boolean(jobId);

  useEffect(() => {
    mounted.current = true;
    if (location.hash === '#demo-datasets') requestAnimationFrame(() => document.getElementById('demo-datasets')?.scrollIntoView());
    return () => { mounted.current = false; previewRequest.current?.abort(); };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setCatalogError('');
    api.limits(controller.signal).then(setLimits, () => undefined);
    api.datasets(controller.signal).then(({ datasets: items }) => setDatasets(items), problem => {
      if (!controller.signal.aborted) setCatalogError(errorText(problem));
    });
    return () => controller.abort();
  }, [catalogRevision]);

  useEffect(() => {
    if (!jobId) return;
    const controller = new AbortController();
    let timer = 0;
    async function poll(id: string) {
      try {
        const value = await api.job(id, controller.signal);
        if (controller.signal.aborted) return;
        setJob(value);
        if (value.state === 'succeeded' && value.analysis_id) {
          const snapshot = await api.audit(value.analysis_id, controller.signal);
          if (controller.signal.aborted) return;
          setJobId(null);
          selectAudit(snapshot);
          navigate(auditPath(snapshot));
        } else if (value.state === 'completed-unsaved' && value.audit) {
          setJobId(null);
          selectAudit(value.audit);
          navigate(auditPath(value.audit, 'report'));
        } else if (value.state === 'failed' || value.state === 'cancelled') {
          setJobId(null); setReview(false);
          setError(value.error ? errorText(new ParityError(value.error)) : 'Audit cancelled. Your draft is still available.');
          submitKey.current = null;
        } else {
          timer = window.setTimeout(() => void poll(id), 650);
        }
      } catch (problem) {
        if (controller.signal.aborted) return;
        if (problem instanceof ParityError && problem.status === 404) { setJobId(null); setReview(false); }
        setError(errorText(problem));
      }
    }
    void poll(jobId);
    return () => { controller.abort(); window.clearTimeout(timer); };
    // The poll only selects an audit after this job completes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId, pollRevision, navigate, setJobId]);

  function update(patch: Partial<AuditConfig>) {
    submitKey.current = null;
    setDraft(current => ({ ...current, config: { ...current.config, ...patch } }));
  }

  function showError(problem: unknown) {
    setError(errorText(problem));
    if (problem instanceof ParityError && problem.detail.field) {
      setReview(false);
      requestAnimationFrame(() => {
        const field = document.getElementById(problem.detail.field!);
        const region = field?.closest('details');
        if (region) region.open = true;
        field?.scrollIntoView({ block: 'nearest' });
        if (field?.matches('input, select')) {
          field.setAttribute('aria-invalid', 'true');
          field.setAttribute('aria-errormessage', 'upload-error');
          field.focus();
        } else {
          errorBox.current?.focus();
        }
      });
    }
  }

  async function select(source: File | Dataset) {
    previewRequest.current?.abort();
    const controller = new AbortController();
    previewRequest.current = controller;
    const initial = source instanceof File ? blankConfig(config.mode, config.domain) : demoConfig(source);
    setUsesScore(Boolean(initial.score_column));
    setScoreText(initial.score_threshold?.toString() ?? '');
    setBands(Object.fromEntries(Object.entries(initial.group_bands).map(([name, values]) => [name, values.join(', ')])));
    setDraft({ file: source instanceof File ? source : null, preview: null, config: initial });
    setError(''); setReview(false); setPreviewing(true); submitKey.current = null;
    try {
      const selected = source instanceof File ? source : await api.demo(source, controller.signal);
      if (limits && selected.size > limits.upload_bytes) throw new Error('The selected CSV exceeds the upload limit.');
      const data = await api.preview(selected, controller.signal);
      if (!controller.signal.aborted) setDraft({ file: selected, preview: data, config: initial });
    } catch (problem) {
      if (!controller.signal.aborted) showError(problem);
    } finally {
      if (!controller.signal.aborted) setPreviewing(false);
    }
  }

  function clear() {
    previewRequest.current?.abort();
    setPreviewing(false); setReview(false); setError(''); setUsesScore(false); setScoreText(''); setBands({});
    submitKey.current = null;
    setDraft({ file: null, preview: null, config: blankConfig(config.mode, config.domain) });
  }

  const columns = preview?.columns ?? [];
  const features = config.feature_columns ?? [];
  const selectedRoles = [config.outcome_column, config.prediction_column, config.score_column];
  const reserved = [...selectedRoles, config.split_column, config.cluster_column];
  const available = columns.filter(name => !config.sensitive_columns.includes(name) && name !== config.split_column && name !== config.cluster_column);
  const background = Boolean(preview && (preview.shape.rows === null || preview.shape.rows >= 1000 || preview.shape.cols > 35));
  const identifier = (name: string) => preview?.profiles[name].alerts.includes('likely_identifier_or_free_text') ?? false;

  function setRole(field: 'outcome_column' | 'score_column' | 'prediction_column', name: string | null) {
    update({ [field]: name, ...(field === 'outcome_column' ? { positive_label: null } :
      field === 'prediction_column' ? { decision_positive_label: null } : {}),
      feature_columns: config.mode === 'baseline' ? features.filter(value => value !== name) : null });
  }

  function toggleSensitive(name: string) {
    const selected = config.sensitive_columns.includes(name);
    const references = { ...config.reference_groups };
    delete references[name];
    update({ sensitive_columns: selected ? config.sensitive_columns.filter(value => value !== name) : [...config.sensitive_columns, name],
      feature_columns: config.mode === 'baseline' ? features.filter(value => value !== name) : null,
      intersection: config.intersection?.includes(name) ? null : config.intersection, reference_groups: references,
      numeric_group_columns: config.numeric_group_columns.filter(value => value !== name) });
  }

  function checkedConfig(): AuditConfig {
    function fail(field: string, message: string): never { throw new ParityError({ code: 'invalid_draft', field, message }); }
    if (!config.event_name.trim()) fail('event_name', 'Enter what the positive event means.');
    if (config.mode !== 'decisions' && !config.outcome_column) fail('outcome_column', 'Choose an outcome column.');
    if (config.outcome_column && !config.positive_label) fail('positive_label', 'Choose the positive outcome value.');
    if (config.mode === 'decisions') {
      if (usesScore) {
        if (!config.score_column) fail('score_column', 'Choose a score column.');
        if (!scoreText.trim() || !Number.isFinite(Number(scoreText))) fail('score_threshold', 'Enter a finite score cutoff.');
      } else {
        if (!config.prediction_column) fail('prediction_column', 'Choose a decision column.');
        if (!config.decision_positive_label) fail('decision_positive_label', 'Choose the positive decision value.');
      }
    }
    if (!config.sensitive_columns.length) fail('sensitive_columns', 'Choose at least one sensitive attribute.');
    if (config.mode === 'baseline' && !features.length) fail('feature_columns', 'Approve at least one feature.');
    const unreviewed = features.filter(name => identifier(name) && !config.reviewed_features.includes(name));
    if (unreviewed.length) fail('feature_columns', `Approve or ignore flagged features: ${unreviewed.join(', ')}.`);
    if (config.split_strategy !== 'stratified' && !config.split_column) fail('split_column', 'Choose a split column.');
    if (!config.screening.source.trim()) fail('screening-source', 'Enter a source for the screening settings.');
    const boundaries: Record<string, number[]> = {};
    for (const name of config.sensitive_columns) {
      if (!bands[name]?.trim()) continue;
      const raw = bands[name].split(',').map(value => value.trim());
      const values = raw.map(Number);
      if (values.some((value, index) => !raw[index] || !Number.isFinite(value) || (index > 0 && value <= values[index - 1])))
        fail('population-settings', `Enter increasing numeric band boundaries for ${name}.`);
      boundaries[name] = values;
    }
    return { ...config, group_bands: boundaries, score_threshold: usesScore ? Number(scoreText) : null };
  }

  function prepare(event: FormEvent) {
    event.preventDefault();
    setError('');
    try {
      const checked = checkedConfig();
      setDraft(current => ({ ...current, config: checked }));
      setReview(true);
      requestAnimationFrame(() => document.getElementById('review-title')?.focus());
    } catch (problem) { showError(problem); }
  }

  async function run() {
    if (!file || busy) return;
    setSubmitting(true); setError('');
    try {
      const checked = checkedConfig();
      if (background) {
        submitKey.current ??= crypto.randomUUID();
        const value = await api.enqueue(file, checked, submitKey.current);
        setJob(value); setJobId(value.job_id);
      } else {
        const snapshot = await api.analyze(file, checked);
        selectAudit(snapshot);
        if (mounted.current) navigate(auditPath(snapshot));
      }
    } catch (problem) { showError(problem); }
    finally { setSubmitting(false); }
  }

  async function cancel() {
    if (!jobId) return;
    try { setJob(await api.cancel(jobId)); retryStatus(value => value + 1); }
    catch (problem) { showError(problem); }
  }

  return <>
    <Navbar variant="app" />
    <main className="audit-shell" id="main-content">
      <header className="audit-header"><h1>Set up an audit</h1>
        <p>Upload a CSV, assign its roles, then review the configuration.</p></header>
      <div className="audit-status" aria-live="polite">
        {previewing && 'Reading CSV preview…'}
        {preview && !previewing && `Preview ready. ${columns.length} columns, ${preview.shape.rows ?? 'more than ' + preview.profiled_rows} rows.`}
        {busy && <p>{jobId ? stages[job?.stage ?? 'queued'] ?? 'Checking the saved job…' : 'Running the audit…'}</p>}
      </div>
      {error && <p id="upload-error" className="audit-alert" ref={errorBox} role="alert" tabIndex={-1}>{error}</p>}
      {jobId && <div className="audit-actions">
        <button className="audit-button secondary" onClick={() => void cancel()} disabled={job?.state === 'cancel-requested'}>Cancel audit</button>
        {error && <button className="audit-button secondary" onClick={() => { setError(''); retryStatus(value => value + 1); }}>Retry status</button>}
        <Link className="audit-link" to="/app/history">Recent audits</Link>
      </div>}

      {!review && <section className="audit-panel">
        <h2>CSV source</h2>
        <div className="audit-drop" onDragOver={e => e.preventDefault()}
          onDrop={e => { e.preventDefault(); const dropped = e.dataTransfer.files[0]; if (!busy && dropped) void select(dropped); }}>
          <UploadCloud size={28} aria-hidden="true" />
          <div className="audit-field"><label htmlFor="file">Choose a CSV file</label>
            <input id="file" type="file" accept=".csv,text/csv" aria-describedby="csv-limit" disabled={busy}
              onChange={e => { const upload = e.target.files?.[0]; if (upload) void select(upload); e.currentTarget.value = ''; }} />
            <small id="csv-limit">{limits ? `UTF-8 CSV up to ${(limits.upload_bytes / 1048576).toLocaleString()} MiB. Drag and drop is supported.`
              : 'UTF-8 CSV. The backend checks the upload size and structure.'}</small></div>
        </div>
        {(file || previewing) && <div className="audit-actions">{file && <strong className="audit-break">{file.name}</strong>}
          <button className="audit-button secondary" disabled={busy} onClick={clear}>Clear file</button></div>}
      </section>}

      {!review && preview && !previewing && <form onSubmit={prepare}>
        <fieldset className="audit-stack audit-reset" disabled={busy}>
          <section className="audit-panel">
            <h2>Audit method and event</h2>
            <div className="audit-grid audit-grid--two">
              <Field name="mode" label="Audit mode"><select id="mode" value={config.mode} onChange={e => {
                setUsesScore(false); setScoreText(''); setBands({}); update(blankConfig(e.target.value as Mode, config.domain));
              }}>{modes.map(mode => <option key={mode.id} value={mode.id}>{mode.name}</option>)}</select></Field>
              <Field name="domain" label="Domain"><select id="domain" value={config.domain} onChange={e => update({ domain: e.target.value })}>
                {domains.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></Field>
              <Field name="event_name" label="What does the positive event mean?"><input id="event_name" maxLength={200}
                value={config.event_name} onChange={e => update({ event_name: e.target.value })} placeholder="Referred for manual review" /></Field>
              <Field name="event_direction" label="Meaning for the person">
                <select id="event_direction" value={config.event_direction} onChange={e => update({ event_direction: e.target.value as AuditConfig['event_direction'] })}>
                  <option value="neutral">Context-dependent or neutral</option><option value="favorable">Favorable</option><option value="adverse">Adverse</option>
                </select>
              </Field>
              <ColumnField name="outcome_column" label={config.mode === 'baseline' ? 'Target column' : 'Observed outcome'}
                columns={available.filter(name => name !== config.prediction_column && name !== config.score_column)}
                value={config.outcome_column} change={name => setRole('outcome_column', name)} optional={config.mode === 'decisions'} />
              {config.outcome_column && <ValueField name="positive_label" label={`Positive value in ${config.outcome_column}`}
                value={config.positive_label} options={preview.profiles[config.outcome_column].values} change={positive_label => update({ positive_label })} />}
              {config.mode === 'decisions' && <>
                <Field name="decision-kind" label="Supplied data">
                  <select id="decision-kind" value={usesScore ? 'score' : 'decision'} onChange={e => {
                    setUsesScore(e.target.value === 'score'); setScoreText('');
                    update({ score_column: null, prediction_column: null, score_threshold: null, decision_positive_label: null });
                  }}><option value="decision">Binary decision</option><option value="score">Numeric score</option></select>
                </Field>
                <ColumnField name={usesScore ? 'score_column' : 'prediction_column'} label={usesScore ? 'Score column' : 'Decision column'}
                  columns={available.filter(name => name !== config.outcome_column)} value={usesScore ? config.score_column : config.prediction_column}
                  change={name => setRole(usesScore ? 'score_column' : 'prediction_column', name)} />
                {usesScore ? <>
                  <Field name="score_threshold" label="Score cutoff"><input id="score_threshold" type="number" step="any" value={scoreText}
                    onChange={e => { submitKey.current = null; setScoreText(e.target.value); }} /></Field>
                  <Field name="score_direction" label="Select as positive when the score is">
                    <select id="score_direction" value={config.score_direction}
                      onChange={e => update({ score_direction: e.target.value as AuditConfig['score_direction'] })}>
                      <option value="at_or_above">At or above the cutoff</option><option value="at_or_below">At or below the cutoff</option>
                    </select></Field>
                </> : config.prediction_column && <ValueField name="decision_positive_label" label={`Positive value in ${config.prediction_column}`}
                  value={config.decision_positive_label} options={preview.profiles[config.prediction_column].values}
                  change={decision_positive_label => update({ decision_positive_label })} />}
              </>}
            </div>
          </section>

          <section className="audit-panel" aria-labelledby="sensitive_columns">
            <h2 id="sensitive_columns">Sensitive attributes</h2>
            <div className="audit-checks">{columns.filter(name => !selectedRoles.includes(name)).map(name => <label key={name} className="audit-check">
              <input type="checkbox" checked={config.sensitive_columns.includes(name)}
                disabled={!config.sensitive_columns.includes(name) && config.sensitive_columns.length >= 8}
                onChange={() => toggleSensitive(name)} /> {name}</label>)}</div>
          </section>

          {config.mode === 'baseline' && <section className="audit-panel" aria-labelledby="feature_columns">
            <h2 id="feature_columns">Feature roles</h2><p>Only columns assigned as Feature enter the fit and proxy inspection.</p>
            <div className="audit-role-list">{columns.map(name => {
              const role = config.outcome_column === name ? 'target' : config.sensitive_columns.includes(name) ? 'sensitive' :
                features.includes(name) ? 'feature' : 'ignore';
              return <div className="audit-role" key={name}>
                <label><span>{name}{preview.profiles[name].alerts.map(alert => <small key={alert}>{alert === 'likely_identifier_or_free_text'
                  ? 'Likely identifier or unique text' : 'Possible post-outcome field'}</small>)}</span>
                  <select aria-label={`Role for ${name}`} value={role} disabled={reserved.includes(name) || role === 'sensitive'}
                    onChange={e => update({ feature_columns: e.target.value === 'feature' ? [...features, name] : features.filter(value => value !== name),
                      reviewed_features: config.reviewed_features.filter(value => value !== name) })}>
                    {role === 'target' ? <option value="target">Target</option> : role === 'sensitive' ? <option value="sensitive">Sensitive</option>
                      : <><option value="ignore">Ignore</option><option value="feature">Feature</option></>}
                  </select>
                </label>
                {role === 'feature' && identifier(name) && <label className="audit-check"><input type="checkbox"
                  checked={config.reviewed_features.includes(name)} onChange={e => update({ reviewed_features: e.target.checked
                    ? [...config.reviewed_features, name] : config.reviewed_features.filter(value => value !== name) })} />
                  I reviewed and approve {name}</label>}
              </div>;
            })}</div>
          </section>}

          <PopulationFields config={config} preview={preview} bandText={bands} update={update}
            setBand={(name, value) => { submitKey.current = null; setBands(old => ({ ...old, [name]: value })); }} />
          <section className="audit-panel"><h2>Source retention</h2>
            <label className="audit-check"><input type="checkbox" checked={config.retain_source} disabled={limits?.source_hours === 0}
              onChange={e => update({ retain_source: e.target.checked })} /> Keep the source and any fitted model for What-If scenarios
              {limits ? ` for up to ${limits.source_hours} hours` : ''}.</label>
            <p>Saved audits keep aggregate results by default.</p></section>
          <details className="audit-panel"><summary>CSV preview</summary>
            <div className="audit-scroll" role="region" aria-label="Preview rows" tabIndex={0}>
              <table><thead><tr>{columns.map(name => <th key={name} scope="col">{name}</th>)}</tr></thead>
                <tbody>{preview.preview.map((row, index) => <tr key={index}>{columns.map(name => <td key={name}>{row[name] ?? '—'}</td>)}</tr>)}</tbody></table>
            </div></details>
          <button className="audit-button" type="submit">Review audit</button>
        </fieldset>
      </form>}

      {review && preview && file && <section className="audit-panel">
        <h2 id="review-title" tabIndex={-1}>Review audit</h2>
        <dl className="audit-facts">
          <div><dt>Dataset</dt><dd>{file.name}</dd></div>
          <div><dt>Method</dt><dd>{modes.find(mode => mode.id === config.mode)?.name}</dd></div>
          <div><dt>Event</dt><dd>{config.event_name} ({config.event_direction})</dd></div>
          <div><dt>Observed outcome</dt><dd>{config.outcome_column ? `${config.outcome_column} = ${config.positive_label}` : 'Unavailable'}</dd></div>
          {config.prediction_column && <div><dt>Decision</dt><dd>{config.prediction_column} = {config.decision_positive_label}</dd></div>}
          {config.score_column && <div><dt>Score cutoff</dt><dd>{config.score_column} {config.score_direction === 'at_or_above' ? '≥' : '≤'} {scoreText}</dd></div>}
          <div><dt>Sensitive attributes</dt><dd>{config.sensitive_columns.join(', ')}</dd></div>
          <div><dt>Included model features</dt><dd>{features.join(', ') || 'None'}</dd></div>
          <div><dt>Unused columns</dt><dd>{columns.filter(name => !reserved.includes(name) && !features.includes(name) && !config.sensitive_columns.includes(name)).join(', ') || 'None'}</dd></div>
          <div><dt>Input size</dt><dd>{preview.shape.rows ?? `More than ${preview.profiled_rows}`} rows × {columns.length} columns</dd></div>
          <div><dt>Execution</dt><dd>{background ? 'Background job' : 'Short local audit'}</dd></div>
        </dl>
        <div className="audit-actions"><button className="audit-button secondary" disabled={busy} onClick={() => setReview(false)}>Back to configuration</button>
          <button className="audit-button" disabled={busy} onClick={() => void run()}>{busy ? 'Audit running' : 'Run audit'}</button></div>
      </section>}

      {!review && <section className="audit-panel" id="demo-datasets"><h2>Demo datasets</h2>
        {!datasets && !catalogError && <p role="status">Loading local examples…</p>}
        {catalogError && <p className="audit-alert" role="alert">{catalogError} <button className="audit-link" onClick={() => reloadCatalog(value => value + 1)}>Retry catalog</button></p>}
        {datasets?.length === 0 && <p>No demo files are available.</p>}
        <div className="audit-grid audit-grid--three">{datasets?.map(dataset => <article className="audit-demo" key={dataset.dataset_id}>
          <h3>{dataset.name}</h3><p>{dataset.description}</p><small>{dataset.metadata.row_count?.toLocaleString()} rows. {dataset.metadata.redistribution}</small>
          <div className="audit-actions"><button className="audit-button secondary" disabled={busy} onClick={() => void select(dataset)}>Use {dataset.name}</button>
            <a className="audit-link" href={dataset.download_url} download={dataset.filename}>Download CSV</a></div>
        </article>)}</div>
      </section>}
    </main>
  </>;
}
