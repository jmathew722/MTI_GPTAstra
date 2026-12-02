import { test, expect, Page } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import { FINAL, uniq } from '../helpers/materials';
import { pngFile } from '../helpers/fixtures';

/**
 * M02 / M05 in the real UI: a REAL SolidWorks part carrying an MTI grade (built by tools/material_e2e.py --mti) is shown in the 3D viewer with
 * its sidecar colour, name and "Verified on part"; changing the material on the same geometry refreshes the viewer; no price anywhere.
 *
 * Inputs (env): MTI_EVIDENCE_A and MTI_EVIDENCE_B = two output folders of tools/material_e2e.py (each holds <x>_ir.STL, appearance.json,
 * *.material.json, material_*.json, ...). SHOTS = where screenshots go. The server must run with MCAGENT_FINAL_OUTPUTS = FINAL.
 */
test.skip(!FINAL || !process.env.MTI_EVIDENCE_A || !process.env.MTI_EVIDENCE_B, 'needs MCAGENT_FINAL_OUTPUTS, MTI_EVIDENCE_A and MTI_EVIDENCE_B');
const A = process.env.MTI_EVIDENCE_A || '';
const B = process.env.MTI_EVIDENCE_B || '';
const SHOTS = process.env.SHOTS ? path.resolve(process.env.SHOTS) : '';
const shot = async (page: Page, name: string) => { if (!SHOTS) return; fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, name + '.png') }); };

function install(src: string, part: string) {
  const out = path.join(FINAL, part);
  fs.rmSync(out, { recursive: true, force: true });
  fs.mkdirSync(out, { recursive: true });
  for (const f of fs.readdirSync(src)) {
    const p = path.join(src, f);
    if (!fs.statSync(p).isFile() || /\.(sldprt|png|pdf)$/i.test(f) || f.startsWith('~$') || f === 'prevalidation.stl') continue;
    fs.copyFileSync(p, path.join(out, f));
  }
  const stl = fs.readdirSync(out).find((f) => /\.stl$/i.test(f)) || '';
  const side = fs.readdirSync(out).find((f) => /\.material\.json$/.test(f)) || '';
  return { out, stl, side, sidecar: JSON.parse(fs.readFileSync(path.join(out, side), 'utf8')) };
}

test.describe.configure({ mode: 'serial' });
test.describe('MTI material in the viewer (real SolidWorks artifacts)', () => {
  const part = uniq('MtiView');
  let sid = '';

  test.beforeAll(async ({ request }) => {
    sid = (await (await request.post('/api/session')).json()).session;
    const png = pngFile('drawing.png', 2);
    const up = await request.post('/api/parts', { multipart: { session: sid, part, source: png, original: { name: 'drawing.png', mimeType: 'image/png', buffer: png.buffer } } });
    expect(up.ok(), await up.text()).toBe(true);
  });

  async function open(page: Page) {
    await page.goto('/#/home');
    await page.waitForFunction(() => !!(window as any).McA);
    await page.evaluate(([s, p]) => { const McA = (window as any).McA; McA.persist.set(McA.persist.KEYS.session, s); McA.persist.set(McA.persist.KEYS.selected, { session: s, part: p }); }, [sid, part]);
    await page.goto('/#/workspace');
    await page.reload();
    await page.waitForFunction(() => !!(window as any).McA && (window as any).McA.store.get().session.id);
  }

  test('M02: the sidecar colour, material name and "verified" show in the viewer; the sidecar is bound to the STL', async ({ page, request }) => {
    const a = install(A, part);
    expect(a.sidecar.material.verified).toBe(true);
    const r = await (await request.get(`/api/parts/${sid}/${part}/appearance`)).json();
    expect(r.viewer_apply).toBe(true);                                       // hash of the served STL equals the sidecar's
    expect(r.color.toUpperCase()).toBe(a.sidecar.appearance.color.toUpperCase());
    await open(page);
    const legend = page.locator('#stl-legend');
    await expect(legend).toContainText(a.sidecar.material.label, { timeout: 20_000 });
    await expect(legend).toContainText('Verified on part');
    await expect(legend).toHaveAttribute('data-state', 'verified');
    const sw = await page.locator('#stl-legend-sw').evaluate((e) => getComputedStyle(e).backgroundColor);
    const hex = a.sidecar.appearance.color.replace('#', '');
    expect(sw).toBe(`rgb(${parseInt(hex.slice(0, 2), 16)}, ${parseInt(hex.slice(2, 4), 16)}, ${parseInt(hex.slice(4, 6), 16)})`);
    await shot(page, 'm02-viewer-' + a.sidecar.material.label.replace(/\W+/g, '_'));
    expect(await page.locator('body').innerText()).not.toMatch(/Illustrative material|material cost|per kg/i);
  });

  test('M05: the same geometry with another material refreshes the viewer and the mass', async ({ page, request }) => {
    const before = await (await request.get(`/api/parts/${sid}/${part}/material`)).json();
    const b = install(B, part);
    const after = await (await request.get(`/api/parts/${sid}/${part}/material`)).json();
    expect(after.native.actual.name).toBe(b.sidecar.material.name);
    expect(after.native.actual.name).not.toBe(before.native.actual.name);
    expect(after.native.mass.mass_kg).not.toBe(before.native.mass.mass_kg);  // density changed on the same geometry
    expect(after.sidecar.stl_matches).toBe(true);
    expect(JSON.stringify(after)).not.toMatch(/price|costing|net_material/);
    await open(page);
    const legend = page.locator('#stl-legend');
    await expect(legend).toContainText(b.sidecar.material.label, { timeout: 20_000 });
    await expect(legend).toHaveAttribute('data-state', 'verified');
    await shot(page, 'm05-viewer-' + b.sidecar.material.label.replace(/\W+/g, '_'));
  });

  test('a STL that no longer matches its sidecar is shown unverified (never painted)', async ({ page, request }) => {
    const b = install(B, part);
    fs.appendFileSync(path.join(b.out, b.stl), '\n');                          // the STL changes after the sidecar was written
    const r = await (await request.get(`/api/parts/${sid}/${part}/appearance`)).json();
    expect(r.stl_matches).toBe(false);
    expect(r.viewer_apply).toBe(false);
    await open(page);
    await expect(page.locator('#stl-legend')).toHaveAttribute('data-state', 'unverified', { timeout: 20_000 });
    await shot(page, 'mismatch-viewer-unverified');
  });

  test('the Material section shows mass, the sidecar and downloads; no price or cost text', async ({ page }) => {
    install(A, part);
    await page.goto('/#/home');
    await page.waitForFunction(() => !!(window as any).McA);
    await page.evaluate(([s, p]) => { const McA = (window as any).McA; McA.persist.set(McA.persist.KEYS.session, s); McA.persist.set(McA.persist.KEYS.selected, { session: s, part: p }); }, [sid, part]);
    await page.goto(`/#/results?run=${sid}|${part}&sec=material`);
    await page.reload();
    const sec = page.locator('#res-pane [data-sec="material"]');
    await expect(sec).toBeVisible({ timeout: 20_000 });
    await expect(sec).toContainText('Mass and model appearance');
    await expect(sec).toContainText('Sidecar matches STL');
    await expect(sec.getByRole('link', { name: /Download the material sidecar/ })).toBeVisible();
    await expect(sec.getByRole('link', { name: /Download the STL/ })).toBeVisible();
    expect(await sec.innerText()).not.toMatch(/cost|price|USD|illustrative/i);
    await shot(page, 'm02-material-section');
  });
});
