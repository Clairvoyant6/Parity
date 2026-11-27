import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Link } from 'react-router';
import { auditPath, useAudit } from '../../context/AnalysisContext';
import type { Attribute, Audit, Comparison, HistoricalAudit, MetricKey, Rate, RateKey, Snapshot } from '../../types/analysis';
import { Navbar } from './Navbar';

export const metricNames: Record<MetricKey, string> = {
  selection_ratio: 'Between-groups selection ratio', selection_gap: 'Selection-rate gap',
  equalized_odds: 'Equalized-odds gap', precision_gap: 'Predictive-parity gap',
  tpr_gap: 'True-positive-rate gap', fpr_gap: 'False-positive-rate gap',
};

export const modeNames = { outcomes: 'Dataset outcomes', decisions: 'Existing decisions or scores', baseline: 'Trained baseline' };
export const formatPercentage = (value: number | null) => value === null ? 'Unavailable' : `${(value * 100).toFixed(1)}%`;
export const formatMetric = (key: MetricKey, value: number | null) =>
  value === null ? 'Unavailable' : key === 'selection_ratio' ? value.toFixed(3) : `${(value * 100).toFixed(1)} pp`;
export const formatTime = (value: string | null) => value && Number.isFinite(Date.parse(value)) ? new Date(value).toLocaleString() : 'Unavailable';

function groupName(name: string, attribute: Attribute) {
  if (attribute.columns.length < 2) return name;
  try {
    const parts: unknown = JSON.parse(name);
    if (Array.isArray(parts)) return parts.join(' × ');
  } catch { /* Historical labels are preserved as supplied. */ }
  return name;
}

export function AuditFrame({ title, children, showNav = true }: {
  title: string; children: (audit: Snapshot) => ReactNode; showNav?: boolean;
}) {
  const { audit, loading, error } = useAudit();
  return <>
    <Navbar variant="app" />
    <main className="audit-shell" id="main-content">
      <header className="audit-header">
        <h1>{title}</h1>
        {audit && <p className="audit-break">{audit.filename} · {audit.configuration ? modeNames[audit.configuration.mode] : 'Historical audit'}</p>}
      </header>
      {loading && <p role="status">Opening the saved audit…</p>}
      {error && <p className="audit-alert" role="alert">{error}</p>}
      {!audit && !loading && <section className="audit-panel">
        {!error && <p>Open a saved audit or upload a CSV to get started.</p>}
        <div className="audit-actions"><Link className="audit-button" to="/app/onboard">Start an audit</Link>
          <Link className="audit-button secondary" to="/app/history">Recent audits</Link></div>
      </section>}
      {audit && <>
        {!audit.persistence.saved && <p className="audit-alert" role="status">{audit.persistence.warning} Download JSON or retry saving on the report page.</p>}
        {showNav && <nav className="audit-tabs" aria-label="Audit views">
          <Link to={auditPath(audit)}>Overview</Link><Link to={auditPath(audit, 'details')}>Group details</Link>
          <Link to={auditPath(audit, 'whatif')}>What-If</Link><Link to={auditPath(audit, 'report')}>Report</Link>
        </nav>}
        {children(audit)}
      </>}
    </main>
  </>;
}

export function Historical({ audit }: { audit: HistoricalAudit }) {
  return <section className="audit-panel">
    <h2>Original results</h2><p>{audit.legacy_note}</p>{audit.explanation && <p>{audit.explanation}</p>}
    <div className="audit-scroll" role="region" tabIndex={0} aria-label="Historical audit values">
      <pre>{JSON.stringify(audit.results, null, 2)}</pre>
    </div>
  </section>;
}

