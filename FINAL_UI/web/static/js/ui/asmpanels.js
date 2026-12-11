/* McA.asmpanels: read-only DOM renderers for the Assembly Design workspace and results. Each takes a view model (built by pages/assembly.js
   from the live analysis of the draft or from a run snapshot, docs/assembly/API.md) and returns a node. Rules live in logic/asmview.js.
   Every value shown comes from the API; nothing is estimated here. All text goes through textContent (XSS-safe). */
(function () {
  'use strict';
  var McA = (window.McA = window.McA || {});
  var h = function () { return McA.dom.h.apply(null, arguments); };
  var icon = function (n, s) { return McA.icons.get(n, s || 16); };
  var V = function () { return McA.asmview; };

  function pill(tone, text, ic) { return h('span', { class: 'badge-c ' + tone }, ic ? icon(ic, 12) : null, h('span', { text: text })); }
  function empty(t, d) { return h('div', { class: 'wf-empty' }, h('p', { class: 'empty-t', text: t }), d ? h('p', { class: 'reason', text: d }) : null); }
  function table(caption, cols, rows, cls) {
    return h('div', { class: 'tbl-wrap wf-tbl' }, h('table', { class: 'tbl ' + (cls || '') },
      h('caption', { class: 'sr-only', text: caption }),
      h('thead', null, h('tr', null, cols.map(function (c) { return h('th', { scope: 'col', text: c }); }))), h('tbody', null, rows)));
  }
  function ep(e) { return e && e.instance ? e.instance + '.' + e.ref : '—'; }

  /* Component tree: the assembly, its instances and the solver status of each (native result appended after a run). */
  function tree(vm) {
    if (!vm.instances.length) return empty('No instances yet', 'Add components and instances in the setup panel.');
    var counts = V().instanceCounts(vm.instances);
    var items = vm.instances.map(function (i) {
      var st = V().instanceStatus(i.status), nat = i.native;
      return h('li', { class: 'asm-node', 'data-inst-node': i.id },
        h('span', { class: 'asm-node-ic', 'aria-hidden': 'true' }, icon('cube', 16)),
        h('span', { class: 'asm-node-id mono', text: i.id }),
        h('span', { class: 'reason', text: i.component + (i.config ? ' · ' + i.config : '') + (counts[i.component] > 1 ? ' · ×' + counts[i.component] + ' in assembly' : '') }),
        pill(st.tone, st.label),
        i.fixed ? pill('steel', 'Grounded') : null,
        nat ? pill(nat.status === 'ok' || nat.status === 'placed' ? 'ok' : 'steel', 'SolidWorks: ' + nat.status + (typeof nat.delta_mm === 'number' ? ' (Δ ' + V().fmtNum(nat.delta_mm, 3) + ' mm)' : '')) : null);
    });
    return h('div', { class: 'asm-tree-wrap' }, h('p', { class: 'asm-root' }, icon('layers', 16), h('strong', { text: vm.title || 'Assembly' })),
      h('ul', { class: 'asm-tree', 'aria-label': 'Component tree' }, items));
  }

  /* Mate status table plus the reason text the API gave for each mate. */
  function mates(vm) {
    if (!vm.mates.length) return empty('No mates yet', 'Mates are what position and constrain the instances.');
    var rows = vm.mates.map(function (m) {
      var st = V().mateStatus(m.status), nat = V().nativeMateStatus(m.native && m.native.status);
      var reason = [m.note, m.native && m.native.note].filter(Boolean).join(' · ');
      return h('tr', { 'data-mate-row': m.id },
        h('th', { scope: 'row', class: 'mono', text: m.id }), h('td', { text: m.type }), h('td', { class: 'mono', text: ep(m.a) }), h('td', { class: 'mono', text: m.b ? ep(m.b) : '—' }),
        h('td', null, pill(st.tone, st.label), nat ? [' ', pill(nat.tone, nat.label)] : null),
        h('td', { class: 'num', text: typeof m.removes_dof === 'number' ? String(m.removes_dof) : '—' }), h('td', { class: 'wf-ev', text: reason || '' }));
    });
    return table('Mate status', ['Mate', 'Type', 'A', 'B', 'Status', 'DOF removed', 'Reason'], rows);
  }

  /* Conflicts and redundancy, each with the API's reason text. */
  function conflicts(vm) {
    var s = vm.solve; if (!s) return null;
    var items = [];
    (s.conflicts || []).forEach(function (id) { items.push({ tone: 'err', word: 'Conflicting', id: id, why: (s.mates && s.mates[id] && s.mates[id].note) || 'This mate cannot be satisfied together with the others.' }); });
    (s.redundant || []).forEach(function (id) { items.push({ tone: 'warn', word: 'Redundant', id: id, why: (s.mates && s.mates[id] && s.mates[id].note) || 'This mate repeats constraints that earlier mates already apply.' }); });
    (s.notes || []).forEach(function (n) { items.push({ tone: 'steel', word: 'Note', id: '', why: n }); });
    if (!items.length) return h('p', { class: 'reason', id: 'asm-conflicts-none', text: 'No conflicting or redundant mates.' });
    return h('ul', { class: 'asm-conflicts', id: 'asm-conflicts', 'aria-label': 'Conflicts and redundancy' }, items.map(function (i) {
      return h('li', { 'data-conflict': i.id }, pill(i.tone, i.word), h('strong', { class: 'mono', text: ' ' + i.id + ' ' }), h('span', { text: i.why }));
    }));
  }

  /* Interference: the reference check (volume per pair, unintended vs documented) and the native result when a run produced one. */
  function interference(vm) {
    var rows = V().interferenceRows(vm.interference && vm.interference.reference, vm.interference && vm.interference.unintended), out = h('div', { class: 'asm-intf' });
    if (!rows) out.append(h('p', { class: 'reason', id: 'asm-intf-none', text: 'Reference interference was not computed for this plan (it needs solid geometry for every instance).' }));
    else if (!rows.length) out.append(h('p', { class: 'reason', id: 'asm-intf-none', text: 'No instance pairs overlap or touch in the reference check.' }));
    else out.append(table('Reference interference', ['Pair', 'Overlap volume', 'Result', 'Note'], rows.map(function (r) {
      return h('tr', { 'data-pair': r.a + '|' + r.b, 'data-unintended': String(r.unintended) },
        h('th', { scope: 'row', class: 'mono', text: r.a + ' × ' + r.b }), h('td', { class: 'num', text: r.volume_mm3 === null ? 'unknown' : V().fmtNum(r.volume_mm3, 2) + ' mm³' }),
        h('td', null, pill(r.tone, r.label)), h('td', { class: 'wf-ev', text: r.note }));
    })));
    if (vm.source === 'run') {
      var nat = vm.interference && vm.interference.native;
      out.append(h('p', { class: 'reason', id: 'asm-intf-native' }, h('strong', { text: 'SolidWorks interference check: ' }), V().nativeInterferenceText(nat)));
      if (nat && (nat.pairs || []).length) out.append(table('Native interference pairs', ['Components', 'Volume'], nat.pairs.map(function (p) {
        return h('tr', null, h('td', { class: 'mono', text: (p.components || []).join(' × ') }), h('td', { class: 'num', text: typeof p.volume_mm3 === 'number' ? V().fmtNum(p.volume_mm3, 2) + ' mm³' : 'unknown' }));
      })));
    }
    return out;
  }

  /* BOM with quantities, configuration, kind and mass ("unknown" when the source gave none). */
  function bom(vm, onCsv) {
    var rows = V().bomRows(vm.bom);
    if (!rows.length) return empty('No BOM yet', 'The BOM is derived from the instances.');
    var csv = vm.bomCsvUrl
      ? h('a', { class: 'btn secondary sm', id: 'asm-bom-csv', href: vm.bomCsvUrl, download: '' }, icon('download', 14), 'Download BOM (CSV)')
      : h('button', { class: 'btn secondary sm', type: 'button', id: 'asm-bom-csv', onclick: onCsv }, icon('download', 14), 'Download BOM (CSV)');
    var total = rows.reduce(function (a, r) { return a + (typeof r.quantity === 'number' ? r.quantity : 0); }, 0);
    return h('div', null,
      h('div', { class: 'wf-bar2' }, csv, h('span', { class: 'reason', text: vm.bomCsvUrl ? 'CSV artifact published by the run.' : 'CSV built in the browser from the draft analysis (a run publishes its own).' }),
        h('span', { class: 'reason', id: 'asm-bom-total', text: 'Total quantity ' + total })),
      table('Bill of materials', ['Item', 'Component', 'Name', 'Config', 'Kind', 'Qty', 'Mass each', 'Total mass'], rows.map(function (r) {
        return h('tr', { 'data-bom': r.component, class: r.level ? 'asm-sub' : null },
          h('td', { class: 'num', text: String(r.item === undefined ? '' : r.item) }), h('th', { scope: 'row', class: 'mono', text: (r.level ? '↳ ' : '') + r.component }), h('td', { text: r.name }), h('td', { text: r.config || 'default' }),
          h('td', { text: r.kind }), h('td', { class: 'num', text: String(r.quantity) }), h('td', { class: 'num', text: r.mass }), h('td', { class: 'num', text: r.total }));
      })));
  }

  function checks(snap) {
    var v = snap && snap.validation;
    if (!v) return empty('Not verified yet', snap ? 'Verification has not produced results for this revision.' : 'Run the assembly to verify it.');
    var cnt = V().checkCounts(v.checks), rows = V().sortChecks(v.checks).map(function (c) {
      return h('tr', { 'data-check': c.id },
        h('td', null, pill(V().checkTone(c.status), V().checkWord(c.status))), h('td', { text: c.severity || '' }), h('th', { scope: 'row', text: c.entity || c.id }),
        h('td', { text: c.expected === null || c.expected === undefined ? 'n/a' : String(c.expected) }), h('td', { text: c.observed === null || c.observed === undefined ? 'unavailable' : String(c.observed) }),
        h('td', { text: (c.units || '') + (c.tol !== null && c.tol !== undefined ? ' ±' + c.tol : '') }), h('td', { class: 'wf-ev', text: V().stripSecrets(typeof c.evidence === 'string' ? c.evidence : (c.evidence ? JSON.stringify(c.evidence) : '')) }));
    });
    return h('div', null,
      h('p', { class: 'wf-sum', id: 'asm-check-sum', text: cnt.pass + ' pass · ' + cnt.fail + ' fail · ' + cnt.unknown + ' unknown' + (cnt.not_applicable ? ' · ' + cnt.not_applicable + ' not applicable' : '') + (v.state ? ' · validation ' + v.state : '') }),
      (v.reasons || []).length ? h('ul', { class: 'wf-list' }, v.reasons.map(function (r) { return h('li', { text: V().stripSecrets(typeof r === 'string' ? r : JSON.stringify(r)) }); })) : null,
      rows.length ? table('Validation checks', ['Result', 'Severity', 'Entity', 'Expected', 'Observed', 'Units / tol', 'Evidence'], rows) : empty('No checks recorded', ''));
  }

  function artifacts(snap) {
    if (!snap) return empty('No run selected', 'Run the assembly to publish artifacts.');
    var rows = V().artifactRows(snap).map(function (r) {
      var a = r.artifact;
      return h('tr', { 'data-artifact': r.kind },
        h('th', { scope: 'row', text: r.label }),
        h('td', null, a ? [pill(a.final ? 'ok' : 'steel', a.final ? 'final' : (a.preview ? 'preview' : 'published'))] : pill('steel', 'not available')),
        h('td', { class: 'num', text: a && typeof a.size === 'number' ? Math.round(a.size / 1024 * 10) / 10 + ' KB' : '' }),
        h('td', null, r.url ? h('a', { class: 'btn secondary sm', href: r.url, download: '', 'data-dl': r.kind }, icon('download', 14), 'Download') : h('span', { class: 'reason', text: r.reason })));
    });
    return table('Run artifacts', ['Artifact', 'State', 'Size', 'Download'], rows);
  }

  /* needs_input: each missing field with the backend question and a "fix in the editor" focus link. */
  function needs(snap, onFocus) {
    var items = (snap && snap.needs_input) || [];
    if (!items.length) return empty('Nothing is missing', 'The run is not waiting for input.');
    return h('ul', { class: 'wf-list asm-needs', id: 'asm-needs' }, items.map(function (n) {
      var t = V().focusTarget(n.field_path);
      return h('li', { 'data-field': n.field_path }, h('strong', { class: 'mono', text: n.field_path + ' ' }), h('span', { text: n.question || '' }), ' ',
        h('button', { class: 'wf-link', type: 'button', onclick: function () { onFocus(t, n.field_path); } }, t ? 'Fix in the editor' : 'Open the editor'));
    }));
  }

  function warnings(snap) {
    var w = ((snap && snap.warnings) || []).map(V().stripSecrets);
    var err = snap && snap.error ? V().stripSecrets(typeof snap.error === 'string' ? snap.error : (snap.error.message || JSON.stringify(snap.error))) : '';
    if (!w.length && !err) return empty('No warnings', '');
    return h('div', null, err ? h('p', { class: 'wf-form-err', role: 'alert', text: err }) : null, w.length ? h('ul', { class: 'wf-list', id: 'asm-warnings' }, w.map(function (x) { return h('li', { text: x }); })) : null);
  }

  function log(entries, state, setState) {
    var list = h('ol', { class: 'wf-log mono', 'aria-label': 'Run events', tabindex: '0' });
    function paint() {
      list.replaceChildren();
      var shown = entries().filter(function (e) { return state.sev === 'all' || e.sev === state.sev; });
      if (!shown.length) list.append(h('li', { class: 'reason', text: entries().length ? 'No log lines match.' : 'No events were recorded for this revision.' }));
      shown.forEach(function (e) { list.append(h('li', { 'data-sev': e.sev }, h('time', { text: (e.ts || '').slice(11, 19) }), h('span', { class: 'wf-sev', text: e.sev }), h('span', { text: ' ' + e.text }))); });
      list.scrollTop = list.scrollHeight;
    }
    var sev = h('select', { class: 'input-c vp-sel', 'aria-label': 'Filter log by severity', onchange: function (e) { state.sev = e.target.value; setState(); paint(); } },
      ['all', 'error', 'warn', 'info'].map(function (k) { return h('option', { value: k, text: k === 'all' ? 'All severities' : k }); }));
    sev.value = state.sev;
    var node = h('div', null, h('div', { class: 'wf-bar2' }, sev), list); node.repaint = paint; paint();
    return node;
  }

  McA.asmpanels = { pill: pill, empty: empty, table: table, tree: tree, mates: mates, conflicts: conflicts, interference: interference, bom: bom, checks: checks, artifacts: artifacts, needs: needs, warnings: warnings, log: log };
})();
