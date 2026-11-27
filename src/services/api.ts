import type {
  ApiErrorDetail, AuditConfig, Dataset, Explanation, HistoryItem, Job, Limits, Preview, ScenarioInput,
  ScenarioOptions, ScenarioResult, Snapshot,
} from '../types/analysis';

export class ParityError extends Error {
  constructor(public detail: ApiErrorDetail, public status = 0) {
    super([detail.message, detail.correction, detail.request_id && `Request ${detail.request_id}`].filter(Boolean).join(' '));
  }
}

async function request(path: string, options: RequestInit = {}, timeout = 30_000) {
  const controller = new AbortController();
  const abort = () => controller.abort(options.signal?.reason);
  if (options.signal?.aborted) abort();
  else options.signal?.addEventListener('abort', abort, { once: true });
  const timer = window.setTimeout(() => controller.abort(new DOMException('Request timed out', 'TimeoutError')), timeout);
  try {
    const response = await fetch(path, { ...options, signal: controller.signal });
    if (!response.ok) {
      const payload = await response.json().catch(() => null);
      const detail = payload?.detail;
      throw new ParityError({
        code: detail?.code ?? 'request_failed',
        message: typeof detail === 'string' ? detail : detail?.message ?? `Request failed (HTTP ${response.status}).`,
        correction: detail?.correction, field: detail?.field, columns: detail?.columns,
        request_id: detail?.request_id ?? response.headers.get('x-request-id') ?? undefined,
      }, response.status);
    }
    return response;
  } catch (error) {
    if (error instanceof ParityError || options.signal?.aborted) throw error;
    throw new ParityError({ code: 'network_error',
      message: controller.signal.aborted ? 'The request timed out.' : 'Parity could not reach the local backend.' });
  } finally {
    window.clearTimeout(timer);
    options.signal?.removeEventListener('abort', abort);
  }
}

async function json<T>(path: string, options?: RequestInit): Promise<T> {
  return (await request('/api' + path, options)).json() as Promise<T>;
}

function form(file: File, config?: AuditConfig) {
  const body = new FormData();
  body.append('file', file);
  if (config) body.append('configuration', JSON.stringify(config));
  return body;
}

export const api = {
  limits: (signal?: AbortSignal) => json<Limits>('/limits', { signal }),
  datasets: (signal?: AbortSignal) => json<{ datasets: Dataset[] }>('/datasets', { signal }),
  preview: (file: File, signal: AbortSignal) => json<Preview>('/preview', { method: 'POST', body: form(file), signal }),
  analyze: (file: File, config: AuditConfig) => json<Snapshot>('/analyze', { method: 'POST', body: form(file, config) }),
  enqueue: (file: File, config: AuditConfig, key: string) => json<Job>('/analysis-jobs', {
    method: 'POST', body: form(file, config), headers: { 'Idempotency-Key': key },
  }),
  job: (id: string, signal?: AbortSignal) => json<Job>(`/analysis-jobs/${id}`, { signal }),
  cancel: (id: string) => json<Job>(`/analysis-jobs/${id}/cancel`, { method: 'POST' }),
  audit: (id: string, signal?: AbortSignal) => json<Snapshot>(`/analyses/${encodeURIComponent(id)}`, { signal }),
  history: (signal?: AbortSignal, before?: string) =>
    json<{ analyses: HistoryItem[]; next_cursor: string | null }>(`/analyses${before ? '?before=' + encodeURIComponent(before) : ''}`, { signal }),
  remove: (id: string) => request(`/api/analyses/${id}`, { method: 'DELETE' }),
  recover: (token: string) => json<Snapshot>(`/analyses/recover/${token}`, { method: 'POST' }),
  recoverJob: (id: string) => json<Snapshot>(`/analysis-jobs/${id}/recover`, { method: 'POST' }),
  scenarioOptions: (id: string, signal?: AbortSignal) => json<ScenarioOptions>(`/analyses/${id}/scenario-options`, { signal }),
  scenarios: (id: string, signal?: AbortSignal) => json<{ scenarios: ScenarioResult[] }>(`/analyses/${id}/scenarios`, { signal }),
  reattach: (id: string, file: File) => json<{ attached: boolean }>(`/analyses/${id}/source`, { method: 'PUT', body: form(file) }),
  removeSource: (id: string) => request(`/api/analyses/${id}/source`, { method: 'DELETE' }),
  scenario: (id: string, value: ScenarioInput) => json<ScenarioResult>(`/analyses/${id}/scenarios`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(value),
  }),
  async demo(dataset: Dataset, signal: AbortSignal) {
    const response = await request(dataset.download_url, { signal });
    const type = response.headers.get('content-type') ?? '';
    const blob = await response.blob();
    const prefix = (await blob.slice(0, 250).text()).trimStart();
    if (!/^text\/csv\b/i.test(type) || /^\s*</.test(prefix) || !prefix || !prefix.includes(',')) {
      throw new ParityError({ code: 'demo_file', message: `${dataset.name} is unavailable as a CSV.` });
    }
    return new File([blob], dataset.filename, { type: 'text/csv' });
  },
  explanations: (id: string, signal?: AbortSignal) => json<Explanation[]>(`/analyses/${id}/explanations`, { signal }),
  explain: (id: string) => json<Explanation>(`/analyses/${id}/explanations`, { method: 'POST' }),
  async report(id: string, format: 'pdf' | 'json', version = 1) {
    const selection = version === 1 ? '' : `&explanation_version=${version}`;
    const response = await request(`/api/analyses/${id}/report?format=${format}${selection}`, {}, 60_000);
    const blob = await response.blob();
    if (!blob.type.startsWith(`application/${format}`) ||
        (format === 'pdf' && await blob.slice(0, 5).text() !== '%PDF-')) {
      throw new ParityError({ code: 'report_content', message: 'The backend returned an invalid report.' });
    }
    return blob;
  },
};

export function errorText(error: unknown) {
  return error instanceof Error ? error.message : 'Something went wrong. Try again.';
}

export function download(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
