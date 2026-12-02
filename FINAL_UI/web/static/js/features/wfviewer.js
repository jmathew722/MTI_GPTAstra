/* McA.wfviewer: the Weldments 3D viewer (three.js). Unlike McA.viewer3d (one STL, tied to the part store) it shows several
   named meshes at once so members can be highlighted, hidden or isolated, and it shows ONLY bytes served by an STL endpoint.
   Modes: 'none' | 'preview' (committed member meshes, labelled preview by the page) | 'final' (the one verified STL).
   Colors come from design-tokens.css; per-member hues are derived, not hard-coded. */
(function () {
  'use strict';
  var McA = (window.McA = window.McA || {});

  var DIRS = { Isometric: [1.4, 1.1, 1.8], Front: [0, 0, 1], Top: [0, 1, 0.001], Right: [1, 0, 0] };
  function token(n) { return getComputedStyle(document.documentElement).getPropertyValue(n).trim(); }
  function reduced() { return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches; }

  function create(container, opts) {
    opts = opts || {};
    var V = { mode: 'none', ok: false, failed: false };
    var renderer, scene, camera, controls, loader, ray, group;
    var meshes = {};                 // id -> {mesh, url, label}
    var pending = {};                // id -> url being loaded
    var hl = null, iso = null, hidden = {}, wire = false, panMode = false;
    var anim = null, radius = 100, needResize = true, seq = 0, raf = 0, disposed = false;

    function fail(msg) { V.failed = true; if (opts.onError) opts.onError(msg); }
    try {
      if (typeof THREE === 'undefined' || !THREE.STLLoader || !THREE.OrbitControls) throw new Error('The 3D library did not load.');
      scene = new THREE.Scene();
      camera = new THREE.PerspectiveCamera(45, 1, 0.1, 100000);
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
      renderer.setClearColor(0x000000, 0);
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      container.appendChild(renderer.domElement);
      controls = new THREE.OrbitControls(camera, renderer.domElement);
      controls.enableDamping = true; controls.dampingFactor = 0.08;
      scene.add(new THREE.HemisphereLight(new THREE.Color(token('--ink-2')), new THREE.Color(token('--bg')), 0.55));
      var key = new THREE.DirectionalLight(new THREE.Color(token('--ink')), 0.75); key.position.set(1, 1, 1); scene.add(key);
      var rim = new THREE.DirectionalLight(new THREE.Color(token('--ink-2')), 0.3); rim.position.set(-1, 0.4, -0.8); scene.add(rim);
      group = new THREE.Group(); scene.add(group);
      loader = new THREE.STLLoader(); ray = new THREE.Raycaster();
      camera.position.set(120, 90, 160);
      V.ok = true;
      new ResizeObserver(function () { needResize = true; }).observe(container);
      renderer.domElement.addEventListener('click', onClick);
      loop();
    } catch (e) { fail((e && e.message) || 'WebGL is not available in this browser.'); }

    function size() { var r = container.getBoundingClientRect(); return { w: Math.max(1, Math.floor(r.width)), h: Math.max(1, Math.floor(r.height)) }; }
    function resize() {
      if (!V.ok) return;
      var s = size(); renderer.setSize(s.w, s.h, false);
      renderer.domElement.style.width = s.w + 'px'; renderer.domElement.style.height = s.h + 'px';
      camera.aspect = s.w / s.h; camera.updateProjectionMatrix(); needResize = false;
    }
    function loop() {
      if (disposed) return;
      raf = requestAnimationFrame(loop);
      if (!V.ok) return;
      if (needResize) resize();
      if (anim) {
        var t = Math.min(1, (performance.now() - anim.t0) / anim.d), e = 1 - Math.pow(1 - t, 3);
        camera.position.lerpVectors(anim.from, anim.to, e);
        if (t >= 1) anim = null;
      }
      controls.update(); renderer.render(scene, camera);
    }
    function hue(i, n) { return new THREE.Color().setHSL(((i * 0.618033988749895) % 1), 0.18, 0.62); }
    function materialFor(id, i) {
      var m = new THREE.MeshStandardMaterial({ color: id === 'final' ? new THREE.Color(token('--ink-2')) : hue(i), metalness: 0.35, roughness: 0.5, flatShading: false });
      m.userData.base = m.color.clone();
      return m;
    }
    function paint() {
      Object.keys(meshes).forEach(function (id) {
        var mesh = meshes[id].mesh, m = mesh.material;
        mesh.visible = !hidden[id] && (iso === null || iso === id);
        m.wireframe = wire;
        if (hl === id) { m.emissive = new THREE.Color(token('--gold')); m.emissiveIntensity = 0.55; }
        else { m.emissive = new THREE.Color(0x000000); m.emissiveIntensity = 0; }
      });
    }
    function bounds() {
      var box = new THREE.Box3(), any = false;
      Object.keys(meshes).forEach(function (id) { var m = meshes[id].mesh; if (m.visible) { box.expandByObject(m); any = true; } });
      if (!any) Object.keys(meshes).forEach(function (id) { box.expandByObject(meshes[id].mesh); any = true; });
      return any ? box : null;
    }
    function frame(keepDir) {
      var box = bounds(); if (!box) return;
      var c = box.getCenter(new THREE.Vector3()), sph = box.getBoundingSphere(new THREE.Sphere());
      radius = Math.max(sph.radius, 1e-3);
      var dir = keepDir ? camera.position.clone().sub(controls.target).normalize() : new THREE.Vector3(DIRS.Isometric[0], DIRS.Isometric[1], DIRS.Isometric[2]).normalize();
      var dist = radius / Math.sin((camera.fov * Math.PI / 180) / 2) * 1.05;
      controls.target.copy(c);
      camera.near = Math.max(radius / 1000, 1e-3); camera.far = radius * 100; camera.updateProjectionMatrix();
      moveTo(c.clone().add(dir.multiplyScalar(dist)));
    }
    function moveTo(pos) {
      if (reduced()) { camera.position.copy(pos); anim = null; return; }
      anim = { from: camera.position.clone(), to: pos, t0: performance.now(), d: 380 };
    }
    function onClick(ev) {
      if (!opts.onSelect || !V.ok) return;
      var r = renderer.domElement.getBoundingClientRect();
      ray.setFromCamera(new THREE.Vector2(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1), camera);
      var objs = Object.keys(meshes).map(function (id) { return meshes[id].mesh; }).filter(function (m) { return m.visible; });
      var hit = ray.intersectObjects(objs, false)[0];
      if (hit) { var id = hit.object.userData.id; if (id !== 'final') opts.onSelect(id); }
    }

    function removeAll() {
      Object.keys(meshes).forEach(function (id) { remove(id); });
      pending = {}; hl = null; iso = null; hidden = {};
    }
    function remove(id) {
      var e = meshes[id]; if (!e) return;
      group.remove(e.mesh); e.mesh.geometry.dispose(); e.mesh.material.dispose(); delete meshes[id];
    }
    function loadOne(id, url, label, i, done) {
      if (!V.ok) return;
      pending[id] = url; var my = ++seq;
      loader.load(url, function (geo) {
        if (disposed || pending[id] !== url) return;                    // a newer set replaced this load
        delete pending[id];
        geo.computeVertexNormals();
        var old = meshes[id]; if (old) { group.remove(old.mesh); old.mesh.geometry.dispose(); old.mesh.material.dispose(); }
        var mesh = new THREE.Mesh(geo, materialFor(id, i)); mesh.userData.id = id;
        group.add(mesh); meshes[id] = { mesh: mesh, url: url, label: label };
        paint(); frame(!!old);
        if (done) done(null, id);
      }, undefined, function () { if (pending[id] === url) delete pending[id]; if (done) done(new Error('The mesh could not be loaded: ' + (label || id)), id); });
    }

    /* Public API. */
    V.setFinal = function (url, done) {
      if (!V.ok) return;
      if (V.mode === 'final' && meshes.final && meshes.final.url === url) return;
      // The previous mesh stays on screen until the new one loaded.
      pending = {}; pending.final = url; var u = url;
      loader.load(url, function (geo) {
        if (disposed || pending.final !== u) return;
        delete pending.final;
        Object.keys(meshes).forEach(remove); hl = null; iso = null; hidden = {};
        geo.computeVertexNormals();
        var mesh = new THREE.Mesh(geo, materialFor('final', 0)); mesh.userData.id = 'final';
        group.add(mesh); meshes.final = { mesh: mesh, url: u, label: 'Final STL' };
        V.mode = 'final'; paint(); frame(false); if (done) done(null);
      }, undefined, function () { if (pending.final === u) delete pending.final; if (done) done(new Error('The final model could not be loaded.')); });
    };
    /* Material appearance of the verified final model: a colour from the sidecar's swatch, applied only by the caller after the
       sidecar's STL hash matched. null restores the default look. Appearance only, never a finish specification. */
    V.paintFinal = function (a) {
      var e = meshes.final; if (!e) return;
      var m = e.mesh.material;
      if (a && /^#[0-9a-fA-F]{6}$/.test(String(a.color || ''))) {
        m.color.set(a.color);
        if (typeof a.metalness === 'number') m.metalness = Math.min(1, Math.max(0, a.metalness));
        if (typeof a.roughness === 'number') m.roughness = Math.min(1, Math.max(0, a.roughness));
      } else { m.color.set(new THREE.Color(token('--ink-2'))); m.metalness = 0.35; m.roughness = 0.5; }
      m.userData.base = m.color.clone(); m.needsUpdate = true; paint();
    };
    V.setMembers = function (items, done) {
      if (!V.ok) return;
      if (V.mode === 'final') return;                                  // a final model is never replaced by previews
      V.mode = items.length ? 'preview' : 'none';
      var want = {}; items.forEach(function (it) { want[it.id] = it; });
      Object.keys(meshes).forEach(function (id) { if (!want[id]) remove(id); });
      var total = items.length, doneN = 0, errs = 0;
      items.forEach(function (it, i) {
        if (meshes[it.id] && meshes[it.id].url === it.url) { doneN++; return; }
        loadOne(it.id, it.url, it.label, i, function (err) { doneN++; if (err) errs++; if (doneN >= total && done) done(errs ? new Error(errs + ' member preview(s) could not be loaded.') : null); });
      });
      paint();
    };
    V.clear = function () { if (!V.ok) return; removeAll(); V.mode = 'none'; };
    V.count = function () { return Object.keys(meshes).length; };
    V.has = function (id) { return !!meshes[id]; };
    V.setView = function (name) {
      var d = DIRS[name] || DIRS.Isometric, box = bounds(); if (!box) return;
      var dir = new THREE.Vector3(d[0], d[1], d[2]).normalize();
      var dist = camera.position.distanceTo(controls.target) || radius * 3;
      moveTo(controls.target.clone().add(dir.multiplyScalar(dist)));
    };
    V.fit = function () { frame(true); };
    V.reset = function () { frame(false); };
    V.zoom = function (f) {
      var d = camera.position.clone().sub(controls.target).multiplyScalar(f);
      moveTo(controls.target.clone().add(d));
    };
    V.setPan = function (on) {
      panMode = !!on;
      controls.mouseButtons.LEFT = panMode ? THREE.MOUSE.PAN : THREE.MOUSE.ROTATE;
      controls.mouseButtons.RIGHT = panMode ? THREE.MOUSE.ROTATE : THREE.MOUSE.PAN;
    };
    V.setWire = function (on) { wire = !!on; paint(); };
    V.highlight = function (id) { hl = id || null; paint(); };
    V.setVisible = function (id, on) { if (on) delete hidden[id]; else hidden[id] = true; paint(); };
    V.isVisible = function (id) { return !hidden[id]; };
    V.isolate = function (id) { iso = id || null; paint(); frame(true); };
    V.isolated = function () { return iso; };
    V.showAll = function () { hidden = {}; iso = null; paint(); frame(true); };
    V.resize = function () { needResize = true; };
    V.dispose = function () {
      disposed = true; cancelAnimationFrame(raf);
      try { removeAll(); if (renderer) { renderer.dispose(); if (renderer.domElement.parentNode) renderer.domElement.parentNode.removeChild(renderer.domElement); } } catch (e) { /* ignore */ }
    };
    return V;
  }
  McA.wfviewer = { create: create, VIEWS: Object.keys(DIRS) };
})();
