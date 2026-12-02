/* McA.weldtables: DOM renderers shared by the Weldments workspace (bottom panel) and the Weldment Pipeline Results page.
   Each takes the run snapshot (docs/weldments/API.md) and returns a node. Rules (what to show, what is "unavailable") live in weldview.js. */
(function () {
  'use strict';
  var McA = (window.McA = window.McA || {});
  var h = function () { return McA.dom.h.apply(null, arguments); };
  var icon = function (n, s) { return McA.icons.get(n, s || 16); };
  var V = function () { return McA.weldview; };

  function table(cols, rows, opts) {
    opts = opts || {};
    return h('div', { class: 'tbl-wrap wf-tbl' }, h('table', { class: 'tbl', 'aria-label': opts.label || null },
      h('thead', null, h('tr', null, cols.map(function (c) { return h('th', { scope: 'col', text: c }); }))), h('tbody', null, rows)));
  }
  function pill(tone, text, ic) { return h('span', { class: 'badge-c ' + tone }, ic ? icon(ic, 12) : null, h('span', { text: text })); }
  function empty(t, d) { return h('div', { class: 'wf-empty' }, h('p', { class: 'empty-t', text: t }), d ? h('p', { class: 'reason', text: d }) : null); }

  function joints(s, opts) {
    opts = opts || {};
    if (!s || !(s.joints || []).length) return empty('No joints yet', s ? 'No joints were recorded for this revision.' : 'Run the pipeline to extract the joints.');
    var rows = s.joints.map(function (j) {
      var miss = V().weldMissing(j.weld), ev = V().evidenceText(j.evidence), pg = V().evidencePage(j.evidence);
      return h('tr', { 'data-joint': j.id }, h('td', { class: 'mono', text: j.id }), h('td', { text: j.a + ' ↔ ' + j.b }), h('td', { text: j.type || 'unspecified' }),
        h('td', null, h('span', { text: V().weldText(j.weld) }), miss.length && j.weld ? h('span', { class: 'reason', text: ' · not stated: ' + miss.join(', ') }) : null),
        h('td', null, pill(j.status === 'pass' || j.status === 'built' ? 'ok' : j.status === 'fail' || j.status === 'failed' ? 'err' : 'steel', j.status || 'pending')),
        h('td', { class: 'wf-ev' }, ev ? (opts.onEvidence && pg ? h('button', { class: 'wf-link', type: 'button', onclick: function () { opts.onEvidence(pg, ev); }, text: ev }) : ev) : 'no evidence recorded'));
    });
    return h('div', null, h('p', { class: 'reason wf-note', text: 'Weld values appear only as the drawing states them; none are assumed. Contact between members is not a weld, and nothing here implies weld strength.' }),
      table(['Joint', 'Members', 'Joint type', 'Weld', 'Status', 'Evidence'], rows, { label: 'Weld joints' }));
  }

  function cutlist(s, view, setView) {
    if (!s || !(s.cut_list || []).length) return empty('No cut list yet', s ? 'The cut list is written when verification runs.' : 'Run the pipeline to produce a cut list.');
    var grouped = view === 'grouped';
    var data = grouped ? V().groupCutList(s.cut_list) : s.cut_list.map(function (r) { return { row: r, quantity: r.quantity, members: r.members || [], status: r.status }; });
    var rows = data.map(function (g) {
      var r = g.row, un = V().unresolvedFields(r);
      return h('tr', null, h('td', { text: r.description || ((r.profile || '') + ' ' + (r.size || '')).trim() || 'unspecified' }), h('td', { text: (r.profile || 'unspecified') + (r.size ? ' ' + r.size : '') }),
        h('td', { text: r.material || 'unspecified' }), h('td', { class: 'num', text: String(g.quantity) }), h('td', { class: 'num', text: V().lengthText(r.finished_length, r.units) }),
        h('td', { class: 'num', text: V().lengthText(r.raw_length, r.units) }),
        h('td', { text: r.angles === null || r.angles === undefined || r.angles === '' ? 'not stated' : (typeof r.angles === 'object' ? JSON.stringify(r.angles) : String(r.angles)) }),
        h('td', { class: 'wf-ev', text: g.members.join(', ') }),
        h('td', null, un.length ? h('span', { class: 'reason', text: 'unresolved: ' + un.join(', ') }) : pill(g.status === 'fail' ? 'err' : 'ok', g.status || 'ok')));
    });
    var total = V().cutListTotal(s.cut_list), expected = (s.members || []).length;
    var seg = h('div', { class: 'seg-c wf-seg', role: 'group', 'aria-label': 'Cut list view' },
      [['grouped', 'Grouped'], ['instance', 'By instance']].map(function (o) { return h('button', { type: 'button', 'aria-pressed': String(view === o[0]), text: o[1], onclick: function () { setView(o[0]); } }); }));
    return h('div', null, h('div', { class: 'wf-bar2' }, seg, h('span', { class: 'reason', id: 'wf-cut-total', text: 'Total quantity ' + total + (expected ? ' · members in plan ' + expected + (total === expected ? ' (match)' : ' (MISMATCH)') : '') })),
      table(['Description', 'Profile', 'Material', 'Qty', 'Finished length', 'Raw stock', 'End angles', 'Members', 'Status'], rows, { label: 'Cut list' }));
  }

  function checksTable(checks, opts) {
    opts = opts || {};
    var rows = V().sortChecks(checks).map(function (c) {
      var ev = V().evidenceText(c.evidence) || c.explanation || '', pg = V().evidencePage(c.evidence);
      return h('tr', { 'data-check': c.id }, h('td', null, pill(V().checkTone(c.status), V().checkWord(c.status))), h('td', { text: c.severity || '' }), h('td', { text: c.entity || '' }),
        h('td', { text: c.expected === null || c.expected === undefined ? 'n/a' : String(c.expected) }), h('td', { text: c.observed === null || c.observed === undefined ? 'unavailable' : String(c.observed) }),
        h('td', { text: (c.units || '') + (c.tol !== null && c.tol !== undefined ? ' ±' + c.tol : '') }),
        h('td', { class: 'wf-ev' }, ev ? (opts.onEvidence && pg ? h('button', { class: 'wf-link', type: 'button', onclick: function () { opts.onEvidence(pg, ev); }, text: ev }) : ev) : ''));
    });
    return rows.length ? table(['Result', 'Severity', 'Entity', 'Expected', 'Observed', 'Units / tol', 'Evidence'], rows, { label: opts.label || 'Validation checks' }) : empty('No checks recorded', '');
  }
  function validation(s, opts) {
    if (!s || !s.validation) return empty('Not verified yet', s ? 'Verification has not produced results for this revision.' : 'Run the pipeline to verify the model.');
    var v = s.validation, sc = V().scoreText(v), cnt = V().checkCounts(v.checks);
    var head = h('div', { class: 'wf-vsum' },
      h('div', { class: 'rv-card wf-card' }, h('span', { class: 'chip-k', text: 'Score' }), h('strong', { text: sc.label }), h('span', { class: 'reason', text: sc.coverage + (sc.note ? ' · ' + sc.note : '') })),
      h('div', { class: 'rv-card wf-card' }, h('span', { class: 'chip-k', text: 'Checks' }), h('strong', { text: cnt.pass + ' pass · ' + cnt.fail + ' fail · ' + cnt.unknown + ' unknown' }),
        h('span', { class: 'reason', text: cnt.critical_open ? cnt.critical_open + ' critical check(s) not passed' : 'No critical check open' })));
    return h('div', null, head, checksTable(v.checks, opts));
  }

  function logs(state, entries, setState, opts) {
    opts = opts || {};
    var list = h('ol', { class: 'wf-log mono', 'aria-label': 'Run events', tabindex: '0' }), n = h('span', { class: 'reason', id: 'wf-log-n' });
    function paint() {
      var shown = V().filterLogs(entries(), state.sev, state.q);
      list.replaceChildren();
      if (!shown.length) list.append(h('li', { class: 'reason', text: entries().length ? 'No log lines match.' : 'No events were recorded for this revision.' }));
      shown.forEach(function (e) { list.append(h('li', { 'data-sev': e.sev }, h('time', { text: (e.ts || '').slice(11, 19) }), h('span', { class: 'wf-sev', text: e.sev }), h('span', { text: ' ' + V().stripSecrets(e.text) }))); });
      n.textContent = shown.length + ' of ' + entries().length + ' lines';
      list.scrollTop = list.scrollHeight;
    }
    var q = h('input', { class: 'input-c wf-search', type: 'search', id: 'wf-log-q', placeholder: 'Search log', 'aria-label': 'Search log', value: state.q, oninput: function (e) { state.q = e.target.value; setState(); paint(); } });
    var sev = h('select', { class: 'input-c vp-sel', id: 'wf-log-sev', 'aria-label': 'Filter by severity', onchange: function (e) { state.sev = e.target.value; setState(); paint(); } },
      ['all', 'error', 'warn', 'info'].map(function (k) { return h('option', { value: k, text: k === 'all' ? 'All severities' : k }); }));
    sev.value = state.sev;
    var copy = h('button', { class: 'btn secondary sm', type: 'button', id: 'wf-log-copy', onclick: function () {
      var txt = V().filterLogs(entries(), state.sev, state.q).map(function (e) { return e.ts + ' ' + e.sev + ' ' + V().stripSecrets(e.text); }).join('\n');
      McA.util.copyText(txt).then(function (ok) { if (McA.toast) McA.toast.show(ok ? 'Log copied.' : 'Copy failed.', ok ? 'ok' : 'err'); });
    } }, icon('copy', 14), 'Copy');
    var node = h('div', null, h('div', { class: 'wf-bar2' }, q, sev, copy, n), list);
    node.repaint = paint; paint();
    return node;
  }

  /* The missing-specification form (Weldments banner and Results > Must Need Specs). Nothing is defaulted: each control is empty,
     a reason is required, and compound IR paths get one control per patchable leaf (see weldview.fieldControls).
     st = {vals:{}, why:'', err:''} (kept by the page); o = {id, whyId, goId, inputPrefix, busy(), submit(patches) -> Promise, rerender()}. */
  function needsForm(items, st, o) {
    var form = h('form', { class: 'wf-need', id: o.id, 'aria-label': 'Missing specifications' }), n = 0;
    items.forEach(function (it) {
      var ev = V().evidenceText(it.evidence);
      var box = h('div', { class: 'wf-need-f' }, h('span', { class: 'wf-need-q', text: it.question || it.field_path }));
      V().fieldControls(it).forEach(function (c) {
        function set(k, v) { if (c.kind === 'profile') { st.vals[c.key] = st.vals[c.key] || {}; st.vals[c.key][k] = v; } else st.vals[c.key] = v; }
        function inp(label, k, ph) {
          var id = o.inputPrefix + (n++), cur = c.kind === 'profile' ? ((st.vals[c.key] || {})[k] || '') : (st.vals[c.key] || '');
          return h('div', { class: 'wf-need-c' }, h('label', { for: id, text: label }),
            h('input', { class: 'input-c', id: id, type: 'text', autocomplete: 'off', placeholder: ph || '', value: cur, 'data-path': c.path, 'data-part': k || '', oninput: function (e) { set(k, e.target.value); } }));
        }
        if (c.kind === 'units') {
          var id = o.inputPrefix + (n++), sel = h('select', { class: 'input-c', id: id, 'data-path': c.path, 'aria-label': 'Units', onchange: function (e) { st.vals[c.key] = e.target.value; } },
            h('option', { value: '', text: 'Choose…' }), h('option', { value: 'inch', text: 'inch' }), h('option', { value: 'mm', text: 'mm' }));
          sel.value = st.vals[c.key] || '';
          box.append(h('div', { class: 'wf-need-c' }, h('label', { for: id, text: c.label }), sel));
        } else if (c.kind === 'profile') {
          box.append(h('div', { class: 'wf-need-row' }, inp('Standard', 'standard', 'e.g. ansi inch'), inp('Shape', 'shape', 'e.g. square tube'), inp('Size', 'size', 'e.g. 3 x 3 x 0.25')));
        } else if (c.kind === 'vector') box.append(inp(c.label, '', 'x, y, z'));
        else box.append(inp(c.label === it.question ? 'Value' : c.label, '', ''));
      });
      box.append(h('span', { class: 'reason', text: it.field_path + (ev ? ' · evidence: ' + ev : '') }));
      form.append(box);
    });
    form.append(h('div', { class: 'wf-need-f' }, h('label', { for: o.whyId, text: 'Reason / source for these values (required)' }),
      h('input', { class: 'input-c', id: o.whyId, type: 'text', autocomplete: 'off', value: st.why, oninput: function (e) { st.why = e.target.value; } })));
    if (st.err) form.append(h('p', { class: 'wf-form-err', role: 'alert', text: st.err }));
    form.append(h('div', { class: 'acts' }, h('button', { class: 'btn', type: 'submit', id: o.goId, disabled: o.busy && o.busy() ? true : null, text: 'Submit and create new revision' })));
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var r = V().needsInputPatches(items, st.vals, st.why);
      if (r.errors.length) { st.err = r.errors.join(' '); o.rerender(); return; }
      if (!r.patches.length) { st.err = 'Enter at least one value.'; o.rerender(); return; }
      if (!String(st.why).trim()) { st.err = 'Give a reason for the values.'; o.rerender(); return; }
      st.err = '';
      o.submit(r.patches).then(function () { st.vals = {}; st.why = ''; st.err = ''; }, function (msg) { st.err = msg; o.rerender(); });
    });
    return form;
  }

  McA.weldtables = { table: table, pill: pill, empty: empty, joints: joints, cutlist: cutlist, checksTable: checksTable, validation: validation, logs: logs, needsForm: needsForm };
})();
