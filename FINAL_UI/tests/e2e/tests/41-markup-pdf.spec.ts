import { test, expect } from '@playwright/test';
import { execFileSync } from 'child_process';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { buildFixture, seedFlagsPart, STAGE2_OUT, uniq } from '../helpers/stage3';

test.skip(!STAGE2_OUT, 'STAGE2_OUT not set: start the server with MCAGENT_FINAL_OUTPUTS=$STAGE2_OUT and export STAGE2_OUT');

const EVID = path.resolve(__dirname, '../../../../docs/product/evidence/engineering-markup-pdf');
const TOOLBAR = '#vp-2d .vp-tools [data-markup-pdf]';
const EXPORT = '#markup-pdf-btn';

/** Reads a saved PDF with PyMuPDF (the same engine the server uses): page count + all text + metadata title. */
function readPdf(file: string): { pages: number; text: string; title: string; width: number; height: number } {
  const code = 'import sys,json,pymupdf;d=pymupdf.open(sys.argv[1]);print(json.dumps({"pages":len(d),"text":"\\n".join(p.get_text() for p in d),"title":d.metadata.get("title",""),"width":d[0].rect.width,"height":d[0].rect.height}))';
  const out = execFileSync(process.env.PYTHON || 'python', ['-c', code, file], { encoding: 'utf-8', env: { ...process.env, PYTHONUTF8: '1' } });
  return JSON.parse(out.trim().split('\n').pop()!);
}

async function saveDownload(page: any, click: () => Promise<void>, part: string) {
  const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 30_000 }), click()]);
  expect(dl.suggestedFilename()).toBe(`${part}_engineering_markup.pdf`);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'mkpdf-'));
  const file = path.join(dir, dl.suggestedFilename());
  await dl.saveAs(file);                                            // save to disk, then validate the SAVED file
  return file;
}

