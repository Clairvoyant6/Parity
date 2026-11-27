import {
  createContext, useContext, useEffect, useState, type Dispatch, type ReactNode, type SetStateAction,
} from 'react';
import { useParams } from 'react-router';
import { api, errorText } from '../services/api';
import type { AuditConfig, Mode, Snapshot, Preview } from '../types/analysis';

const KEY = 'parity.analysis.session.v2';
const LEGACY_KEY = 'parity.analysis.session.v1';
const ID = /^[a-zA-Z0-9_-]{1,64}$/;

export function blankConfig(mode: Mode = 'outcomes', domain = 'general'): AuditConfig {
  return {
    version: 1, mode, domain, outcome_column: null, prediction_column: null, score_column: null,
    positive_label: null, decision_positive_label: null, event_name: '', event_direction: 'neutral',
    score_threshold: null, score_direction: 'at_or_above', sensitive_columns: [], feature_columns: null,
    reviewed_features: [], unknown_groups: 'exclude', minimum_support: 1, bootstrap_samples: 200,
    reference_groups: {}, intersection: null, numeric_group_columns: [], group_bands: {}, split_strategy: 'stratified',
    split_column: null, cluster_column: null, retain_source: false,
    screening: { selection_ratio_min: 0.8, selection_gap_max: 0.2, equalized_odds_max: 0.2,
      precision_gap_max: 0.2, source: 'Parity example screening settings' },
  };
}

interface Draft {
  file: File | null;
  config: AuditConfig;
  preview: Preview | null;
}

const emptyDraft: Draft = { file: null, config: blankConfig(), preview: null };

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function validId(value: unknown): value is string {
  return typeof value === 'string' && ID.test(value);
}

function readPersisted() {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(KEY) ?? 'null');
    if (record(value)) {
      const selectedId = validId(value.id) ? value.id : null;
      const jobId = validId(value.jobId) ? value.jobId : null;
      return { selectedId, jobId };
    }
    const legacy: unknown = JSON.parse(sessionStorage.getItem(LEGACY_KEY) ?? 'null');
    if (record(legacy) && record(legacy.analysisResult) && validId(legacy.analysisResult.analysis_id) &&
        record(legacy.analysisResult.results) &&
        (!record(legacy.analysisResult.persistence) || legacy.analysisResult.persistence.saved !== false)) {
      return { selectedId: legacy.analysisResult.analysis_id, jobId: null };
    }
  } catch {
    // The app can run with browser storage disabled.
  }
  return { selectedId: null, jobId: null };
}

interface State {
  draft: Draft;
  setDraft: Dispatch<SetStateAction<Draft>>;
  audit: Snapshot | null;
  selectedId: string | null;
  selectAudit: (audit: Snapshot | null) => void;
  jobId: string | null;
  setJobId: Dispatch<SetStateAction<string | null>>;
}

const Context = createContext<State | null>(null);

export function AnalysisProvider({ children }: { children: ReactNode }) {
  const [restored] = useState(readPersisted);
  const [draft, setDraft] = useState(emptyDraft);
  const [audit, setAudit] = useState<Snapshot | null>(null);
  const [selectedId, setSelectedId] = useState(restored.selectedId);
  const [jobId, setJobId] = useState(restored.jobId);

  useEffect(() => {
    try {
      sessionStorage.setItem(KEY, JSON.stringify({ id: selectedId, jobId }));
    } catch {
      // Session restore is optional.
    }
  }, [selectedId, jobId]);

  function selectAudit(value: Snapshot | null) {
    setAudit(value);
    setSelectedId(value?.persistence.saved ? value.analysis_id : null);
  }

  return <Context.Provider value={{ draft, setDraft, audit, selectedId, selectAudit, jobId, setJobId }}>
    {children}
  </Context.Provider>;
}

export function useAnalysis() {
  const context = useContext(Context);
  if (!context) throw new Error('Missing analysis provider');
  return context;
}

export function useAudit() {
  const { id } = useParams();
  const { audit, selectedId } = useAnalysis();
  const target = id ?? selectedId;
  const cached = audit?.analysis_id === target || (!target && audit?.persistence.saved === false) ? audit : null;
  const [response, setResponse] = useState<{ id: string; audit?: Snapshot; error?: string } | null>(null);

  useEffect(() => {
    if (!target || cached) return;
    const controller = new AbortController();
    api.audit(target, controller.signal).then(
      value => setResponse({ id: target, audit: value }),
      error => { if (!controller.signal.aborted) setResponse({ id: target, error: errorText(error) }); },
    );
    return () => controller.abort();
  }, [target, cached]);

  const current = response?.id === target ? response : null;
  return { audit: cached ?? current?.audit ?? null, loading: Boolean(target && !cached && !current),
    error: current?.error ?? null };
}

export function auditPath(audit: Snapshot, page?: 'details' | 'report' | 'whatif') {
  const base = audit.persistence.saved ? `/app/analyses/${audit.analysis_id}` : '/app/analysis';
  return page ? `${base}/${page}` : base;
}
