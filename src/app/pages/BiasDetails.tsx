import { AuditFrame, GroupComparison, Historical, Population } from '../components/AuditResult';

export function BiasDetails() {
  return <AuditFrame title="Group details">{audit => audit.snapshot_version === 1 ? <Historical audit={audit} /> :
    <div className="audit-stack">
      <GroupComparison key={audit.analysis_id} audit={audit} details /><Population audit={audit} />
      {audit.results.feature_evidence && <section className="audit-panel"><h2>Feature importance</h2>
        <p>{audit.results.feature_evidence.method}</p>
        <p>Optional SHAP: {audit.results.feature_evidence.shap_status}{audit.results.feature_evidence.shap_evaluated_rows
          ? ` on ${audit.results.feature_evidence.shap_evaluated_rows} evaluation rows` : ''}.</p>
        <div className="audit-scroll" role="region" aria-label="Feature importance values" tabIndex={0}>
          <table><thead><tr><th scope="col">Approved feature</th><th scope="col">Importance</th><th scope="col">Encoded columns</th></tr></thead>
            <tbody>{audit.results.feature_evidence.importance.map(item => {
              const location = audit.results.feature_evidence?.encoded_feature_map[item.feature];
              return <tr key={item.feature}><th scope="row">{item.feature}</th><td>{item.value.toFixed(6)}</td>
                <td>{location ? location.end_exclusive - location.start : 'Unavailable'}</td></tr>;
            })}</tbody></table>
        </div>
      </section>}
      {audit.results.proxy_evidence.length > 0 && <section className="audit-panel"><h2>Proxy screening</h2>
        <p>All approved feature–attribute pairs are shown for the evaluation population. Associations flag pairs for investigation.</p>
        <div className="audit-scroll" role="region" aria-label="Proxy evidence" tabIndex={0}>
          <table><thead><tr><th scope="col">Feature and attribute</th><th scope="col">Method</th><th scope="col">Pairs</th><th scope="col">Result</th></tr></thead>
            <tbody>{audit.results.proxy_evidence.map(item => <tr key={JSON.stringify([item.feature, item.attribute])}>
              <th scope="row">{item.feature} / {item.attribute}</th><td>{item.method}</td><td>{item.n}</td>
              <td>{item.value?.toFixed(3) ?? item.reason}{item.flagged && <strong> · Review association</strong>}
                {item.threshold !== null && <small>Screen: magnitude ≥ {item.threshold}</small>}
                {item.distributions && item.distributions.length > 0 && <details><summary>Group distributions</summary>
                  <ul>{item.distributions.map(group => <li key={group.group}>{group.group}: median {group.median.toPrecision(4)} ({group.count} rows)</li>)}</ul>
                </details>}</td>
            </tr>)}</tbody></table>
        </div>
      </section>}
    </div>}
  </AuditFrame>;
}
