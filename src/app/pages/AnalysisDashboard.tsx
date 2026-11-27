import { AuditFrame, GroupComparison, Historical, MeasurementSummary, Population, Screening } from '../components/AuditResult';

export function AnalysisDashboard() {
  return <AuditFrame title="Audit overview">{audit => audit.snapshot_version === 1 ? <Historical audit={audit} /> :
    <div className="audit-stack">
      <MeasurementSummary audit={audit} /><GroupComparison key={audit.analysis_id} audit={audit} />
      <Population audit={audit} /><Screening audit={audit} />
      <section className="audit-panel"><h2>Interpretation and limits</h2><ul className="audit-list">{audit.results.warnings.map(text => <li key={text}>{text}</li>)}</ul></section>
    </div>}
  </AuditFrame>;
}
