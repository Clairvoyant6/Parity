import { expect, test, type APIRequestContext, type Page } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { readFile } from 'node:fs/promises';

const rows = ['label,decision,"Area, region"'];
for (const [group, counts] of [['A', [6, 2, 8, 4]], ['B', [3, 1, 9, 7]]] as const) {
  const cells = ['1,1', '0,1', '0,0', '1,0'];
  counts.forEach((value, index) => {
    for (let i = 0; i < value; i++) rows.push(`${cells[index]},${group}`);
  });
}
const golden = rows.join('\n');
const config = {
  version: 1, mode: 'decisions', outcome_column: 'label', prediction_column: 'decision',
  positive_label: '1', decision_positive_label: '1', event_name: 'Referred for review',
  event_direction: 'adverse', sensitive_columns: ['Area, region'],
};
const upload = { name: 'golden.CSV', mimeType: 'text/csv', buffer: Buffer.from(golden) };

async function savedAudit(request: APIRequestContext) {
  const response = await request.post('/api/analyze', { multipart: { file: { ...upload, name: 'exceptionally-long-filename-' + 'f'.repeat(88) + '.CSV' },
    configuration: JSON.stringify({ ...config, event_name: 'Referred for manual review after the complete application closes' }) } });
  expect(response.ok()).toBeTruthy();
  const result = await response.json();
  return String(result.analysis_id);
}

async function fits(page: Page, width: number) {
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
}

