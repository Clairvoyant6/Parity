import type { ReactNode } from 'react';
import type { AuditConfig, Preview, ScreeningPolicy } from '../../types/analysis';

export function Field({ name, label, help, children }: { name: string; label: string; help?: string; children: ReactNode }) {
  return <div className="audit-field"><label htmlFor={name}>{label}</label>{children}
    {help && <small id={name + '-help'}>{help}</small>}</div>;
}

export function ColumnField({ name, label, value, columns, change, optional }: {
  name: string; label: string; value: string | null; columns: string[]; change: (value: string | null) => void; optional?: boolean;
}) {
  return <Field name={name} label={label}>
    <select id={name} value={value ?? ''} onChange={event => change(event.target.value || null)}>
      <option value="">{optional ? 'None' : 'Choose a column'}</option>
      {columns.map(column => <option key={column}>{column}</option>)}
    </select>
  </Field>;
}

export function ValueField({ name, label, value, change, options, help }: {
  name: string; label: string; value: string | null; change: (value: string | null) => void;
  options: Array<{ value: string; count: number }>; help?: string;
}) {
  return <Field name={name} label={label} help={help ?? (options.length
    ? 'Preview values include ' + options.slice(0, 5).map(item => item.value.slice(0, 32)).join(', ') + '.' : undefined)}>
    <input id={name} list={name + '-values'} maxLength={512} aria-describedby={options.length || help ? name + '-help' : undefined}
      value={value ?? ''} onChange={event => change(event.target.value || null)} />
    <datalist id={name + '-values'}>{options.map(item => <option key={item.value} value={item.value} />)}</datalist>
  </Field>;
}

const screening = [
  ['selection_ratio_min', 'Minimum between-groups selection ratio'],
  ['selection_gap_max', 'Maximum selection gap (fraction)'],
  ['equalized_odds_max', 'Maximum equalized-odds gap (fraction)'],
  ['precision_gap_max', 'Maximum precision gap (fraction)'],
] as const;

export function PopulationFields({ config, preview, bandText, setBand, update }: {
  config: AuditConfig; preview: Preview; bandText: Record<string, string>; setBand: (name: string, value: string) => void;
  update: (patch: Partial<AuditConfig>) => void;
}) {
  const available = preview.columns.filter(name => ![config.outcome_column, config.prediction_column, config.score_column].includes(name));
  const features = config.feature_columns ?? [];
  const numeric = config.sensitive_columns.filter(name => preview.profiles[name].type === 'numeric');
  function changeScreening(key: keyof ScreeningPolicy, value: string) {
    update({ screening: { ...config.screening, [key]: key === 'source' ? value : Number(value) } });
  }
  return <details className="audit-panel" id="population-settings">
    <summary>Population, comparisons and screening settings</summary>
    <div className="audit-grid audit-grid--two audit-action">
      <Field name="unknown_groups" label="Missing group membership">
        <select id="unknown_groups" value={config.unknown_groups} onChange={e => update({ unknown_groups: e.target.value as AuditConfig['unknown_groups'] })}>
          <option value="exclude">Exclude from the audit population</option><option value="include">Include an explicit unknown group</option>
        </select>
      </Field>
      <Field name="minimum_support" label="Minimum rows per group">
        <input id="minimum_support" type="number" min={1} max={10000} value={config.minimum_support} onChange={e => update({ minimum_support: Number(e.target.value) })} />
      </Field>
      <Field name="bootstrap_samples" label="95% bootstrap intervals">
        <select id="bootstrap_samples" value={config.bootstrap_samples} onChange={e => update({ bootstrap_samples: Number(e.target.value) })}>
          <option value={0}>Off</option><option value={200}>200 replicates</option><option value={500}>500 replicates</option>
        </select>
      </Field>
      <ColumnField name="cluster_column" label="Cluster ID for repeated observations (optional)" columns={available}
        value={config.cluster_column} optional change={name => update({ cluster_column: name,
          feature_columns: config.mode === 'baseline' ? features.filter(value => value !== name) : null })} />
      {config.mode === 'baseline' && <>
        <Field name="split_strategy" label="Baseline evaluation strategy">
          <select id="split_strategy" value={config.split_strategy} onChange={e => update({
            split_strategy: e.target.value as AuditConfig['split_strategy'], split_column: null,
          })}>
            <option value="stratified">Seeded stratified 70/30 holdout</option><option value="group">Group holdout by person</option>
            <option value="time">Chronological holdout by time</option>
          </select>
        </Field>
        {config.split_strategy !== 'stratified' && <ColumnField name="split_column" label="Split column" columns={available}
          value={config.split_column} change={name => update({ split_column: name, feature_columns: features.filter(value => value !== name) })} />}
      </>}
      {config.sensitive_columns.length >= 2 && <Field name="intersection" label="Two-attribute intersection (optional)">
        <select id="intersection" value={config.intersection ? JSON.stringify(config.intersection) : ''}
          onChange={e => update({ intersection: e.target.value ? JSON.parse(e.target.value) as [string, string] : null })}>
          <option value="">None</option>{config.sensitive_columns.flatMap((one, index) => config.sensitive_columns.slice(index + 1)
            .map(two => <option key={JSON.stringify([one, two])} value={JSON.stringify([one, two])}>{one} × {two}</option>))}
        </select>
      </Field>}
      {config.sensitive_columns.map((name, index) => <ValueField key={name} name={`reference-${index}`} label={`Reference group for ${name}`}
        help="Optional. Leave blank for the highest supported event rate. Enter a band label when using bands."
        options={preview.profiles[name].values} value={config.reference_groups[name] ?? null} change={value => {
          const references = { ...config.reference_groups };
          if (value) references[name] = value; else delete references[name];
          update({ reference_groups: references });
        }} />)}
      {config.mode === 'baseline' && numeric.map(name => <label className="audit-check" key={'numeric-' + name}>
        <input type="checkbox" checked={config.numeric_group_columns.includes(name)} onChange={e => update({
          numeric_group_columns: e.target.checked ? [...config.numeric_group_columns, name] : config.numeric_group_columns.filter(value => value !== name),
        })} /> Treat {name} as a numeric quantity during proxy screening</label>)}
      {numeric.map((name, index) => <Field key={name} name={`band-${index}`} label={`Numeric bands for ${name} (optional)`}
        help="Enter increasing comma-separated boundaries. For example, 30, 45, 60 creates a first group below 30.">
        <input id={`band-${index}`} value={bandText[name] ?? ''} onChange={e => setBand(name, e.target.value)} />
      </Field>)}
      {screening.map(([key, label]) => <Field key={key} name={key} label={label}>
        <input id={key} type="number" min={0} max={1} step="any" value={config.screening[key]} onChange={e => changeScreening(key, e.target.value)} />
      </Field>)}
      <Field name="screening-source" label="Source of screening settings">
        <input id="screening-source" value={config.screening.source} maxLength={200} onChange={e => changeScreening('source', e.target.value)} />
      </Field>
    </div>
  </details>;
}
