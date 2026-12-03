/* McA.weld: the weldment run controller shared by the Weldments and Weldment Pipeline Results pages.
   Holds the SELECTED weldment run (id + revision), its snapshot, the run list, the worker capability and the event log.
   It is deliberately separate from the part pipeline store (McA.store): a part run never appears here and a weldment run never
   appears there. The backend snapshot is authoritative; events only tell this module when to refetch it and feed the log.
   Subscribers: McA.weld.on(fn) -> unsubscribe; fn(W, reason) with reason in cap | runs | snap | log | select | error. */
(function () {
  'use strict';
  var McA = (window.McA = window.McA || {});
  var KEY = 'mca.weld.run';
  var W = { cap: null, capErr: '', online: true, runs: [], runsLoaded: false, sel: { id: '', rev: null }, snap: null, snapErr: '', loading: false,
    log: [], sse: null, sseOn: false, fetchedAt: 0, maxPct: null, maxKey: '', busy: false, notice: null };
  var subs = [], pollT = null, snapSeq = 0, refetchT = null;

  function V() { return McA.weldview; }
  function A() { return McA.weldapi; }
  function emit(reason) { subs.slice().forEach(function (fn) { try { fn(W, reason); } catch (e) { console.error(e); } }); }
  function remember() {
    if (W.sel.id) McA.persist.set(KEY, { id: W.sel.id, rev: W.sel.rev || null }); else McA.persist.remove(KEY);
  }
  function remembered() {
    var v = McA.persist.get(KEY, null);
    return v && typeof v.id === 'string' && v.id ? v : null;
  }
  function errText(e) { return (e && (e.detail || e.message)) || 'Something went wrong.'; }

  function stopLive() {
    if (W.sse) { W.sse.close(); W.sse = null; }
    W.sseOn = false;
    if (pollT) { clearInterval(pollT); pollT = null; }
    if (refetchT) { clearTimeout(refetchT); refetchT = null; }
  }
  function scheduleRefetch() {
    if (refetchT) return;
    refetchT = setTimeout(function () { refetchT = null; refreshSnap(true); }, 150);
  }
  function startLive() {
    stopLive();
    var s = W.snap;
    if (!s || !V().isActive(s.state)) return;
    var id = s.run_id, rev = s.revision;
    var sub = A().subscribe(id, 0, {
      onOpen: function () { W.sseOn = true; emit('snap'); },
      onDisconnect: function () { W.sseOn = false; emit('snap'); },
      onEvent: function (ev) {
        if (!W.snap || W.snap.run_id !== id) return;
        if (typeof ev.revision === 'number' && ev.revision !== rev) {            // another revision of this run: not ours to show
          if (ev.revision > rev && W.sel.rev === null) scheduleRefetch();
          return;
        }
        W.log = V().addEvent(W.log, ev); emit('log');
        scheduleRefetch();
      }
    });
    W.sse = sub;
    pollT = setInterval(function () { if (!document.hidden && W.snap && V().isActive(W.snap.state) && !W.sseOn) refreshSnap(true); }, 2500);
  }

  /* The run selector reads W.runs: keep its entry for the open run in step with the snapshot, and refetch the list when the run
     leaves an active state, so a finished run never keeps showing "Running" there. */
  function syncRunEntry(snap) {
    var e = (W.runs || []).filter(function (r) { return r.run_id === snap.run_id && (r.revision === undefined || r.revision === snap.revision); })[0];
    if (!e) return;
    var changed = e.state !== snap.state;
    if (changed) { e.state = snap.state; if (snap.members) e.member_count = snap.members.length; }
    if (changed && !V().isActive(snap.state)) refreshRuns();
  }
  function applySnap(snap, key) {
    if (key !== W.maxKey) { W.maxKey = key; W.maxPct = null; }
    W.maxPct = V().displayPercent(snap.progress, snap.state, W.maxPct);
    var wasState = W.snap && W.snap.state;
    W.snap = snap; W.snapErr = ''; W.fetchedAt = Date.now();
    syncRunEntry(snap);
    emit('snap');
    if (V().isActive(snap.state)) { if (!W.sse || wasState !== snap.state) startLive(); }
    else if (W.sse || pollT) { stopLive(); }
  }
  function refreshSnap(quiet) {
    if (!W.sel.id) return Promise.resolve(null);
    var id = W.sel.id, rev = W.sel.rev, my = ++snapSeq;
    if (!quiet) { W.loading = true; emit('snap'); }
    return A().getRun(id, rev).then(function (snap) {
      if (my !== snapSeq || id !== W.sel.id) return null;                      // a newer selection replaced this fetch: stale, dropped
      W.loading = false;
      applySnap(snap, id + '#' + snap.revision);
      return snap;
    }, function (e) {
      if (my !== snapSeq) return null;
      W.loading = false;
      if (e && e.status === 404) { W.snap = null; W.snapErr = 'This weldment run no longer exists.'; W.sel = { id: '', rev: null }; remember(); stopLive(); }
      else W.snapErr = errText(e);
      emit('error'); return null;
    });
  }

  function select(id, rev) {
    id = id || ''; rev = rev || null;
    var same = W.sel.id === id && W.sel.rev === rev;
    if (same && W.snap && W.snap.run_id === id) return Promise.resolve(W.snap);
    var idChanged = W.sel.id !== id;
    W.sel = { id: id, rev: rev }; remember();
    stopLive();
    if (idChanged) { W.snap = null; W.log = []; W.maxPct = null; W.maxKey = ''; }
    W.snapErr = '';
    emit('select');
    if (!id) { W.snap = null; emit('snap'); return Promise.resolve(null); }
    return refreshSnap(false).then(function (snap) {
      if (snap && V().isActive(snap.state) === false) loadHistoryLog(snap);
      return snap;
    });
  }
  /* Finished runs have no live stream: seed the log from the replayed events once (the stream ends after a terminal state). */
  function loadHistoryLog(snap) {
    if (W.log.length || typeof EventSource !== 'function') return;
    var id = snap.run_id, rev = snap.revision, es;
    try { es = new EventSource(A().eventsURL(id, 0)); } catch (e) { return; }
    var done = false;
    function fin() { if (done) return; done = true; try { es.close(); } catch (e) { /* ignore */ } }
    es.onmessage = function (m) {
      var ev; try { ev = JSON.parse(m.data); } catch (e) { return; }
      if (!W.snap || W.snap.run_id !== id || (typeof ev.revision === 'number' && ev.revision !== rev)) return;
      W.log = V().addEvent(W.log, ev); emit('log');
    };
    es.onerror = fin;
    setTimeout(fin, 4000);
  }

  function refreshRuns() {
    return A().listRuns().then(function (r) {
      W.runs = Array.isArray(r) ? r : ((r && r.runs) || []); W.runsLoaded = true; W.online = true; emit('runs'); return W.runs;
    }, function (e) { W.runsLoaded = true; W.online = !(e && e.status === 0); emit('error'); return []; });
  }
  function loadCapability() {
    return A().capability().then(function (c) { W.cap = c; W.capErr = ''; W.online = true; emit('cap'); return c; },
      function (e) { W.cap = null; W.capErr = errText(e); W.online = !(e && e.status === 0); emit('cap'); return null; });
  }

  function createRun(body) {
    W.busy = true; emit('select');
    return A().createRun(body).then(function (r) {
      W.busy = false;
      W.log = []; W.maxPct = null; W.maxKey = '';
      W.sel = { id: r.run_id, rev: null }; remember(); W.snap = null;
      return refreshRuns().then(function () { return refreshSnap(false); }).then(function () { return r; });
    }, function (e) { W.busy = false; emit('select'); throw e; });
  }
  function cancel() {
    if (!W.sel.id) return Promise.resolve();
    return A().cancel(W.sel.id).then(function () { return refreshSnap(true); });
  }
  function retry() {
    if (!W.sel.id) return Promise.resolve();
    return A().retry(W.sel.id).then(function (r) {
      W.log = []; W.maxPct = null; W.maxKey = '';
      W.sel = { id: r.run_id || W.sel.id, rev: null }; remember();
      return refreshRuns().then(function () { return refreshSnap(false); }).then(function () { return r; });
    });
  }
  function submitCorrections(patches) {
    var base = (W.snap && W.snap.revision) || W.sel.rev;
    return A().corrections(W.sel.id, base, patches).then(function (r) {
      W.log = []; W.maxPct = null; W.maxKey = '';
      W.sel = { id: r.run_id || W.sel.id, rev: null }; remember();
      return refreshRuns().then(function () { return refreshSnap(false); }).then(function () { return r; });
    });
  }
  /* Elapsed seconds to show: the server value plus the time since it was fetched while the run is active. */
  function elapsedNow() {
    var s = W.snap; if (!s || typeof s.elapsed_s !== 'number') return null;
    return V().isActive(s.state) ? s.elapsed_s + (Date.now() - W.fetchedAt) / 1000 : s.elapsed_s;
  }
  function initFromParams(params) {
    var sel = V().parseSelection(params, remembered());
    return select(sel.id, sel.rev);
  }

  McA.weld = {
    state: W, on: function (fn) { subs.push(fn); return function () { subs = subs.filter(function (f) { return f !== fn; }); }; },
    select: select, refreshSnap: refreshSnap, refreshRuns: refreshRuns, loadCapability: loadCapability, createRun: createRun, cancel: cancel,
    retry: retry, submitCorrections: submitCorrections, elapsedNow: elapsedNow, initFromParams: initFromParams, errText: errText, stop: stopLive
  };
})();