test('golden upload, keyboard flow, saved report and PDF recovery', async ({ page, context }) => {
  await page.setViewportSize({ width: 320, height: 840 });
  await page.goto('/app/onboard');
  const menu = page.getByRole('button', { name: 'Open navigation' });
  await menu.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('button', { name: 'Close navigation' })).toHaveAttribute('aria-expanded', 'true');
  await page.keyboard.press('Escape');
  await expect(menu).toBeFocused();
  await page.getByRole('button', { name: 'Existing decisions or scores' }).press('Enter');
  await page.getByLabel('Choose a CSV file').setInputFiles(upload);
  await expect(page.getByText(/Preview ready/)).toBeVisible();
  await page.getByLabel('What does the positive event mean?').fill('Referred for review');
  await page.getByLabel('Meaning for the person').selectOption('adverse');
  await page.getByLabel('Observed outcome', { exact: true }).selectOption('label');
  await page.getByLabel('Positive value in label').fill('1');
  await page.getByLabel('Decision column').selectOption('decision');
  await page.getByLabel('Positive value in decision').fill('1');
  await page.getByRole('checkbox', { name: 'Area, region' }).check();
  await page.getByRole('button', { name: 'Review audit' }).press('Enter');
  await expect(page.getByRole('heading', { name: 'Review audit' })).toBeFocused();
  await page.getByRole('button', { name: 'Back to configuration' }).click();
  await expect(page.getByLabel('Positive value in decision')).toHaveValue('1');
  await page.getByRole('button', { name: 'Review audit' }).click();
  await page.getByRole('button', { name: 'Run audit' }).press('Enter');
  await expect(page.getByRole('heading', { name: 'Audit overview' })).toBeVisible();
  await expect(page.getByText('4 of 20 in B versus 8 of 20 in A (Area, region).')).toBeVisible();
  await expect(page.getByText('0.500', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('20.0 pp', { exact: true }).first()).toBeVisible();
  await fits(page, 320);
  const explanation = page.getByRole('button', { name: 'Read explanation' });
  await explanation.press('Enter');
  await expect(page.getByRole('dialog', { name: 'Audit explanation' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(explanation).toBeFocused();
  await page.getByRole('link', { name: 'Group details' }).click();
  await expect(page.getByRole('region', { name: 'Exact group values' })).toBeVisible();
  await fits(page, 320);
  const violations = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
  expect(violations.violations.map(item => [item.id, item.nodes.map(node => node.target)])).toEqual([]);
  await page.getByRole('link', { name: 'Report', exact: true }).click();
  const reportUrl = page.url();
  await page.evaluate(() => sessionStorage.clear());
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Export this audit' })).toBeVisible();
  const fresh = await context.newPage();
  await fresh.goto(reportUrl);
  const jsonReady = fresh.waitForEvent('download');
  await fresh.getByRole('button', { name: 'Download JSON' }).click();
  const exported = JSON.parse(await readFile((await (await jsonReady).path())!, 'utf8'));
  expect(exported.analysis_id).toBe(reportUrl.split('/').at(-2));
  expect(exported.results.model_accuracy).toBe(.65);
  const pdfReady = fresh.waitForEvent('download');
  await fresh.getByRole('button', { name: 'Download PDF' }).click();
  expect((await readFile((await (await pdfReady).path())!)).subarray(0, 5).toString()).toBe('%PDF-');
  await fresh.route('**/report?format=pdf', route => route.fulfill({
    status: 500, json: { detail: { code: 'pdf_rendering', message: 'The PDF could not be rendered.', correction: 'Download the JSON snapshot.' } },
  }));
  await fresh.getByRole('button', { name: 'Download PDF' }).click();
  await expect(fresh.getByRole('alert')).toContainText('Download the JSON snapshot');
});

test('all app routes fit narrow and desktop viewports with long names', async ({ page, request }) => {
  const id = await savedAudit(request);
  const base = '/app/analyses/' + id;
  const paths = [
    ['/', 'Audit decisions.'], ['/app/onboard', 'What are you auditing?'], ['/app/upload', 'Set up an audit'],
    [base, 'Audit overview'], [base + '/details', 'Group details'], [base + '/whatif', 'What-If scenarios'],
    [base + '/report', 'Audit report'], ['/app/history', 'Recent audits'],
  ];
  for (const width of [320, 390, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: width === 768 ? 415 : 810 });
    for (const [path, heading] of paths) {
      await page.goto(path);
      await expect(page.getByRole('heading', { level: 1, name: new RegExp(heading.replace(/[.*+?^$${}()|[\]\\]/g, '\\$&')) })).toBeVisible();
      if (path.startsWith(base)) await expect(page.getByRole('navigation', { name: 'Audit views' })).toBeVisible();
      await fits(page, width);
    }
  }
});

test('only the newest preview wins, and clearing stays cleared', async ({ page }) => {
  await page.goto('/app/upload');
  const picker = page.getByLabel('Choose a CSV file');
  let release: () => void = () => {};
  const paused = new Promise<void>(resolve => { release = resolve; });
  let accepted: () => void = () => {};
  const firstSeen = new Promise<void>(resolve => { accepted = resolve; });
  await page.route('**/api/preview', async route => {
    if (route.request().postData()?.includes('slow.csv')) { accepted(); await paused; }
    await route.continue().catch(() => undefined);
  });
  await picker.setInputFiles({ ...upload, name: 'slow.csv', buffer: Buffer.from('old,w\n1,2') });
  await firstSeen;
  await picker.setInputFiles(upload);
  await expect(page.getByText(/Preview ready\. 3 columns/)).toBeVisible();
  release();
  await expect(page.getByText('golden.CSV', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Clear file' }).click();
  await expect(page.getByText(/Preview ready/)).toHaveCount(0);
});

test('approved baseline features and a numeric scenario stay on the saved holdout', async ({ page }) => {
  const rows = ['label,region,quantity,signal,applicant_id'];
  for (let i = 0; i < 40; i++) rows.push(`${i % 2 + 1},${i % 4 < 2 ? 'East' : 'West'},${i % 5},${i % 2},${i}`);
  await page.goto('/app/onboard');
  await page.getByRole('button', { name: 'Train a baseline' }).click();
  await page.getByLabel('Choose a CSV file').setInputFiles({ ...upload, buffer: Buffer.from(rows.join('\n')) });
  await expect(page.getByText(/Preview ready/)).toBeVisible();
  await page.getByLabel('What does the positive event mean?').fill('Selected');
  await page.getByLabel('Target column').selectOption('label');
  await page.getByLabel('Positive value in label').fill('2');
  await page.getByRole('checkbox', { name: 'region', exact: true }).check();
  await page.getByLabel('Role for quantity').selectOption('feature');
  await page.getByLabel('Role for signal').selectOption('feature');
  await page.getByLabel('Role for applicant_id').selectOption('feature');
  await expect(page.getByRole('checkbox', { name: 'I reviewed and approve applicant_id' })).toBeVisible();
  await page.getByLabel('Role for applicant_id').selectOption('ignore');
  await page.getByRole('checkbox', { name: /Keep the source/ }).check();
  await page.getByRole('button', { name: 'Review audit' }).click();
  await page.getByRole('button', { name: 'Run audit' }).click();
  await expect(page.getByRole('heading', { name: 'Audit overview' })).toBeVisible();
  await expect(page.getByText('28', { exact: true })).toBeVisible();
  await page.getByRole('link', { name: 'Group details' }).click();
  await expect(page.getByRole('region', { name: 'Feature importance values' })).toContainText('quantity');
  await expect(page.getByRole('region', { name: 'Feature importance values' })).not.toContainText('applicant_id');
  await page.getByRole('link', { name: 'What-If', exact: true }).click();
  await page.getByLabel('Column to change').selectOption('quantity');
  await page.getByLabel('Value to match').fill('0');
  await page.getByLabel('Replacement value').fill('1');
  await page.getByRole('button', { name: 'Run scenario' }).click();
  await expect(page.getByText('8 rows changed.', { exact: true })).toBeVisible();
  await expect(page.getByText(/of 12 evaluation rows affected/)).toBeVisible();
});

test('the cold landing serves a compressed JavaScript budget', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 810 });
  await page.goto('/', { waitUntil: 'networkidle' });
  const assets = await page.evaluate(() => performance.getEntriesByType('resource')
    .filter(entry => new URL(entry.name).pathname.endsWith('.js'))
    .map(entry => {
      const timing = entry as PerformanceResourceTiming;
      return { file: new URL(timing.name).pathname, encoded: timing.encodedBodySize, decoded: timing.decodedBodySize };
    }));
  expect(assets.length).toBeGreaterThan(0);
  const bytes = assets.reduce((size, asset) => size + asset.encoded, 0);
  expect(bytes).toBeGreaterThan(0);
  expect(bytes).toBeLessThan(160_000);
  expect(assets.some(asset => asset.encoded < asset.decoded)).toBeTruthy();
  console.log(`Cold landing JavaScript: ${bytes} encoded bytes`);
  await testInfo.attach('landing-transfer.json', { body: JSON.stringify({ bytes, assets }), contentType: 'application/json' });
});

test('background job completes under concurrent health traffic and retry deduplicates', async ({ request }) => {
  const data = ['label,region,' + Array.from({ length: 18 }, (_, i) => 'f' + i).join(',')];
  for (let k = 0; k < 10000; k++) data.push([k % 2, k % 4 < 2 ? 'East' : 'West',
    ...Array.from({ length: 18 }, (_, i) => (k * (i + 3)) % 137)].join(','));
  const baseline = { mode: 'baseline', outcome_column: 'label', positive_label: '1', sensitive_columns: ['region'],
    feature_columns: Array.from({ length: 18 }, (_, i) => 'f' + i), event_name: 'Selected' };
  const multipart = { file: { name: 'benchmark.csv', mimeType: 'text/csv', buffer: Buffer.from(data.join('\n')) },
    configuration: JSON.stringify(baseline) };
  const key = { 'Idempotency-Key': 'e2e-background-1' };
  const first = await request.post('/api/analysis-jobs', { multipart, headers: key });
  expect(first.status()).toBe(202);
  const job = await first.json();
  const duplicate = await request.post('/api/analysis-jobs', { multipart, headers: key });
  expect((await duplicate.json()).job_id).toBe(job.job_id);
  const stateUrl = '/api/analysis-jobs/' + job.job_id;
  await expect.poll(async () => {
    const [health, history, state] = await Promise.all([request.get('/api/health'), request.get('/api/analyses'), request.get(stateUrl)]);
    expect(health.ok() && history.ok()).toBeTruthy();
    return (await state.json()).state;
  }, { timeout: 35_000 }).toBe('succeeded');
  const status = await (await request.get(stateUrl)).json();
  const audit = await (await request.get('/api/analyses/' + status.analysis_id)).json();
  expect(audit.results.population.evaluation_rows).toBe(3000);
});
