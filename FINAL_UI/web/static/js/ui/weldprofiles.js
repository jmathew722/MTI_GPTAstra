/* McA.weldprofiles: the "Profiles and layout" panel of the Weldments setup area. Read-only and always on: it uses GET /api/weldments/profiles and
   POST /api/weldments/analyze (no CAD, no API cost). It shows the profile catalog, then, for a plan the user loads, the path findings, joints, groups,
   free ends, the TRIM table with the stated convention, and a cut-list preview with a client-side CSV download. Presentation rules: logic/weldlayout.js. */
(function () {
  'use strict';
  var McA = (window.McA = window.McA || {});
  var h = function () { return McA.dom.h.apply(null, arguments); };
  var icon = function (n, s) { return McA.icons.get(n, s || 16); };
  var L = function () { return McA.weldlayout; };
  var OPEN_KEY = 'mca.ui.weld.profiles';
  var S = { units: 'inch', profiles: null, orientation: '', massNote: '', profErr: '', loading: false, plan: null, planName: '', analysis: null, anErr: '', busy: false, text: '', density: '' };
  var R = {};
  var seq = 0;

  function loadProfiles() {
    var my = ++seq; S.loading = true; S.profErr = ''; paintCatalog();
    McA.asmapi.weldProfiles(S.units).then(function (r) {
      if (my !== seq) return;
      S.loading = false; S.profiles = r.profiles || []; S.orientation = r.orientation || ''; S.massNote = r.mass || ''; paintCatalog();
    }, function (e) {
      if (my !== seq) return;
      S.loading = false; S.profiles = null; S.profErr = (e && (e.detail || e.message)) || 'The profile catalog could not be loaded.'; paintCatalog();
    });
  }

  function badge(tone, text) { return McA.weldtables.pill(tone, text); }
  function tbl(label, cols, rows) { return McA.weldtables.table(cols, rows, { label: label }); }

  function paintCatalog() {
    if (!R.cat) return;
    R.cat.replaceChildren();
    if (S.loading) { R.cat.append(h('p', { class: 'reason', role: 'status', text: 'Loading the profile catalog…' })); return; }
    if (S.profErr) { R.cat.append(h('p', { class: 'wf-form-err', role: 'alert', text: S.profErr })); return; }
    if (!S.profiles) return;
    var rows = L().profileRows(S.profiles).map(function (p) {
      return h('tr', { 'data-profile': p.id },
        h('td', { text: p.standard }), h('td', { text: p.shape }), h('td', { class: 'mono', text: p.size }),
        h('td', null, badge(p.buildable ? 'ok' : 'err', p.buildableText), p.note ? h('span', { class: 'reason wf-pnote', text: ' ' + p.note }) : null),
        h('td', { class: 'num', text: p.section }), h('td', { class: 'num', text: p.area }), h('td', null, badge(p.verifiedTone, p.verifiedText)));
    });
    R.cat.append(
      h('p', { class: 'reason wf-note', text: S.orientation }),
      h('div', { class: 'wf-prof-scroll' }, tbl('Profile catalog (' + S.units + ')', ['Standard', 'Shape', 'Size', 'Buildable', 'Section w x h x t', 'Area', 'Measured'], rows)));
  }

  function setPlan(ir, name) { S.plan = ir; S.planName = name || ''; S.analysis = null; S.anErr = ''; R.text.value = JSON.stringify(ir, null, 1); S.text = R.text.value; paintResult(); renderRunPlanBtn(); }
  function runPlanArtifact() {
    var s = McA.weld && McA.weld.state && McA.weld.state.snap;
    return s ? (s.artifacts || []).filter(function (a) { return a.kind === 'ir' && a.url; })[0] || null : null;
  }
  function renderRunPlanBtn() {
    if (!R.useRun) return;
    var a = runPlanArtifact();
    R.useRun.disabled = !a; R.useRun.setAttribute('aria-disabled', a ? 'false' : 'true');
    R.useRunWhy.textContent = a ? '' : 'Open a weldment run that published a plan to use it here.';
  }

  function analyze() {
    var parsed = L().parsePlan(R.text.value), d = L().parseDensity(R.density.value);
    R.densityErr.textContent = d.error;
    if (parsed.error) { S.anErr = parsed.error; S.analysis = null; paintResult(); return; }
    if (d.error) { S.anErr = d.error; paintResult(); return; }
    S.plan = parsed.ir; S.anErr = ''; S.busy = true; R.go.disabled = true; paintResult();
    var my = ++seq;
    McA.asmapi.weldAnalyze(parsed.ir, d.value).then(function (r) {
      if (my !== seq) return;
      S.busy = false; R.go.disabled = false; S.analysis = r;
      var u = L().planUnits(parsed.ir);
      if (u !== S.units) { S.units = u; R.units.value = u; loadProfiles(); }
      paintResult();
    }, function (e) {
      if (my !== seq) return;
      S.busy = false; R.go.disabled = false; S.analysis = null; S.anErr = (e && (e.detail || e.message)) || 'The plan could not be analysed.'; paintResult();
    });
  }

  function paintResult() {
    var box = R.result; if (!box) return;
    box.replaceChildren();
    if (S.busy) { box.append(h('p', { class: 'reason', text: 'Analysing the plan…' })); return; }
    if (S.anErr) { box.append(h('p', { class: 'wf-form-err', role: 'alert', text: S.anErr })); return; }
    var a = S.analysis;
    if (!a) { box.append(h('p', { class: 'reason', text: 'Load a plan and choose Analyse layout to see the path findings, trims and cut list. Nothing is run and nothing costs money.' })); return; }
    box.append(h('p', { class: 'wf-sum', id: 'wf-prof-sum', text: L().summaryText(a) }));
    var needs = L().needsInputRows(a);
    if (needs.length) {
      box.append(h('div', { class: 'wf-need-wrap', id: 'wf-prof-needs', role: 'group', 'aria-label': 'Needs input' },
        h('h4', { class: 'wf-need-h', text: 'Needs input (' + needs.length + ')' }),
        h('ul', { class: 'wf-list' }, needs.map(function (n) { return h('li', null, n.field ? h('code', { text: n.field + ' ' }) : null, n.text); }))));
    }
    var prob = S.profiles ? L().profileProblems(S.plan, S.profiles) : [];
    if (prob.length) {
      box.append(h('div', { class: 'banner is-warn', id: 'wf-prof-problems', role: 'alert' }, icon('warn', 18),
        h('ul', { class: 'wf-list wf-banner-t' }, prob.map(function (p) { return h('li', { text: (p.member ? p.member + ': ' : '') + p.text }); }))));
    }
    var fr = L().findingRows(a);
    box.append(h('h4', { class: 'wf-sub', text: 'Path findings' }));
    box.append(fr.length ? tbl('Path findings', ['Severity', 'Code', 'Entity', 'Message'], fr.map(function (f) {
      return h('tr', null, h('td', null, badge(f.tone, f.severity)), h('td', { class: 'mono', text: f.code }), h('td', { text: f.entity }), h('td', { text: f.message }));
    })) : h('p', { class: 'reason', text: 'No path findings.' }));
    var jr = L().jointRows(a);
    box.append(h('h4', { class: 'wf-sub', text: 'Implied joints' }));
    box.append(jr.length ? tbl('Implied joints', ['Joint', 'Kind', 'Members (a, b)', 'Angle'], jr.map(function (j) {
      return h('tr', { 'data-joint': j.id }, h('td', { class: 'mono', text: j.id }), h('td', { text: j.kind + (j.collinear ? ' (collinear)' : '') }), h('td', { text: j.a + ' → ' + j.b }), h('td', { class: 'num', text: j.angle }));
    })) : h('p', { class: 'reason', text: 'No joints were implied by the member paths.' }));
    var groups = L().groupsText(a), ends = L().freeEndText(a);
    box.append(h('dl', { class: 'wf-dl' },
      h('dt', { text: 'Groups' }), h('dd', { id: 'wf-prof-groups', text: groups.length ? groups.map(function (g, i) { return (i + 1) + ': ' + g; }).join(' · ') : 'none' }),
      h('dt', { text: 'Free ends' }), h('dd', { id: 'wf-prof-free', text: ends.length ? ends.join(', ') : 'none' })));
    var tr = L().trimRows(a);
    box.append(h('h4', { class: 'wf-sub', text: 'Trim per member' }));
    if (!tr.length) box.append(h('p', { class: 'reason', text: 'No trims: the plan has no members to lay out.' }));
    else {
      box.append(tbl('Trim per member', ['Member', 'Centerline length', 'Finished length', 'Overall length', 'End 1 (start)', 'End 2 (end)'], tr.map(function (t) {
        function endCell(e) {
          if (!e) return h('td', { text: 'unknown' });
          return h('td', { class: 'wf-endc' }, h('span', { text: e.treatment }),
            h('span', { class: 'reason', text: ' trim ' + e.trim + ' · cut angle ' + e.angle + (e.against ? ' · against ' + e.against : '') }), e.note ? h('span', { class: 'reason wf-pnote', text: e.note }) : null);
        }
        return h('tr', { 'data-trim': t.instance },
          h('th', { scope: 'row', text: t.instance + (t.member ? ' (' + t.member + ')' : '') }), h('td', { class: 'num wf-centerline', text: t.centerline }),
          h('td', { class: 'num wf-finished', text: t.finished }), h('td', { class: 'num wf-overall', text: t.overall }), endCell(t.ends[0]), endCell(t.ends[1]));
      })));
    }
    box.append(h('p', { class: 'reason wf-conv', id: 'wf-prof-convention' }, h('strong', { text: 'Trim convention: ' }), a.convention || 'not reported by the server'));
    var cl = L().cutListRows(a);
    box.append(h('div', { class: 'wf-bar2' }, h('h4', { class: 'wf-sub', text: 'Cut list preview' }),
      h('button', { class: 'btn secondary sm', type: 'button', id: 'wf-prof-csv', disabled: a.cut_list_csv ? null : true, 'aria-describedby': 'wf-prof-csv-why', onclick: downloadCsv }, icon('download', 14), 'Download CSV'),
      h('span', { id: 'wf-prof-csv-why', class: 'reason', text: a.cut_list_csv ? 'Built in the browser from the server\'s cut_list_csv.' : 'The server returned no cut list.' })));
    box.append(cl.length ? tbl('Cut list preview', ['Item', 'Description', 'Material', 'Qty', 'Finished length', 'Overall length', 'End A', 'End B', 'Mass', 'Members'], cl.map(function (r) {
      return h('tr', { 'data-cut': r.item }, h('td', { class: 'mono', text: r.item }), h('td', { text: r.description }), h('td', { text: r.material }), h('td', { class: 'num', text: String(r.quantity) }),
        h('td', { class: 'num', text: r.finished }), h('td', { class: 'num', text: r.overall }), h('td', { text: r.endA }), h('td', { text: r.endB }),
        h('td', { class: 'num', title: r.massNote || null, text: r.mass }), h('td', { class: 'wf-ev', text: r.members }));
    })) : h('p', { class: 'reason', text: 'The cut list is empty.' }));
    if (L().cutListRows(a).every(function (r) { return r.mass === 'unknown'; }) && cl.length) box.append(h('p', { class: 'reason', id: 'wf-prof-massnote', text: 'Mass is unknown: no density was given. Enter a density above to compute it; none is assumed.' }));
  }
  function downloadCsv() {
    var a = S.analysis; if (!a || !a.cut_list_csv) return;
    var blob = new Blob([a.cut_list_csv], { type: 'text/csv;charset=utf-8' }), url = URL.createObjectURL(blob);
    var link = h('a', { href: url, download: L().csvFilename(S.plan), hidden: true }); document.body.append(link); link.click(); link.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 2000);
    if (McA.toast) McA.toast.show('Cut list CSV downloaded.', 'ok');
  }

  function useRunPlan() {
    var a = runPlanArtifact(); if (!a) return;
    McA.asmapi.text(a.url).then(function (t) {
      var p = L().parsePlan(t);
      if (p.error) { S.anErr = p.error; paintResult(); return; }
      setPlan(p.ir, a.name || 'run plan'); analyze();
    }, function (e) { S.anErr = (e && (e.detail || e.message)) || 'The run plan could not be fetched.'; paintResult(); });
  }

  function build() {
    R.units = h('select', { class: 'input-c', id: 'wf-prof-units', 'aria-label': 'Profile catalog units', onchange: function () { S.units = R.units.value; loadProfiles(); } },
      h('option', { value: 'inch', text: 'inch' }), h('option', { value: 'mm', text: 'mm' }));
    R.cat = h('div', { id: 'wf-prof-catalog' });
    R.text = h('textarea', { class: 'input-c wf-plan', id: 'wf-prof-plan', rows: 6, spellcheck: 'false', placeholder: '{ "members": [...], "instances": [...], "joints": [...] }', oninput: function () { S.text = R.text.value; } });
    R.file = h('input', { type: 'file', id: 'wf-prof-file', class: 'dz-input', accept: '.json,application/json', 'aria-label': 'Load a weldment plan file', onchange: function () {
      var f = R.file.files && R.file.files[0]; R.file.value = ''; if (!f) return;
      f.text().then(function (t) { var p = L().parsePlan(t); if (p.error) { S.anErr = p.error; S.analysis = null; paintResult(); return; } setPlan(p.ir, f.name); analyze(); });
    } });
    R.density = h('input', { class: 'input-c wf-density', id: 'wf-prof-density', type: 'text', inputmode: 'decimal', autocomplete: 'off', 'aria-describedby': 'wf-prof-density-help wf-prof-density-err', placeholder: 'optional, e.g. 7850', oninput: function () { S.density = R.density.value; } });
    R.densityErr = h('span', { class: 'wf-form-err', id: 'wf-prof-density-err', role: 'alert' });
    R.go = h('button', { class: 'btn secondary', type: 'button', id: 'wf-prof-analyze', onclick: analyze }, icon('refresh', 16), 'Analyse layout');
    R.useRun = h('button', { class: 'btn secondary', type: 'button', id: 'wf-prof-userun', 'aria-describedby': 'wf-prof-userun-why', onclick: function () { if (!R.useRun.disabled) useRunPlan(); } }, icon('file', 16), 'Use selected run\'s plan');
    R.useRunWhy = h('span', { id: 'wf-prof-userun-why', class: 'reason' });
    R.result = h('div', { id: 'wf-prof-result', 'aria-live': 'polite' });
    var open = !!McA.persist.get(OPEN_KEY, false);
    R.root = h('details', { class: 'wf-prof wf-bar', id: 'wf-prof', open: open ? true : null },
      h('summary', { class: 'wf-prof-sum' }, h('span', { class: 'wf-prof-t', text: 'Profiles and layout' }), h('span', { class: 'reason', text: ' Profile catalog, joints, trims and cut-list preview (read-only, no cost)' })),
      h('div', { class: 'wf-prof-body' },
        h('div', { class: 'wf-bar-row' }, h('div', { class: 'fld inline' }, h('label', { for: 'wf-prof-units', text: 'Units' }), R.units)),
        R.cat,
        h('div', { class: 'wf-prof-plan' },
          h('div', { class: 'wf-bar-row' }, h('label', { class: 'btn secondary', for: 'wf-prof-file' }, icon('upload', 16), 'Load plan file'), R.file, R.useRun, R.useRunWhy),
          h('div', { class: 'fld' }, h('label', { for: 'wf-prof-plan', text: 'Weldment plan (JSON)' }), R.text),
          h('div', { class: 'wf-bar-row' },
            h('div', { class: 'fld inline' }, h('label', { for: 'wf-prof-density', text: 'Density (kg/m3), optional' }), R.density),
            R.go, R.densityErr),
          h('p', { class: 'reason', id: 'wf-prof-density-help', text: 'Without a density the mass shows as unknown. No density is assumed.' })),
        R.result));
    R.root.addEventListener('toggle', function () {
      McA.persist.set(OPEN_KEY, R.root.open);
      if (R.root.open && !S.profiles && !S.loading) loadProfiles();
    });
    paintResult(); renderRunPlanBtn();
    if (open) loadProfiles();
    if (McA.weld && McA.weld.on) McA.weld.on(function (_, reason) { if (reason === 'snap' || reason === 'select') renderRunPlanBtn(); });
    return R.root;
  }

  McA.weldprofiles = { build: build, debug: function () { return { units: S.units, profiles: S.profiles && S.profiles.length, analysed: !!S.analysis }; } };
})();
