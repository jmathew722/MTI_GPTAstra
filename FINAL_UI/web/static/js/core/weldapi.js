/* McA.weldapi: the Weldments API client (docs/weldments/API.md, contract v1). One function per route.
   Every function returns parsed JSON or throws ApiError {status, detail, body}; status 0 = network failure.
   Run state here is independent of McA.api (the 2D to 3D part pipeline): nothing in this file reads or writes part-run state. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory(root);
  else (root.McA = root.McA || {}).weldapi = factory(root);
})(typeof self !== 'undefined' ? self : (typeof globalThis !== 'undefined' ? globalThis : this), function (root) {
  'use strict';

  var BASE = '/api/weldments';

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
  function detailOf(body, fallback) {
    if (body && typeof body === 'object' && 'detail' in body) {
      var d = body.detail;
      if (typeof d === 'string') return d;
      if (Array.isArray(d)) return d.map(function (x) { return (x && x.msg) || JSON.stringify(x); }).join('; ');
      if (d && typeof d === 'object' && typeof d.message === 'string') return d.message;
      return JSON.stringify(d);
    }
    if (body && typeof body === 'object' && typeof body.reason === 'string') return body.reason;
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
    ApiError: ApiError,
    capability: function () { return json(BASE + '/capability'); },
    createRun: function (body) { return postJSON(BASE + '/runs', body); },
    listRuns: function () { return json(BASE + '/runs'); },
    getRun: function (id, revision) { return json(run(id) + q({ revision: revision })); },
    cancel: function (id) { return postJSON(run(id) + '/cancel', {}); },
    retry: function (id) { return postJSON(run(id) + '/retry', {}); },
    corrections: function (id, baseRevision, patches) { return postJSON(run(id) + '/corrections', { base_revision: baseRevision, patches: patches }); },
    /* URL builders (no network). */
    eventsURL: function (id, since) { return run(id) + '/events' + q({ since: since || 0 }); },
    modelURL: function (id, revision) { return run(id) + '/model.stl' + q({ revision: revision }); },
    memberURL: function (id, instanceId, revision) { return run(id) + '/members/' + enc(instanceId) + '.stl' + q({ revision: revision }); },
    pageURL: function (id, n) { return run(id) + '/source/page/' + enc(String(n)) + '.png'; },
    artifactURL: function (id, artifactId, revision) { return run(id) + '/artifacts/' + enc(artifactId) + q({ revision: revision }); },
    /* Text artifacts (logs, JSON): fetched as text so the UI can show them. */
    text: function (url) {
      return doFetch(url).then(function (res) { return res.ok ? res.text() : fail(res); });
    },
    /* HEAD-free existence check for the final STL: resolves {ok:true} or {ok:false, reason}. */
    probeModel: function (id, revision) {
      return doFetch(api.modelURL(id, revision), { method: 'GET' }).then(function (res) {
        if (res.ok) { try { res.body && res.body.cancel && res.body.cancel(); } catch (e) { /* ignore */ } return { ok: true }; }
        return res.text().then(function (t) {
          var body = null; try { body = JSON.parse(t); } catch (e) { /* ignore */ }
          return { ok: false, status: res.status, reason: detailOf(body, 'No final model is available for this revision.') };
        });
      }, function () { return { ok: false, status: 0, reason: 'The server could not be reached.' }; });
    },
    /* SSE with sequence de-duplication. handlers: {onEvent(ev), onOpen(), onDisconnect()}.
       Reconnects itself with since=<last seq> until close() or a terminal event ends the stream. */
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
