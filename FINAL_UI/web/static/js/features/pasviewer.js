/* McA.pasviewer: the Parts -> Assembly 3D viewer (three.js, vendored). One mesh per occurrence, placed by the row-major 4x4 matrices of transforms.json
   (validated by McA.pasview before they reach here). Assembled / exploded switch uses an ILLUSTRATIVE interpolation (translation lerp + rotation slerp),
   not the native SolidWorks animation path. The viewer shows only bytes served by the artifacts endpoint; it infers nothing about assembly correctness.
   Disposes geometries, materials, edges, renderer and listeners on clear() / dispose(). */
(function () {
  'use strict';
  var McA = (window.McA = window.McA || {});

  function token(n) { return getComputedStyle(document.documentElement).getPropertyValue(n).trim() || '#888888'; }
  function reduced() { return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches; }
  var ISO = [1.4, 1.1, 1.8];

  function create(container, opts) {
    opts = opts || {};
    var V = { ok: false, failed: false, mode: 'assembled', edges: true };
    var renderer, scene, camera, controls, loader, ray, root, ro;
    var items = {};                        // id -> {mesh, edges, mat, geo, base, a, e}
    var gen = 0, raf = 0, disposed = false, anim = null, camAnim = null, needResize = true, sel = null, hov = null, lastDown = null;

    function fail(msg) { V.failed = true; if (opts.onError) opts.onError(msg); }
    try {
      if (typeof THREE === 'undefined' || !THREE.STLLoader || !THREE.OrbitControls) throw new Error('The 3D library did not load.');
      scene = new THREE.Scene();
      camera = new THREE.PerspectiveCamera(45, 1, 0.1, 100000);
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
      renderer.setClearColor(0x000000, 0);
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      renderer.domElement.setAttribute('aria-hidden', 'true');
      container.appendChild(renderer.domElement);
      controls = new THREE.OrbitControls(camera, renderer.domElement);
      controls.enableDamping = true; controls.dampingFactor = 0.08;
      scene.add(new THREE.HemisphereLight(new THREE.Color(token('--ink-2')), new THREE.Color(token('--bg')), 0.6));
      var key = new THREE.DirectionalLight(new THREE.Color(token('--ink')), 0.8); key.position.set(1, 1, 1); scene.add(key);
      var rim = new THREE.DirectionalLight(new THREE.Color(token('--ink-2')), 0.3); rim.position.set(-1, 0.4, -0.8); scene.add(rim);
      root = new THREE.Group(); root.rotation.x = -Math.PI / 2; scene.add(root);      // CAD is Z-up, right-handed; three.js is Y-up: one proper rotation, never a mirror
      loader = new THREE.STLLoader(); ray = new THREE.Raycaster();
      camera.position.set(120, 90, 160);
      V.ok = true;
      ro = new ResizeObserver(function () { needResize = true; }); ro.observe(container);
      renderer.domElement.addEventListener('pointerdown', onDown);
      renderer.domElement.addEventListener('pointerup', onUp);
      renderer.domElement.addEventListener('pointermove', onMove);
      renderer.domElement.addEventListener('pointerleave', function () { setHover(null); });
      loop();
    } catch (e) { fail((e && e.message) || 'WebGL is not available in this browser.'); }

    function size() { var r = container.getBoundingClientRect(); return { w: Math.max(1, Math.floor(r.width)), h: Math.max(1, Math.floor(r.height)) }; }
    function resize() {
      var s = size(); renderer.setSize(s.w, s.h, false);
      renderer.domElement.style.width = s.w + 'px'; renderer.domElement.style.height = s.h + 'px';
      camera.aspect = s.w / s.h; camera.updateProjectionMatrix(); needResize = false;
    }
    function setMatrix(it, m) { it.mesh.matrix.set(m[0], m[1], m[2], m[3], m[4], m[5], m[6], m[7], m[8], m[9], m[10], m[11], m[12], m[13], m[14], m[15]); it.mesh.matrixWorldNeedsUpdate = true; }
    function loop() {
      if (disposed) return;
      raf = requestAnimationFrame(loop);
      if (!V.ok) return;
      if (needResize) resize();
      var now = performance.now();
      if (anim) {
        var t = Math.min(1, (now - anim.t0) / anim.d), e = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
        Object.keys(items).forEach(function (id) { var it = items[id]; setMatrix(it, McA.pasview.interpolate(anim.from === 'assembled' ? it.a : it.e, anim.from === 'assembled' ? it.e : it.a, e)); });
        if (t >= 1) { anim = null; refit(); if (opts.onModeSettled) opts.onModeSettled(V.mode); }
      }
      if (camAnim) {
        var ct = Math.min(1, (now - camAnim.t0) / camAnim.d);
        camera.position.lerpVectors(camAnim.from, camAnim.to, 1 - Math.pow(1 - ct, 3));
        if (ct >= 1) camAnim = null;
      }
      controls.update(); renderer.render(scene, camera);
    }
    function paint() {
      Object.keys(items).forEach(function (id) {
        var it = items[id], m = it.mat;
        if (id === sel) { m.emissive.set(token('--gold')); m.emissiveIntensity = 0.6; }
        else if (id === hov) { m.emissive.set(token('--accent')); m.emissiveIntensity = 0.45; }
        else { m.emissive.set(0x000000); m.emissiveIntensity = 0; }
        it.edges.visible = V.edges;
      });
    }
    function hit(ev) {
      var r = renderer.domElement.getBoundingClientRect();
      ray.setFromCamera(new THREE.Vector2(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1), camera);
      var h = ray.intersectObjects(Object.keys(items).map(function (i) { return items[i].mesh; }), false)[0];
      return h ? h.object.userData.id : null;
    }
    function onDown(ev) { lastDown = { x: ev.clientX, y: ev.clientY }; }
    function onUp(ev) {
      if (!lastDown || Math.abs(ev.clientX - lastDown.x) + Math.abs(ev.clientY - lastDown.y) > 4) return;      // a drag orbits, it does not select
      var id = hit(ev); V.select(id, true);
    }
    function onMove(ev) { if (ev.buttons) return; setHover(hit(ev)); }
    function setHover(id) { if (id === hov) return; hov = id; paint(); if (opts.onHover) opts.onHover(id); }

    function bounds(only) {
      var box = new THREE.Box3(), any = false;
      root.updateMatrixWorld(true);
      Object.keys(items).forEach(function (id) { if (!only || only === id) { box.expandByObject(items[id].mesh); any = true; } });
      return any ? box : null;
    }
    V.fit = function (keepDir) {
      if (!V.ok) return; var box = bounds(sel); if (!box || box.isEmpty()) return;
      var c = box.getCenter(new THREE.Vector3()), r = Math.max(box.getBoundingSphere(new THREE.Sphere()).radius, 1e-3);
      var dir = keepDir ? camera.position.clone().sub(controls.target).normalize() : new THREE.Vector3(ISO[0], ISO[1], ISO[2]).normalize();
      var dist = r / Math.sin((camera.fov * Math.PI / 180) / 2) * 1.1;
      controls.target.copy(c); camera.near = Math.max(r / 1000, 1e-3); camera.far = r * 100; camera.updateProjectionMatrix();
      var to = c.clone().add(dir.multiplyScalar(dist));
      if (reduced()) { camera.position.copy(to); camAnim = null; } else camAnim = { from: camera.position.clone(), to: to, t0: performance.now(), d: 380 };
    };
    V.fitAll = function () { var s = sel; sel = null; V.fit(false); sel = s; };
    function refit() { var s = sel; sel = null; V.fit(true); sel = s; }       // keep the viewing direction, frame the whole assembly in its new pose
    V.resetIso = function () { V.fitAll(); };
    V.setEdges = function (on) { V.edges = !!on; paint(); };
    V.select = function (id, fromUser) { sel = id && items[id] ? id : null; paint(); if (opts.onSelect) opts.onSelect(sel, !!fromUser); };
    V.hover = function (id) { setHover(id && items[id] ? id : null); };
    V.selected = function () { return sel; };
    V.ids = function () { return Object.keys(items); };
    V.setMode = function (mode, animate) {
      if (mode !== 'assembled' && mode !== 'exploded') return;
      var from = V.mode; V.mode = mode;
      if (!V.ok) return;
      if (from === mode && !anim) return;
      if (animate && !reduced() && from !== mode) { anim = { from: from, t0: performance.now(), d: 900 }; }
      else { anim = null; Object.keys(items).forEach(function (id) { setMatrix(items[id], mode === 'exploded' ? items[id].e : items[id].a); }); refit(); if (opts.onModeSettled) opts.onModeSettled(mode); }
    };

    function dropItem(id) {
      var it = items[id]; if (!it) return;
      root.remove(it.mesh); it.mesh.remove(it.edges);
      it.geo.dispose(); it.edgeGeo.dispose(); it.mat.dispose(); it.edgeMat.dispose(); delete items[id];
    }
    V.clear = function () {
      gen++; anim = null; sel = null; hov = null;
      Object.keys(items).forEach(dropItem);
    };
    /* occurrences: validated transforms entries; urlFor(mesh) -> URL. Resolves {loaded, failed:[{id, error}]}; a stale load (job changed) resolves null. */
    V.load = function (occurrences, urlFor) {
      V.clear();
      if (!V.ok) return Promise.resolve({ loaded: 0, failed: [{ id: '*', error: 'viewer unavailable' }] });
      var my = gen, failed = [], loaded = 0, n = occurrences.length, hue = 0;
      return Promise.all(occurrences.map(function (o, i) {
        if (!o.mesh) { failed.push({ id: o.id, error: 'no mesh' }); return null; }
        return new Promise(function (resolve) {
          loader.load(urlFor(o.mesh), function (geo) {
            if (disposed || my !== gen) { geo.dispose(); return resolve(); }
            try {
              geo.computeVertexNormals();
              var col = new THREE.Color().setHSL((i * 0.618033988749895) % 1, 0.2, 0.62);
              var mat = new THREE.MeshStandardMaterial({ color: col, metalness: 0.3, roughness: 0.55, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
              var mesh = new THREE.Mesh(geo, mat); mesh.matrixAutoUpdate = false; mesh.userData.id = o.id;
              var edgeGeo = new THREE.EdgesGeometry(geo, 30), edgeMat = new THREE.LineBasicMaterial({ color: new THREE.Color(token('--ink-3')) });
              var edges = new THREE.LineSegments(edgeGeo, edgeMat); mesh.add(edges);
              var it = { mesh: mesh, mat: mat, geo: geo, edges: edges, edgeGeo: edgeGeo, edgeMat: edgeMat, a: o.assembled, e: o.exploded || o.assembled };
              setMatrix(it, V.mode === 'exploded' ? it.e : it.a);
              root.add(mesh); items[o.id] = it; loaded++;
            } catch (err) { failed.push({ id: o.id, error: (err && err.message) || 'mesh could not be built' }); }
            resolve();
          }, undefined, function () { if (my === gen) failed.push({ id: o.id, error: 'mesh could not be loaded' }); resolve(); });
        });
      })).then(function () {
        if (disposed || my !== gen) return null;
        paint(); V.fitAll();
        return { loaded: loaded, failed: failed, total: n };
      });
    };
    V.dispose = function () {
      disposed = true; cancelAnimationFrame(raf);
      try {
        V.clear(); if (ro) ro.disconnect();
        if (controls) controls.dispose();
        if (renderer) { renderer.dispose(); if (renderer.domElement.parentNode) renderer.domElement.parentNode.removeChild(renderer.domElement); }
      } catch (e) { /* ignore */ }
      V.ok = false;
    };
    V._info = function () { return { items: Object.keys(items).length, geometries: renderer ? renderer.info.memory.geometries : 0 }; };
    return V;
  }
  McA.pasviewer = { create: create };
})();