test.describe('Download the Engineering Markup as a PDF', () => {
  test('51 a flagged run: the toolbar button downloads a real PDF with the drawing, the flags and the provenance footer', async ({ page, request }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    fs.mkdirSync(EVID, { recursive: true });
    const part = uniq(), fx = buildFixture(part, 0, 'main', false, 'main');
    const session = await seedFlagsPart(page, request, part, fx);
    const btn = page.locator(TOOLBAR);
    await expect(btn).toBeEnabled({ timeout: 15_000 });
    await expect(btn).toHaveAttribute('aria-label', /engineering markup as a PDF \(4 flags/);
    await page.screenshot({ path: path.join(EVID, 'toolbar-button-enabled-1440x900.png') });
    const file = await saveDownload(page, () => btn.click(), part);
    expect(fs.statSync(file).size).toBeGreaterThan(5_000);
    expect(fs.readFileSync(file).subarray(0, 5).toString()).toBe('%PDF-');
    const pdf = readPdf(file);
    const man = await (await request.get(`/api/parts/${session}/${part}/engineering-markup`)).json();
    expect(man.findings.length).toBe(4);
    expect(pdf.pages).toBeGreaterThanOrEqual(man.pages.length + 1);   // every marked sheet + the findings report
    expect(pdf.text).toContain('PRELIMINARY / FOR REVIEW');
    expect(pdf.text).toContain(part);
    expect(pdf.text).toContain('Engineering markup report');
    expect(pdf.text).toMatch(/Page 1 of \d+/);
    for (const f of man.findings) expect(pdf.text).toContain(f.id);    // EF-001 ... EF-004 are all in the document
    expect(pdf.title).toBe(`Engineering markup - ${part}`);
    await expect(page.locator('.toast.is-ok')).toContainText(`${part}_engineering_markup.pdf`);
    await expect(btn).toBeEnabled();                                   // the busy state is released
    fs.copyFileSync(file, path.join(os.tmpdir(), `${part}_downloaded.pdf`));
  });

  test('52 the Export card button and the Results > Drawing flags button download the same file', async ({ page, request }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const part = uniq(), fx = buildFixture(part, 0, 'main', false, 'main');
    await seedFlagsPart(page, request, part, fx);
    const exp = page.locator(EXPORT);
    await expect(exp).toBeEnabled({ timeout: 15_000 });
    await expect(page.locator('#markup-pdf-why')).toContainText(`${part}_engineering_markup.pdf`);
    const f1 = await saveDownload(page, () => exp.click(), part);
    await page.evaluate(() => (window as any).McA.dom.setUi({ drawerOpen: true, drawerSection: 'flags', drawerMode: 'results' }));
    const inPanel = page.locator('#dr-results .dfl [data-markup-pdf-btn]');
    await expect(inPanel).toBeEnabled({ timeout: 15_000 });
    const f2 = await saveDownload(page, () => inPanel.click(), part);
    expect(readPdf(f1).pages).toBe(readPdf(f2).pages);
    expect(readPdf(f1).text).toContain('PRELIMINARY / FOR REVIEW');
    await page.screenshot({ path: path.join(EVID, 'results-flags-panel-button-1440x900.png') });
  });

  test('53 keyboard: the button is reachable and Enter downloads', async ({ page, request }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const part = uniq(), fx = buildFixture(part, 0, 'main', false, 'main');
    await seedFlagsPart(page, request, part, fx);
    const btn = page.locator(TOOLBAR);
    await expect(btn).toBeEnabled({ timeout: 15_000 });
    await btn.focus();
    await expect(btn).toBeFocused();
    const file = await saveDownload(page, () => page.keyboard.press('Enter'), part);
    expect(fs.readFileSync(file).subarray(0, 5).toString()).toBe('%PDF-');
  });

  test('54 a clean run: every control is disabled and says why; no download, no empty PDF', async ({ page, request }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const part = uniq(), fx = buildFixture(part, 0, 'main', false, 'clean');
    const session = await seedFlagsPart(page, request, part, fx);
    const btn = page.locator(TOOLBAR), exp = page.locator(EXPORT);
    await expect(btn).toBeDisabled();
    await expect(btn).toHaveAttribute('title', /no engineering flags/);
    await expect(exp).toBeDisabled();
    await expect(page.locator('#markup-pdf-why')).toContainText('no engineering flags');
    const r = await request.get(`/api/parts/${session}/${part}/engineering-markup.pdf?download=true`);
    expect(r.status()).toBe(404);
    expect((await r.json()).detail).toContain('no engineering flags');
    let downloaded = false;
    page.on('download', () => { downloaded = true; });
    await btn.click({ force: true }).catch(() => {});
    await page.waitForTimeout(600);
    expect(downloaded).toBe(false);
    await page.screenshot({ path: path.join(EVID, 'toolbar-button-disabled-clean-1440x900.png') });
  });

  test('55 a failed markup generation: disabled with the failure code, the flags are still there', async ({ page, request }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const part = uniq(), fx = buildFixture(part, 0, 'main', false, 'fail');
    await seedFlagsPart(page, request, part, fx).catch(() => '');      // the failed state replaces the drawing image, so the seed's image wait may throw (same as spec 23 test 44)
    await expect(page.locator('#ov-empty .empty-t')).toHaveText('Engineering markup could not be generated', { timeout: 15_000 });
    await expect(page.locator(TOOLBAR)).toBeDisabled({ timeout: 15_000 });
    await expect(page.locator(TOOLBAR)).toHaveAttribute('title', /MARKUP_GENERATION_FAILED/);
    await expect(page.locator('#markup-pdf-why')).toContainText('could not be generated');
  });

  test('56 a server error shows an error toast and downloads nothing', async ({ page, request }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const part = uniq(), fx = buildFixture(part, 0, 'main', false, 'main');
    await seedFlagsPart(page, request, part, fx);
    const btn = page.locator(TOOLBAR);
    await expect(btn).toBeEnabled({ timeout: 15_000 });
    await page.route('**/engineering-markup.pdf**', (route) => route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ detail: 'The engineering markup PDF could not be prepared (RuntimeError).' }) }));
    let downloaded = false;
    page.on('download', () => { downloaded = true; });
    await btn.click();
    await expect(page.locator('.toast.is-err')).toContainText('could not be prepared');
    expect(downloaded).toBe(false);
    await expect(btn).toBeEnabled();
    // a 200 that is not a PDF is refused too
    await page.unroute('**/engineering-markup.pdf**');
    await page.route('**/engineering-markup.pdf**', (route) => route.fulfill({ status: 200, contentType: 'application/pdf', body: 'not a pdf at all, just text that is long enough to pass a size check ......................................................' }));
    await btn.click();
    await expect(page.locator('.toast.is-err').last()).toContainText('did not return a valid PDF');
    expect(downloaded).toBe(false);
  });

  test('57 switching to another part updates the control (no stale enabled state)', async ({ page, request }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const flagged = uniq(), fx = buildFixture(flagged, 0, 'main', false, 'main');
    await seedFlagsPart(page, request, flagged, fx);
    await expect(page.locator(TOOLBAR)).toBeEnabled({ timeout: 15_000 });
    const clean = uniq() + 'C', fx2 = buildFixture(clean, 0, 'main', false, 'clean');
    await seedFlagsPart(page, request, clean, fx2);
    await expect(page.locator(TOOLBAR)).toBeDisabled({ timeout: 15_000 });
  });

  /* Live check on a REAL part with a real pipeline markup, through the real UI on the user's data folder:
       MARKUP_REAL_SESSION=<session> MARKUP_REAL_PART=<part> (server started WITHOUT the isolated e2e data). */
  test('58 a real part with a real markup downloads a valid PDF through the UI', async ({ page }) => {
    const session = process.env.MARKUP_REAL_SESSION, part = process.env.MARKUP_REAL_PART;
    test.skip(!session || !part, 'MARKUP_REAL_SESSION / MARKUP_REAL_PART not set');
    await page.setViewportSize({ width: 1440, height: 900 });
    fs.mkdirSync(EVID, { recursive: true });
    await page.goto('/#/home');
    await page.waitForFunction(() => !!(window as any).McA);
    await page.evaluate(([sid, p]) => {
      const McA = (window as any).McA;
      McA.persist.set(McA.persist.KEYS.session, sid);
      McA.persist.set(McA.persist.KEYS.selected, { session: sid, part: p });
    }, [session!, part!]);
    await page.evaluate(() => { location.hash = '#/workspace'; });
    await page.reload();
    await expect(page.locator('#ws-part')).toHaveText(part!, { timeout: 20_000 });
    const btn = page.locator(TOOLBAR);
    await expect(btn).toBeEnabled({ timeout: 20_000 });
    await page.screenshot({ path: path.join(EVID, `real-${part}-toolbar-button-1440x900.png`) });
    const file = await saveDownload(page, () => btn.click(), part!);
    const pdf = readPdf(file);
    expect(fs.readFileSync(file).subarray(0, 5).toString()).toBe('%PDF-');
    expect(pdf.pages).toBeGreaterThanOrEqual(2);
    expect(pdf.text).toContain('PRELIMINARY / FOR REVIEW');
    expect(pdf.text).toContain(part!);
    fs.copyFileSync(file, path.join(EVID, `${part}_engineering_markup.pdf`));
    const render = 'import sys,pymupdf;d=pymupdf.open(sys.argv[1]);d[0].get_pixmap(dpi=70).save(sys.argv[2])';
    execFileSync(process.env.PYTHON || 'python', ['-c', render, file, path.join(EVID, `real-${part}-downloaded-pdf-page1.png`)], { env: { ...process.env, PYTHONUTF8: '1' } });
  });
});
