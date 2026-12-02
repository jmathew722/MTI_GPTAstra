import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';

/**
 * M06 in the UI: a REAL SolidWorks weldment run (SolidWorks worker, MTI grade on every member) shows its final STL with the sidecar's material
 * name; the colour is painted only because the sidecar's STL hash equals the served STL's. Needs a server whose MCAGENT_WELD_STORE holds that run:
 * WELD_RUN_ID=<run id>, SHOTS=<screenshot dir>. Skipped otherwise.
 */
const RUN = process.env.WELD_RUN_ID || '';
const SHOTS = process.env.SHOTS ? path.resolve(process.env.SHOTS) : '';
test.skip(!RUN, 'WELD_RUN_ID not set');

test('final weldment STL shows the verified MTI material from its sidecar', async ({ page, request }) => {
  const snap = await (await request.get(`/api/weldments/runs/${RUN}`)).json();
  expect(snap.worker.kind).toBe('solidworks');
  const side = snap.artifacts.find((a: any) => a.id === 'material-sidecar');
  expect(side, 'the run registers its material sidecar').toBeTruthy();
  const sc = await (await request.get(`/api/weldments/runs/${RUN}/artifacts/material-sidecar`)).json();
  const fin = snap.artifacts.find((a: any) => a.id === 'stl');
  expect(sc.stl.sha256).toBe(fin.sha256);                                   // the sidecar names exactly this STL
  expect(sc.material.verified).toBe(true);
  expect(sc.material.readback.reopen_verified).toBe(true);
  await page.goto('/#/home');
  await page.waitForFunction(() => !!(window as any).McA && !!(window as any).McA.weld);
  await page.evaluate((id) => (window as any).McA.persist.set('mca.weld.run', { id, rev: 1 }), RUN);
  await page.goto('/#/weldments');
  await page.reload();
  const badge = page.locator('.badge-c', { hasText: 'Final STL (verified)' });
  await expect(badge).toContainText(sc.material.label, { timeout: 30_000 });
  if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, 'm06-weldment-final-material.png') }); }
});
