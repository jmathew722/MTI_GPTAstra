/* McA.asmapi: the Assembly API client (docs/assembly/API.md, contract v1) plus the two always-on read-only weldment routes
   (profiles, analyze). One function per route. Every function returns parsed JSON or throws ApiError {status, detail, body};
   status 0 = network failure. The /api/assemblies/* routes exist only when the server runs with MCAGENT_ASSEMBLY=1: a 404 on
   capability() means "off" and the UI shows a disabled state. Nothing here touches the part or weldment run state. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory(root);
  else (root.McA = root.McA || {}).asmapi = factory(root);
})(typeof self !== 'undefined' ? self : (typeof globalThis !== 'undefined' ? globalThis : this), function (root) {
  'use strict';

  var BASE = '/api/assemblies';

  function ApiError(status, detail, body) {
    if (!(this instanceof ApiError)) return new ApiError(status, detail, body);
    this.name = 'ApiError'; this.status = status; this.detail = detail || ''; this.body = body || null;
    this.message = detail || ('HTTP ' + status);
  }
  ApiError.prototype = Object.create(Error.prototype);
  ApiError.prototype.constructor = ApiError;

  function enc(s) { return encodeURIComponent(s); }
  function q(params) {
    var parts = [];
    Object.keys(params || {}).forEach(function (k) {
      if (params[k] !== undefined && params[k] !== null && params[k] !== '') parts.push(enc(k) + '=' + enc(params[k]));
    });
    return parts.length ? '?' + parts.join('&') : '';
  }
  /* FastAPI errors: {detail: "text"} | {detail: [{msg, loc}]} | {detail: {detail, latest_revision}} (409 stale). */
  function detailOf(body, fallback) {
    if (body && typeof body === 'object' && 'detail' in body) {
      var d = body.detail;
      if (typeof d === 'string') return d;
      if (Array.isArray(d)) return d.map(function (x) { return (x && x.msg) ? ((x.loc && x.loc.length ? x.loc.slice(1).join('.') + ': ' : '') + x.msg) : JSON.stringify(x); }).join('; ');
      if (d && typeof d === 'object') {
        if (typeof d.detail === 'string') return d.detail;
        if (typeof d.message === 'string') return d.message;
      }
      return JSON.stringify(d);
    }
    return fallback;
  }
  function doFetch(url, init) {
    var f = root.fetch;
    if (typeof f !== 'function') return Promise.reject(ApiError(0, 'fetch is not available'));
    return f.call(root, url, init).catch(function (e) { throw ApiError(0, 'Network error: ' + (e && e.message ? e.message : 'request failed')); });
  }
  function fail(res) {
    return res.text().then(function (t) {
      var body = null;
      try { body = JSON.parse(t); } catch (e) { /* not JSON */ }
      throw ApiError(res.status, detailOf(body, t && t.length < 300 ? t : res.statusText || ('HTTP ' + res.status)), body);
    });
  }
  function json(url, init) { return doFetch(url, init).then(function (res) { return res.ok ? res.json() : fail(res); }); }
  function postJSON(url, body) {
    return json(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  }
  function run(id) { return BASE + '/runs/' + enc(id); }

  var api = {
    ApiError: ApiError, detailOf: detailOf,
    capability: function () { return json(BASE + '/capability'); },
    fixtures: function () { return json(BASE + '/fixtures'); },
    fixture: function (id) { return json(BASE + '/fixtures/' + enc(id)); },
    library: function (rootIndex, sub) { return json(BASE + '/library' + q({ root_index: rootIndex || 0, sub: sub || '' })); },
    analyze: function (ir, interference) { return postJSON(BASE + '/analyze', { ir: ir, interference: interference !== false }); },
    createRun: function (body) { return postJSON(BASE + '/runs', body); },
    listRuns: function () { return json(BASE + '/runs'); },
    getRun: function (id, revision) { return json(run(id) + q({ revision: revision })); },
    cancel: function (id) { return postJSON(run(id) + '/cancel', {}); },
    retry: function (id) { return postJSON(run(id) + '/retry', {}); },
    corrections: function (id, baseRevision, patches) { return postJSON(run(id) + '/corrections', { base_revision: baseRevision, patches: patches }); },
    /* URL builders (no network). */
    eventsURL: function (id, since) { return run(id) + '/events' + q({ since: since || 0 }); },
    modelURL: function (id, revision, preview) { return run(id) + '/model.stl' + q({ revision: revision, preview: preview ? 1 : '' }); },
    artifactURL: function (id, artifactId, revision) { return run(id) + '/artifacts/' + enc(artifactId) + q({ revision: revision }); },
    /* Text artifacts (BOM csv, reports) fetched as text. */
    text: function (url) { return doFetch(url).then(function (res) { return res.ok ? res.text() : fail(res); }); },
    /* Existence probe for a model URL: {ok:true} | {ok:false,status,reason}. */
    probe: function (url) {
      return doFetch(url, { method: 'GET' }).then(function (res) {
        if (res.ok) { try { res.body && res.body.cancel && res.body.cancel(); } catch (e) { /* ignore */ } return { ok: true }; }
        return res.text().then(function (t) {
          var body = null; try { body = JSON.parse(t); } catch (e) { /* ignore */ }
          return { ok: false, status: res.status, reason: detailOf(body, 'No model is available for this revision.') };
        });
      }, function () { return { ok: false, status: 0, reason: 'The server could not be reached.' }; });
    },
    /* Always-on read-only weldment routes. */
    weldProfiles: function (units) { return json('/api/weldments/profiles' + q({ units: units })); },
    weldAnalyze: function (ir, densityKgM3, referenceCheck) {
      var body = { ir: ir };
      if (typeof densityKgM3 === 'number' && isFinite(densityKgM3) && densityKgM3 > 0) body.density_kg_m3 = densityKgM3;
      if (referenceCheck) body.reference_check = true;
      return postJSON('/api/weldments/analyze', body);
    },
    /* SSE with sequence de-duplication. handlers: {onEvent(ev), onOpen(), onDisconnect()}. Reconnects itself with since=<last seq>. */
    subscribe: function (id, since, handlers) {
      var ES = root.EventSource, last = since || 0, es = null, closed = false, timer = null;
      if (typeof ES !== 'function') return { close: function () {}, supported: false };
      function open() {
        if (closed) return;
        es = new ES(api.eventsURL(id, last));
        es.onopen = function () { if (handlers.onOpen) handlers.onOpen(); };
        es.onmessage = function (m) {
          var ev; try { ev = JSON.parse(m.data); } catch (e) { return; }
          if (!ev || typeof ev.seq !== 'number' || ev.seq <= last) return;            // stale or replayed: rejected
          last = ev.seq; if (handlers.onEvent) handlers.onEvent(ev);
        };
        es.onerror = function () {
          try { es.close(); } catch (e) { /* ignore */ }
          es = null;
          if (closed) return;
          if (handlers.onDisconnect) handlers.onDisconnect();
          timer = setTimeout(open, 2000);
        };
      }
      open();
      return {
        supported: true, last: function () { return last; },
        close: function () { closed = true; if (timer) clearTimeout(timer); if (es) { try { es.close(); } catch (e) { /* ignore */ } es = null; } }
      };
    }
  };
  return api;
});