export function ComparisonNote({ metric, attribute, keyName }: { metric: Comparison; attribute: Attribute; keyName: MetricKey }) {
  const pairs = metric.pair?.map(name => groupName(name, attribute));
  const none = metric.unavailable_groups;
  return <div><strong>{formatMetric(keyName, metric.value)}</strong>
    {pairs && <span> · {pairs.join(' vs ')}</span>}
    {metric.reason && <small>{metric.reason}</small>}
    {none.length > 0 && <small>{none.length} group{none.length === 1 ? '' : 's'} unavailable: {none.map(name => groupName(name, attribute)).join(', ')}.</small>}
    {metric.interval && <small>{metric.interval.stable
      ? `95% interval ${formatMetric(keyName, metric.interval.lower)} to ${formatMetric(keyName, metric.interval.upper)}.`
      : `Unstable interval (${metric.interval.undefined} of ${metric.interval.replicates} draws undefined).`}</small>}
  </div>;
}

function GroupRate({ rate }: { rate: Rate }) {
  return <><strong>{rate.numerator} of {rate.denominator}</strong> · {formatPercentage(rate.value)}
    {rate.reason && <small>{rate.reason}</small>}
    {rate.interval && <small>{rate.interval.stable
      ? `95% interval ${formatPercentage(rate.interval.lower)} to ${formatPercentage(rate.interval.upper)}`
      : `Unstable interval (${rate.interval.undefined} undefined draws)`}</small>}
  </>;
}

const columnRates: Array<[RateKey, string]> = [
  ['selection_rate', 'Event'], ['outcome_rate', 'Observed outcome'], ['tpr', 'True positive'],
  ['fpr', 'False positive'], ['precision', 'Precision'],
];

export function GroupComparison({ audit, details = false }: { audit: Audit; details?: boolean }) {
  const [selected, setSelected] = useState(audit.results.summary.selection_gap.attribute ?? audit.results.attributes[0]?.id ?? '');
  const [plot, setPlot] = useState(!details);
  const attr = audit.results.attributes.find(item => item.id === selected) ?? audit.results.attributes[0];
  if (!attr) return null;
  const rows = Object.entries(attr.groups);
  return <section className="audit-panel" aria-labelledby="group-comparison">
    <div className="audit-split">
      <div><h2 id="group-comparison">Compare groups</h2><p>{attr.evaluated_rows.toLocaleString()} evaluation rows · {audit.configuration.event_name}</p></div>
      <label className="audit-field"><span>Attribute or intersection</span>
        <select value={attr.id} onChange={e => setSelected(e.target.value)}>{audit.results.attributes.map(item =>
          <option value={item.id} key={item.id}>{item.label}</option>)}</select></label>
    </div>
    <p>Named reference: <strong>{attr.reference_group === null ? 'Unavailable' : groupName(attr.reference_group, attr)}</strong>.
      The between-groups ratio compares the lowest and highest supported rates.</p>
    <div className="audit-actions" aria-label="Display group comparison">
      <button className="audit-button secondary" aria-pressed={plot} onClick={() => setPlot(true)}>Chart</button>
      <button className="audit-button secondary" aria-pressed={!plot} onClick={() => setPlot(false)}>Exact values</button>
    </div>
    {plot ? <figure className="audit-chart" aria-labelledby="event-chart-title">
      <figcaption id="event-chart-title">{audit.configuration.event_name} rate by {attr.label}</figcaption>
      <ul>{rows.map(([name, group]) => {
        const value = group.rates.selection_rate;
        return <li key={name}><div><strong>{groupName(name, attr)}</strong>
          <span>{value.numerator} of {value.denominator} · {formatPercentage(value.value)}</span></div>
          <div className="audit-track" aria-hidden="true"><span style={{ width: `${100 * (value.value ?? 0)}%` }} /></div>
          {value.reason && <small>{value.reason}</small>}
        </li>;
      })}</ul>
    </figure> : <div className="audit-scroll" role="region" aria-label="Exact group values" tabIndex={0}>
      <table><caption>{attr.label} · group counts and metric denominators</caption>
        <thead><tr><th scope="col">Group</th><th scope="col">Evaluation rows</th>
          {columnRates.map(([key, label]) => <th key={key} scope="col">{label}</th>)}
          <th scope="col">Ratio to reference</th><th scope="col">Confusion counts</th></tr></thead>
        <tbody>{rows.map(([name, group]) => <tr key={name}>
          <th scope="row">{groupName(name, attr)}{group.small_group && <small>Small group</small>}</th><td>{group.count}</td>
          {columnRates.map(([key]) => <td key={key}><GroupRate rate={group.rates[key]} /></td>)}
          <td>{group.reference_ratio.value?.toFixed(3) ?? group.reference_ratio.reason ?? 'Unavailable'}</td>
          <td>{group.confusion && group.matched_truth ? Object.entries(group.confusion)
            .map(([key, value]) => `${key.toUpperCase()} ${value}`).join(' · ') : 'Unavailable'}</td>
        </tr>)}</tbody></table>
    </div>}
    <dl className="audit-facts audit-comparisons">
      {(Object.entries(attr.metrics) as Array<[MetricKey, Comparison]>).map(([key, value]) => <div key={key}>
        <dt>{metricNames[key]}</dt><dd><ComparisonNote keyName={key} metric={value} attribute={attr} /></dd></div>)}
    </dl>
  </section>;
}

