const { attach, shot } = require('./lib');
(async () => {
  const { page } = await attach();
  await page.evaluate(() => document.querySelector('#mat-acc-btn').scrollIntoView());
  console.log(await page.evaluate(() => { const p = document.querySelector('#mat-acc-btn').closest('section,div[class*=acc]') || document.querySelector('#mat-acc-btn').parentElement.parentElement; return p.innerText.replace(/\n/g,' | ').slice(0,1500) + ' || ' + [...p.querySelectorAll('select,input,button')].map(e => e.tagName+'#'+e.id+'.'+e.className).join(' ; '); }));
  await shot(page, '03_UI_Changes/10_ui_material_selection_after_run.png', { desc: 'Material Selection after the forward run (title block 1018 steel not matched to MTI catalog; no substitution)' });
  process.exit(0);
})();
