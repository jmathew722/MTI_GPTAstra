/* McA.asmeditor: the setup panel of Assembly Design: components (library browser, configuration, instance counts), instances (grounded, position,
   rotation preset) and mates (type, endpoints picked from each component's references, alignment, offset / angle). It edits the draft AssemblyIR
   held by the page (ctx.getIr()) in place and calls ctx.onChange(structural). Findings from the analysis are shown inline next to the offending row
   (paintMessages). Ids are read-only (renaming would silently break mates). Presentation and validation rules: logic/asmview.js. */
(function () {
  'use strict';
  var McA = (window.McA = window.McA || {});
  var h = function () { return McA.dom.h.apply(null, arguments); };
  var icon = function (n, s) { return McA.icons.get(n, s || 16); };
  var V = function () { return McA.asmview; };
  var P = function () { return McA.asmpanels; };

  function create(ctx) {
    var R = {}, lib = { open: false, root: 0, sub: '', files: [], truncated: false, filter: '', loading: false, err: '', loaded: false, root_path: '' };

    function ir() { return ctx.getIr(); }
    function changed(structural) { ctx.onChange(!!structural); }
    function idOf(prefix, id, f) { return 'asm-' + prefix + '-' + String(id).replace(/[^A-Za-z0-9_-]/g, '_') + '-' + f; }
    function field(label, id, input) { return h('label', { class: 'sr-only', for: id, text: label }); }

    function numInput(label, id, value, onVal) {
      var inp = h('input', { class: 'input-c asm-num', id: id, type: 'text', inputmode: 'decimal', autocomplete: 'off', 'aria-label': label, value: V().fmtNum(value, 4) || '0' });
      inp.addEventListener('input', function () {
        var n = V().parseNum(inp.value);
        if (n === null) { inp.setAttribute('aria-invalid', 'true'); return; }
        inp.removeAttribute('aria-invalid'); onVal(n);
      });
      return inp;
    }
    function sel(label, id, options, value, onVal, extra) {
      var s = h('select', Object.assign({ class: 'input-c asm-sel', id: id, 'aria-label': label }, extra || {}),
        options.map(function (o) { return h('option', { value: o.value, text: o.label, disabled: o.disabled ? true : null }); }));
      s.value = value;
      s.addEventListener('change', function () { onVal(s.value); });
      return s;
    }
    function rebuildFocus(id) { rebuild(); var el = id && document.getElementById(id); if (el) el.focus(); }

    /* ───────── components ───────── */
    function componentsTable() {
      var m = ir(), counts = V().instanceCounts(m.instances);
      if (!m.components.length) return h('p', { class: 'reason', id: 'asm-comp-empty', text: 'No components yet. Load an example, or add a part from the library.' });
      var rows = m.components.map(function (c) {
        var rm = V().canRemoveComponent(m, c.id), cfgs = c.configs || [], n = counts[c.id] || 0, whyId = idOf('c', c.id, 'rm-why');
        var cfg = cfgs.length ? sel('Configuration of ' + c.id, idOf('c', c.id, 'cfg'), cfgs.map(function (x) { return { value: x, label: x }; }), c.config && cfgs.indexOf(c.config) >= 0 ? c.config : cfgs[0], function (v) { c.config = v; changed(false); }) : h('span', { class: 'reason', text: 'not listed' });
        return h('tr', { 'data-comp': c.id },
          h('th', { scope: 'row', class: 'mono', text: c.id }), h('td', { text: c.name || '' }),
          h('td', null, P().pill(c.source_kind === 'generated' ? 'violet' : 'steel', c.source_kind === 'generated' ? 'generated / example' : c.source_kind)),
          h('td', null, cfg), h('td', { class: 'num', title: 'Reference geometry the mates can use', text: String((c.references || []).length) }),
          h('td', { class: 'num asm-count', 'data-count': c.id, text: String(n) }),
          h('td', { class: 'asm-msg', 'data-msgs': c.id }),
          h('td', { class: 'acts' },
            h('button', { class: 'btn secondary sm', type: 'button', id: idOf('c', c.id, 'add'), onclick: function () {
              var inst = V().newInstance(m, c.id); m.instances.push(inst); changed(true); rebuildFocus(idOf('i', inst.id, 'x'));
            } }, icon('plus', 14), 'Add instance'),
            h('button', { class: 'ibtn', type: 'button', id: idOf('c', c.id, 'rm'), 'aria-label': 'Remove component ' + c.id, 'aria-disabled': rm.ok ? 'false' : 'true', 'aria-describedby': rm.ok ? null : whyId, title: rm.ok ? 'Remove component' : rm.reason, onclick: function () {
              if (!rm.ok) { if (McA.toast) McA.toast.show(rm.reason, 'warn'); return; }
              m.components = m.components.filter(function (x) { return x.id !== c.id; }); changed(true); rebuildFocus('asm-lib-toggle');
            } }, icon('trash', 16)), rm.ok ? null : h('span', { class: 'sr-only', id: whyId, text: rm.reason })));
      });
      return P().table('Components', ['Component', 'Name', 'Source', 'Configuration', 'References', 'Instances', 'Findings', ''], rows, 'asm-edit');
    }

    function loadLibrary() {
      lib.loading = true; lib.err = ''; paintLibrary();
      McA.asmapi.library(lib.root, lib.sub).then(function (r) { lib.loading = false; lib.loaded = true; lib.files = r.files || []; lib.truncated = !!r.truncated; lib.root_path = r.root || ''; paintLibrary(); },
        function (e) { lib.loading = false; lib.files = []; lib.err = (e && (e.detail || e.message)) || 'The library could not be listed.'; paintLibrary(); });
    }
    function paintLibrary() {
      var box = R.lib; if (!box) return;
      R.libToggle.setAttribute('aria-expanded', String(lib.open)); box.hidden = !lib.open;
      if (!lib.open) return;
      var roots = (ctx.getCap() && ctx.getCap().roots) || [];
      var f = lib.filter.trim().toLowerCase(), shown = lib.files.filter(function (x) { return !f || x.name.toLowerCase().indexOf(f) >= 0; });
      R.libList.replaceChildren();
      if (lib.loading) R.libList.append(h('li', { class: 'reason', role: 'status', text: 'Listing the library…' }));
      else if (lib.err) R.libList.append(h('li', { class: 'wf-form-err', role: 'alert', text: lib.err }));
      else if (!lib.files.length) R.libList.append(h('li', { class: 'reason', text: lib.loaded ? 'No SolidWorks parts or assemblies were found under this root.' : 'Choose a root and list it.' }));
      else if (!shown.length) R.libList.append(h('li', { class: 'reason', text: 'No file matches the filter.' }));
      shown.slice(0, 200).forEach(function (file) {
        R.libList.append(h('li', { class: 'asm-lib-row', 'data-lib': file.name },
          h('span', { class: 'asm-lib-n' }, h('strong', { text: file.name }), h('span', { class: 'reason', text: ' ' + file.kind + ' · ' + Math.round(file.size / 1024) + ' KB' })),
          h('button', { class: 'btn secondary sm', type: 'button', 'aria-label': 'Add ' + file.name + ' as a component', onclick: function () {
            var c = V().componentFromLibrary(ir(), file); ir().components.push(c); changed(true); rebuild(); if (McA.toast) McA.toast.show(c.id + ' added. Its reference geometry is unknown to the editor.', 'info');
          } }, icon('plus', 14), 'Add')));
      });
      R.libNote.textContent = (lib.truncated ? 'The listing was truncated at 400 files. ' : '') + (shown.length > 200 ? 'Showing the first 200 matches; narrow with the filter. ' : '') + 'A library file brings no reference geometry or configurations into the plan: the server has no probe route yet, so mates to it need references added in the plan JSON.';
      R.libRoot.replaceChildren.apply(R.libRoot, roots.map(function (r, i) { return h('option', { value: String(i), text: r }); }));
      R.libRoot.value = String(lib.root);
    }

    /* ───────── instances ───────── */
    function rotOptions(m) {
      var opts = [{ value: 'x:0', label: 'None (0°)' }];
      V().AXES.forEach(function (a) { [90, 180, 270].forEach(function (d) { opts.push({ value: a + ':' + d, label: d + '° about ' + a.toUpperCase() }); }); });
      if (!V().presetOf(m)) opts.push({ value: 'custom', label: 'Custom (from plan)', disabled: true });
      return opts;
    }
    function instancesTable() {
      var m = ir();
      if (!m.instances.length) return h('p', { class: 'reason', id: 'asm-inst-empty', text: 'No instances yet. Use "Add instance" on a component.' });
      var rows = m.instances.map(function (i) {
        var comp = V().componentById(m, i.component), cfgs = (comp && comp.configs) || [], p = i.pose.position, pre = V().presetOf(i.pose.rotation);
        var cfgOpts = [{ value: '', label: 'Component default' + (comp && comp.config ? ' (' + comp.config + ')' : '') }].concat(cfgs.map(function (x) { return { value: x, label: x }; }));
        if (i.config && cfgs.indexOf(i.config) < 0) cfgOpts.push({ value: i.config, label: i.config + ' (not offered)' });
        return h('tr', { 'data-inst': i.id },
          h('th', { scope: 'row', class: 'mono', text: i.id }),
          h('td', null, sel('Component of ' + i.id, idOf('i', i.id, 'comp'), m.components.map(function (c) { return { value: c.id, label: c.id }; }), i.component, function (v) { i.component = v; i.config = ''; changed(true); rebuildFocus(idOf('i', i.id, 'comp')); })),
          h('td', null, sel('Configuration of ' + i.id, idOf('i', i.id, 'cfg'), cfgOpts, i.config || '', function (v) { i.config = v; changed(false); })),
          h('td', { class: 'asm-center' }, h('input', { type: 'checkbox', id: idOf('i', i.id, 'fixed'), 'aria-label': 'Grounded: ' + i.id, checked: i.fixed ? true : null, onchange: function (e) { i.fixed = e.target.checked; changed(false); } })),
          [0, 1, 2].map(function (k) { return h('td', null, numInput(i.id + ' ' + 'XYZ'[k] + ' (mm)', idOf('i', i.id, 'xyz'[k]), p[k], function (n) { i.pose.position[k] = n; changed(false); })); }),
          h('td', null, sel('Rotation of ' + i.id, idOf('i', i.id, 'rot'), rotOptions(i.pose.rotation), pre ? pre.axis + ':' + pre.deg : 'custom', function (v) { var t = v.split(':'); i.pose.rotation = V().rotationMatrix(t[0], parseInt(t[1], 10)); changed(false); })),
          h('td', { class: 'asm-st', 'data-inst-st': i.id }), h('td', { class: 'asm-msg', 'data-msgs': i.id }),
          h('td', { class: 'acts' }, h('button', { class: 'ibtn', type: 'button', id: idOf('i', i.id, 'rm'), 'aria-label': 'Remove instance ' + i.id, title: 'Remove instance', onclick: function () { removeInstance(i); } }, icon('trash', 16))));
      });
      return P().table('Instances', ['Instance', 'Component', 'Configuration', 'Grounded', 'X (mm)', 'Y (mm)', 'Z (mm)', 'Rotation', 'Status', 'Findings', ''], rows, 'asm-edit');
    }
    function removeInstance(i) {
      var m = ir(), using = V().matesUsing(m, i.id);
      function doRemove() {
        m.instances = m.instances.filter(function (x) { return x.id !== i.id; });
        m.mates = m.mates.filter(function (x) { return using.indexOf(x.id) < 0; });
        changed(true); rebuildFocus('asm-add-mate');
      }
      if (!using.length) { doRemove(); return; }
      McA.dialog.open({ title: 'Remove ' + i.id + '?', body: 'This also removes ' + using.length + ' mate' + (using.length === 1 ? '' : 's') + ' that use it: ' + using.join(', ') + '.', danger: true,
        actions: [{ id: 'cancel', label: 'Keep' }, { id: 'ok', label: 'Remove instance and mates', kind: 'danger' }] }).then(function (a) { if (a === 'ok') doRemove(); });
    }

    /* ───────── mates ───────── */
    function endpointCells(mate, which) {
      var m = ir(), e = mate[which], key = which === 'a' ? 'A' : 'B';
      var instOpts = [{ value: '', label: 'Choose…' }].concat(m.instances.map(function (i) { return { value: i.id, label: i.id }; }));
      var refs = V().referencesOf(m, e.instance), refOpts = [{ value: '', label: e.instance ? (refs.length ? 'Choose…' : 'No references') : 'Pick instance first' }].concat(refs.map(function (r) { return { value: r.id, label: r.id + ' (' + r.kind + ')' }; }));
      if (e.ref && !refs.some(function (r) { return r.id === e.ref; })) refOpts.push({ value: e.ref, label: e.ref + ' (not found)' });
      var iid = idOf('m', mate.id, which + 'i'), rid = idOf('m', mate.id, which + 'r');
      return [h('td', null, sel('Mate ' + mate.id + ' endpoint ' + key + ' instance', iid, instOpts, e.instance || '', function (v) { e.instance = v; e.ref = ''; changed(true); rebuildFocus(iid); })),
        h('td', null, sel('Mate ' + mate.id + ' endpoint ' + key + ' reference', rid, refOpts, e.ref || '', function (v) { e.ref = v; changed(true); rebuildFocus(rid); }))];
    }
    function matesTable() {
      var m = ir(), caps = (ctx.getCap() && ctx.getCap().mates) || ['fixed', 'coincident', 'concentric', 'parallel', 'perpendicular', 'distance', 'angle'];
      if (!m.mates.length) return h('p', { class: 'reason', id: 'asm-mate-empty', text: 'No mates yet. Without mates the instances stay where they were placed.' });
      var rows = m.mates.map(function (mt) {
        var f = V().mateFields(mt);
        if (!mt.b) mt.b = { instance: '', ref: '' };
        var typeOpts = caps.map(function (t) { return { value: t, label: t }; });
        if (caps.indexOf(mt.type) < 0) typeOpts.push({ value: mt.type, label: mt.type + ' (not offered)', disabled: true });
        var vals = h('td', { class: 'asm-vals' });
        if (f.offset) vals.append(h('label', { class: 'asm-val' }, h('span', { text: 'Offset (mm)' }), numInput('Mate ' + mt.id + ' offset (mm)', idOf('m', mt.id, 'off'), mt.offset_mm === null || mt.offset_mm === undefined ? 0 : mt.offset_mm, function (n) { mt.offset_mm = n; changed(false); })));
        if (f.angle) vals.append(h('label', { class: 'asm-val' }, h('span', { text: 'Angle (deg)' }), numInput('Mate ' + mt.id + ' angle (deg)', idOf('m', mt.id, 'ang'), mt.angle_rad === null || mt.angle_rad === undefined ? 0 : V().radToDeg(mt.angle_rad), function (n) { mt.angle_rad = V().degToRad(n); changed(false); })));
        if (!f.offset && !f.angle) vals.append(h('span', { class: 'reason', text: '—' }));
        var tid = idOf('m', mt.id, 'type');
        return h('tr', { 'data-mate': mt.id },
          h('th', { scope: 'row', class: 'mono', text: mt.id }),
          h('td', null, sel('Mate ' + mt.id + ' type', tid, typeOpts, mt.type, function (v) {
            mt.type = v; if (v === 'distance' && (mt.offset_mm === null || mt.offset_mm === undefined)) mt.offset_mm = 0; if (v === 'angle' && (mt.angle_rad === null || mt.angle_rad === undefined)) mt.angle_rad = 0;
            changed(true); rebuildFocus(tid);
          })),
          endpointCells(mt, 'a'), f.needsB ? endpointCells(mt, 'b') : [h('td', { class: 'reason', text: '—' }), h('td', { class: 'reason', text: '—' })],
          h('td', null, sel('Mate ' + mt.id + ' alignment', idOf('m', mt.id, 'align'), [{ value: 'closest', label: 'closest' }, { value: 'aligned', label: 'aligned' }, { value: 'anti_aligned', label: 'anti-aligned' }], mt.align || 'closest', function (v) { mt.align = v; changed(false); })),
          vals, h('td', { class: 'asm-st', 'data-mate-st': mt.id }), h('td', { class: 'asm-msg', 'data-msgs': mt.id }),
          h('td', { class: 'acts' }, h('button', { class: 'ibtn', type: 'button', 'aria-label': 'Remove mate ' + mt.id, title: 'Remove mate', onclick: function () { m.mates = m.mates.filter(function (x) { return x.id !== mt.id; }); changed(true); rebuildFocus('asm-add-mate'); } }, icon('trash', 16))));
      });
      return P().table('Mates', ['Mate', 'Type', 'A instance', 'A reference', 'B instance', 'B reference', 'Alignment', 'Offset / angle', 'Status', 'Findings', ''], rows, 'asm-edit');
    }

    /* ───────── build ───────── */
    function rebuild() {
      R.comps.replaceChildren(componentsTable()); R.insts.replaceChildren(instancesTable()); R.mates.replaceChildren(matesTable());
      R.cnt.textContent = ir().components.length + ' components · ' + ir().instances.length + ' instances · ' + ir().mates.length + ' mates';
      paintLibrary(); paintMessages(R.last || { findings: [], solve: null, vm: null });
    }
    var node = (function () {
      R.cnt = h('p', { class: 'reason', id: 'asm-counts', 'aria-live': 'polite' });
      R.comps = h('div', { id: 'asm-comps' }); R.insts = h('div', { id: 'asm-insts' }); R.mates = h('div', { id: 'asm-mates' });
      R.libToggle = h('button', { class: 'btn secondary sm', type: 'button', id: 'asm-lib-toggle', 'aria-expanded': 'false', 'aria-controls': 'asm-lib', onclick: function () {
        lib.open = !lib.open; paintLibrary(); if (lib.open && !lib.loaded && !lib.loading) loadLibrary();
      } }, icon('folder', 14), 'Add from library');
      R.libRoot = h('select', { class: 'input-c', id: 'asm-lib-root', 'aria-label': 'Library root', onchange: function () { lib.root = parseInt(R.libRoot.value, 10) || 0; lib.loaded = false; loadLibrary(); } });
      R.libSub = h('input', { class: 'input-c', id: 'asm-lib-sub', type: 'text', autocomplete: 'off', 'aria-label': 'Subfolder inside the root (optional)', placeholder: 'subfolder (optional)', onchange: function () { lib.sub = R.libSub.value.trim(); loadLibrary(); } });
      R.libFilter = h('input', { class: 'input-c', id: 'asm-lib-filter', type: 'search', 'aria-label': 'Filter library files', placeholder: 'filter by name', oninput: function () { lib.filter = R.libFilter.value; paintLibrary(); } });
      R.libList = h('ul', { class: 'asm-lib-list', 'aria-label': 'Library files' });
      R.libNote = h('p', { class: 'reason' });
      R.lib = h('div', { class: 'asm-lib', id: 'asm-lib', hidden: true }, h('div', { class: 'wf-bar-row' }, R.libRoot, R.libSub, R.libFilter), R.libList, R.libNote);
      var addMate = h('button', { class: 'btn secondary sm', type: 'button', id: 'asm-add-mate', onclick: function () {
        var mt = V().newMate(ir()); ir().mates.push(mt); changed(true); rebuildFocus(idOf('m', mt.id, 'type'));
      } }, icon('plus', 14), 'Add mate');
      return h('div', { class: 'asm-editor' }, R.cnt,
        h('section', { class: 'asm-card', 'aria-labelledby': 'asm-h-comp' }, h('div', { class: 'asm-card-h' }, h('h3', { id: 'asm-h-comp', text: 'Components' }), R.libToggle), R.lib, R.comps),
        h('section', { class: 'asm-card', 'aria-labelledby': 'asm-h-inst' }, h('div', { class: 'asm-card-h' }, h('h3', { id: 'asm-h-inst', text: 'Instances' }), h('span', { class: 'reason', text: 'Quantities in the BOM come from these instances.' })), R.insts),
        h('section', { class: 'asm-card', 'aria-labelledby': 'asm-h-mate' }, h('div', { class: 'asm-card-h' }, h('h3', { id: 'asm-h-mate', text: 'Mates' }), addMate), R.mates));
    })();

    /* ───────── findings inline ───────── */
    function paintMessages(state) {
      R.last = state; var m = ir();
      var grp = V().groupFindings(state.findings), solve = state.solve;
      node.querySelectorAll('[data-msgs]').forEach(function (cell) {
        var id = cell.getAttribute('data-msgs'), items = [];
        (grp.byEntity[id] || []).forEach(function (f) { items.push({ tone: V().findingTone(f.severity), text: f.message, code: f.code }); });
        var inst = m.instances.filter(function (i) { return i.id === id; })[0], mate = m.mates.filter(function (x) { return x.id === id; })[0];
        if (inst) V().validateInstance(inst, m).forEach(function (t) { items.push({ tone: 'warn', text: t, code: 'EDITOR' }); });
        if (mate) {
          V().validateMate(mate, m, (ctx.getCap() && ctx.getCap().mates) || null).forEach(function (t) { items.push({ tone: 'warn', text: t, code: 'EDITOR' }); });
          var ms = solve && solve.mates && solve.mates[id];
          if (ms && ms.status !== 'satisfied' && ms.note) items.push({ tone: ms.status === 'conflicting' ? 'err' : 'warn', text: ms.note, code: ms.status.toUpperCase() });
        }
        cell.replaceChildren();
        if (items.length) cell.append(h('ul', { class: 'asm-msgs', id: 'asm-msgs-' + id }, items.map(function (x) { return h('li', { class: 'is-' + x.tone }, h('span', { class: 'mono', text: x.code + ' ' }), x.text); })));
      });
      node.querySelectorAll('[data-inst-st]').forEach(function (cell) {
        var s = solve && solve.instances && solve.instances[cell.getAttribute('data-inst-st')], st = V().instanceStatus(s && s.status);
        cell.replaceChildren(P().pill(st.tone, st.label));
      });
      node.querySelectorAll('[data-mate-st]').forEach(function (cell) {
        var id = cell.getAttribute('data-mate-st'), s = solve && solve.mates && solve.mates[id], mt = m.mates.filter(function (x) { return x.id === id; })[0];
        var st = V().mateStatus(s && s.status);
        cell.replaceChildren(mt && V().mateIncomplete(mt) ? P().pill('steel', 'Incomplete') : P().pill(st.tone, st.label));
      });
      node.querySelectorAll('[data-count]').forEach(function (cell) { cell.textContent = String(V().instanceCounts(m.instances)[cell.getAttribute('data-count')] || 0); });
    }
    /* Focus the first input of the row a needs_input path points at. */
    function focusTarget(t) {
      var el = null;
      if (t && t.kind === 'instance') el = node.querySelector('[data-inst="' + t.id + '"] input:not([type=checkbox]), [data-inst="' + t.id + '"] select');
      else if (t && t.kind === 'mate') el = node.querySelector('[data-mate="' + t.id + '"] select, [data-mate="' + t.id + '"] input');
      else if (t && t.kind === 'component') el = node.querySelector('[data-comp="' + t.id + '"] select, [data-comp="' + t.id + '"] button');
      if (!el) el = R.libToggle;
      el.scrollIntoView({ block: 'center' }); el.focus();
      return !!el;
    }
    rebuild();
    return { node: node, rebuild: rebuild, paintMessages: paintMessages, focusTarget: focusTarget };
  }

  McA.asmeditor = { create: create };
})();