export function Population({ audit }: { audit: Audit }) {
  const { population, method, accuracy } = audit.results;
  return <section className="audit-panel">
    <h2>Evaluation population</h2>
    <dl className="audit-facts">
      <div><dt>Predictor</dt><dd>{method.prediction_source}</dd></div>
      <div><dt>Evaluation strategy</dt><dd>{method.evaluation}{method.seed === null ? '' : ` · seed ${method.seed}`}</dd></div>
      <div><dt>Input rows</dt><dd>{population.input_rows.toLocaleString()}</dd></div>
      <div><dt>Retained rows</dt><dd>{population.retained_rows.toLocaleString()}</dd></div>
      {population.training_rows > 0 && <div><dt>Training rows</dt><dd>{population.training_rows.toLocaleString()}</dd></div>}
      <div><dt>Evaluation rows</dt><dd>{population.evaluation_rows.toLocaleString()}</dd></div>
      <div><dt>Evidence with observed outcomes</dt><dd>{population.observed_outcome_rows.toLocaleString()}</dd></div>
      <div><dt>Decision–truth pairs</dt><dd>{population.matched_truth_rows.toLocaleString()}</dd></div>
      {audit.configuration.mode === 'decisions' && <div><dt>Decisions without matched truth</dt><dd>{population.missing_truth_pairs.toLocaleString()}</dd></div>}
      <div><dt>Accuracy</dt><dd>{accuracy.value === null ? accuracy.reason : <GroupRate rate={accuracy} />}</dd></div>
      <div><dt>Missing group policy</dt><dd>{audit.configuration.unknown_groups === 'include' ? 'Explicit unknown group' : 'Exclude row'}</dd></div>
      <div><dt>Minimum support</dt><dd>{audit.configuration.minimum_support} per group</dd></div>
      <div><dt>Excluded rows by reason</dt><dd>{Object.entries(population.exclusions).filter(([, n]) => n)
        .map(([name, n]) => `${name.replaceAll('_', ' ')}: ${n}`).join(' · ') || 'None'}</dd></div>
    </dl>
    <p>{method.intervals.replicates ? `${method.intervals.method}. ${method.intervals.replicates} draws; seed ${method.intervals.seed}. ${method.intervals.limitations}`
      : 'Bootstrap intervals were disabled for this audit.'}</p>
  </section>;
}

