/* McA.asm: the assembly run controller for the Assembly Design mode. Holds the SELECTED assembly run (id + revision), its snapshot, the run list,
   the capability and the event log. Deliberately separate from McA.store (part pipeline) and McA.weld (weldments): nothing here reads or writes them.
   The backend snapshot is authoritative; SSE events only say when to refetch and feed the log (stale events and stale fetches are ignored).
   Subscribers: McA.asm.on(fn) -> unsubscribe; fn(A, reason), reason in cap | runs | snap | log | select | error. Navigation never cancels a run. */
(function () {
  'use strict';
  var McA = (window.McA = window.McA || {});
  var KEY = 'mca.asm.run';
  var A = { cap: null, capErr: '', capOff: false, online: true, runs: [], sel: { id: '', rev: null }, snap: null, snapErr: '', loading: false, log: [], sse: null, sseOn: false,
    fetchedAt: 0, maxPct: null, maxKey: '', busy: false };
  var subs = [], pollT = null, snapSeq = 0, refetchT = null;

  function V() { return McA.asmview; }
  function API() { return McA.asmapi; }
  function emit(reason) { subs.slice().forEach(function (fn) { try { fn(A, reason); } catch (e) { console.error(e); } }); }
  function errText(e) { return V().stripSecrets((e && (e.detail || e.message)) || 'Something went wrong.'); }
  function remember() { if (A.sel.id) McA.persist.set(KEY, { id: A.sel.id, rev: A.sel.rev || null }); else McA.persist.remove(KEY); }
  function remembered() { var v = McA.persist.get(KEY, null); return v && typeof v.id === 'string' && v.id ? v : null; }

  function stopLive() {
    if (A.sse) { A.sse.close(); A.sse = null; }
    A.sseOn = false;
    if (pollT) { clearInterval(pollT); pollT = null; }
    if (refetchT) { clearTimeout(refetchT); refetchT = null; }
  }
  function scheduleRefetch() { if (refetchT) return; refetchT = setTimeout(function () { refetchT = null; refreshSnap(true); }, 150); }
  function startLive() {
    stopLive();
    var s = A.snap; if (!s || !V().isActive(s.state)) return;
    var id = s.run_id, rev = s.revision;
    A.sse = API().subscribe(id, 0, {
      onOpen: function () { A.sseOn = true; emit('snap'); },
      onDisconnect: function () { A.sseOn = false; emit('snap'); },
      onEvent: function (ev) {
        if (!A.snap || A.snap.run_id !== id) return;                                  // another run: stale
        if (typeof ev.revision === 'number' && ev.revision !== rev) { if (ev.revision > rev && A.sel.rev === null) scheduleRefetch(); return; }
        A.log = V().addEvent(A.log, ev); emit('log'); scheduleRefetch();
      }
    });
    pollT = setInterval(function () { if (!document.hidden && A.snap && V().isActive(A.snap.state) && !A.sseOn) refreshSnap(true); }, 2500);
  }
  function syncRunEntry(snap) {
    var e = (A.runs || []).filter(function (r) { return r.run_id === snap.run_id && (r.revision === undefined || r.revision === snap.revision); })[0];
    if (!e) return;
    if (e.state !== snap.state) { e.state = snap.state; if (!V().isActive(snap.state)) refreshRuns(); }
  }
  function applySnap(snap, key) {
    if (key !== A.maxKey) { A.maxKey = key; A.maxPct = null; }
    A.maxPct = V().displayPercent(snap.progress, snap.state, A.maxPct);
    var was = A.snap && A.snap.state;
    A.snap = snap; A.snapErr = ''; A.fetchedAt = Date.now();
    syncRunEntry(snap); emit('snap');
    if (V().isActive(snap.state)) { if (!A.sse || was !== snap.state) startLive(); }
    else if (A.sse || pollT) stopLive();
  }
  function refreshSnap(quiet) {
    if (!A.sel.id) return Promise.resolve(null);
    var id = A.sel.id, rev = A.sel.rev, my = ++snapSeq;
    if (!quiet) { A.loading = true; emit('snap'); }
    return API().getRun(id, rev).then(function (snap) {
      if (my !== snapSeq || id !== A.sel.id) return null;                              // a newer selection replaced this fetch
      A.loading = false; applySnap(snap, id + '#' + snap.revision); return snap;
    }, function (e) {
      if (my !== snapSeq) return null;
      A.loading = false;
      if (e && e.status === 404) { A.snap = null; A.snapErr = 'This assembly run no longer exists.'; A.sel = { id: '', rev: null }; remember(); stopLive(); }
      else A.snapErr = errText(e);
      emit('error'); return null;
    });
  }
  function select(id, rev) {
    id = id || ''; rev = rev || null;
    if (A.sel.id === id && A.sel.rev === rev && A.snap && A.snap.run_id === id) return Promise.resolve(A.snap);
    var idChanged = A.sel.id !== id;
    A.sel = { id: id, rev: rev }; remember(); stopLive();
    if (idChanged) { A.snap = null; A.log = []; A.maxPct = null; A.maxKey = ''; }
    A.snapErr = ''; emit('select');
    if (!id) { A.snap = null; emit('snap'); return Promise.resolve(null); }
    return refreshSnap(false).then(function (snap) { if (snap && !V().isActive(snap.state)) loadHistoryLog(snap); return snap; });
  }
  /* A finished run has no live stream: seed the log once from the replayed events. */
  function loadHistoryLog(snap) {
    if (A.log.length || typeof EventSource !== 'function') return;
    var id = snap.run_id, rev = snap.revision, es, done = false;
    try { es = new EventSource(API().eventsURL(id, 0)); } catch (e) { return; }
    function fin() { if (done) return; done = true; try { es.close(); } catch (e) { /* ignore */ } }
    es.onmessage = function (m) {
      var ev; try { ev = JSON.parse(m.data); } catch (e) { return; }
      if (!A.snap || A.snap.run_id !== id || (typeof ev.revision === 'number' && ev.revision !== rev)) return;
      A.log = V().addEvent(A.log, ev); emit('log');
    };
    es.onerror = fin; setTimeout(fin, 4000);
  }
  function refreshRuns() {
    return API().listRuns().then(function (r) { A.runs = Array.isArray(r) ? r : ((r && r.runs) || []); A.online = true; emit('runs'); return A.runs; },
      function (e) { A.online = !(e && e.status === 0); emit('error'); return []; });
  }
  /* 404 on capability = the routes are off (MCAGENT_ASSEMBLY=0): a clear disabled state, never an error toast. */
  function loadCapability() {
    return API().capability().then(function (c) { A.cap = c; A.capErr = ''; A.capOff = false; A.online = true; emit('cap'); return c; },
      function (e) {
        A.cap = null; A.online = !(e && e.status === 0);
        if (e && e.status === 404) { A.capOff = true; A.capErr = ''; } else { A.capOff = false; A.capErr = errText(e); }
        emit('cap'); return null;
      });
  }
  function adopt(r) {
    A.log = []; A.maxPct = null; A.maxKey = '';
    A.sel = { id: r.run_id || A.sel.id, rev: null }; remember(); A.snap = null;
    return refreshRuns().then(function () { return refreshSnap(false); }).then(function () { return r; });
  }
  function createRun(body) {
    A.busy = true; emit('select');
    return API().createRun(body).then(function (r) { A.busy = false; return adopt(r); }, function (e) { A.busy = false; emit('select'); throw e; });
  }
  function cancel() { return A.sel.id ? API().cancel(A.sel.id).then(function () { return refreshSnap(true); }) : Promise.resolve(); }
  function retry() { return A.sel.id ? API().retry(A.sel.id).then(adopt) : Promise.resolve(); }
  function corrections(patches) {
    var base = (A.snap && A.snap.revision) || A.sel.rev;
    return API().corrections(A.sel.id, base, patches).then(adopt);
  }
  function elapsedNow() {
    var s = A.snap; if (!s || typeof s.elapsed_s !== 'number') return null;
    return V().isActive(s.state) ? s.elapsed_s + (Date.now() - A.fetchedAt) / 1000 : s.elapsed_s;
  }
  function initFromParams(params) { var sel = V().parseSelection(params, remembered()); return select(sel.id, sel.rev); }

  McA.asm = { state: A, on: function (fn) { subs.push(fn); return function () { subs = subs.filter(function (f) { return f !== fn; }); }; },
    select: select, refreshSnap: refreshSnap, refreshRuns: refreshRuns, loadCapability: loadCapability, createRun: createRun, cancel: cancel, retry: retry,
    corrections: corrections, elapsedNow: elapsedNow, initFromParams: initFromParams, errText: errText, stop: stopLive };
})();
