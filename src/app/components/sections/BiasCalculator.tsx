import { useState } from 'react';

export function BiasCalculator() {
  const [selected, setSelected] = useState(4);
  const first = 8 / 20;
  const second = selected / 20;
  return <section className="audit-panel audit-action" aria-labelledby="calculator-title">
    <h3 id="calculator-title">Try the selection comparison</h3>
    <p>Illustrative arithmetic. Adjust Group B’s event count in the hypothetical 20-row group.</p>
    <div className="audit-field"><label htmlFor="group-b-count">Events in Group B: {selected} of 20</label>
      <input id="group-b-count" type="range" min={0} max={20} value={selected} onChange={event => setSelected(Number(event.target.value))} />
    </div>
    <dl className="audit-facts"><div><dt>Group A rate</dt><dd>40%</dd></div>
      <div><dt>Group B rate</dt><dd>{selected * 5}%</dd></div>
      <div><dt>Selection gap</dt><dd>{(100 * Math.abs(first - second)).toFixed(0)} pp</dd></div>
      <div><dt>Between-groups ratio</dt><dd>{(Math.min(first, second) / Math.max(first, second)).toFixed(2)}</dd></div>
    </dl>
  </section>;
}