export function MeasurementSummary({ audit }: { audit: Audit }) {
  const { summary, attributes } = audit.results;
  const metric = summary.selection_gap;
  const attr = attributes.find(item => item.id === metric.attribute);
  const pair = metric.pair && attr ? metric.pair.map(name => ({ name: groupName(name, attr), rate: attr.groups[name].rates.selection_rate })) : null;
  return <section className="audit-panel audit-hero">
    <div className="audit-split"><div><p className="audit-kicker">Audited event</p><h2>{audit.configuration.event_name}</h2>
      <p>{audit.configuration.event_direction === 'neutral' ? 'Context-dependent event' : `${audit.configuration.event_direction} event`}
        {' · '}{audit.results.population.evaluation_rows.toLocaleString()} evaluation rows</p></div>
      <Explanation audit={audit} />
    </div>
    {pair && attr ? <p className="audit-evidence">
      <strong>{pair[0].rate.numerator} of {pair[0].rate.denominator}</strong> in {pair[0].name} versus{' '}
      <strong>{pair[1].rate.numerator} of {pair[1].rate.denominator}</strong> in {pair[1].name} ({attr.label}).
    </p> : <p>No attribute has a supported selection-rate comparison.</p>}
    <div className="audit-grid audit-grid--four">
      {(Object.entries(summary) as Array<[keyof typeof summary, typeof metric]>).map(([key, item]) => {
        const attribute = attributes.find(value => value.id === item.attribute);
        return <div className="audit-stat" key={key}><span>{metricNames[key]}</span><strong>{formatMetric(key, item.value)}</strong>
          <small>{attribute?.label ?? item.reason}</small></div>;
      })}
    </div>
  </section>;
}

function Explanation({ audit }: { audit: Audit }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const item = audit.results.explanation;
  useEffect(() => {
    const node = dialog.current;
    return () => { if (node?.open) node.close(); };
  }, []);
  if (!item) return null;
  return <>
    <button className="audit-button secondary" ref={opener} onClick={() => dialog.current?.showModal()}>Read explanation</button>
    <dialog className="audit-dialog" ref={dialog} aria-labelledby="explanation-title" onClose={() => opener.current?.focus()}>
      <h2 id="explanation-title">Audit explanation</h2>
      <p>{item.text}</p><p>{item.provider}{item.model ? ` · ${item.model}` : ''} · version {item.version}</p>
      {item.reference_index_version && <p>Method references · index version {item.reference_index_version}</p>}
      <ul>{item.references.map(ref => <li key={ref.id}><a className="audit-link" href={ref.url}>{ref.title}</a> · {ref.section} · {ref.date}</li>)}</ul>
      <form method="dialog"><button className="audit-button" autoFocus>Close explanation</button></form>
    </dialog>
  </>;
}

export function Screening({ audit }: { audit: Audit }) {
  const { screening, risk_heuristic: risk, risk_level: level, bias_risk_score: score } = audit.results;
  return <section className="audit-panel"><h2>Screening settings</h2>
    <div className="audit-scroll" role="region" aria-label="Screening settings and results" tabIndex={0}>
      <table><thead><tr><th scope="col">Measure</th><th scope="col">Observed</th><th scope="col">Screen</th><th scope="col">Result</th><th scope="col">Source and scope</th></tr></thead>
        <tbody>{screening.map(item => <tr key={item.metric}><th scope="row">{metricNames[item.metric]}</th>
          <td>{formatMetric(item.metric, item.value)}</td><td>{item.direction} {formatMetric(item.metric, item.threshold)}</td>
          <td>{item.status === 'unavailable' ? 'Unavailable' : item.status === 'within' ? 'Within setting' : 'Outside setting'}</td>
          <td>{item.source}<small>{audit.results.attributes.find(attribute => attribute.id === item.scope)?.label ?? 'No supported attribute'}. {item.limitation}</small></td>
        </tr>)}</tbody></table>
    </div>
    <details className="audit-subsection"><summary>Composite heuristic v{risk.version}</summary>
      <p>{score === null ? risk.reason : `${score.toFixed(1)} / 100 · ${level?.toLowerCase()}`}. {risk.method}</p>
      <ul>{Object.entries(risk.inputs).map(([key, value]) => <li key={key}>{metricNames[key as MetricKey]}: {formatMetric(key as MetricKey, value)}</li>)}</ul>
    </details>
  </section>;
}
