/* Sidebar: collapse (64/240, persisted at >=1440), overlay between 800 and 1439, off-canvas below 800. */
(function () {
  'use strict';
  var McA = (window.McA = window.McA || {});
  var overlayOpen = false, menuOpen = false;
  var mqWide, mqMobile, sb, toggle, menuBtn, scrim;

  function ui() { return (McA.store.get().ui) || {}; }
  function apply() {
    var wide = mqWide.matches, mobile = mqMobile.matches;
    var rail = wide ? !!ui().sidebarCollapsed : true;
    if (wide || mobile) overlayOpen = false;
    if (!mobile) menuOpen = false;
    var overlay = !wide && !mobile && overlayOpen;
    var expanded = mobile ? menuOpen : (!rail || overlay);
    var b = document.body;
    b.setAttribute('data-sb', rail ? 'rail' : 'expanded');
    if (overlay) b.setAttribute('data-sb-overlay', 'true'); else b.removeAttribute('data-sb-overlay');
    if (menuOpen) b.setAttribute('data-sb-menu', 'open'); else b.removeAttribute('data-sb-menu');
    sb.classList.toggle('is-collapsed', !expanded);
    toggle.setAttribute('aria-expanded', String(expanded));
    toggle.setAttribute('aria-label', expanded ? 'Collapse sidebar' : 'Expand sidebar');
    menuBtn.setAttribute('aria-expanded', String(menuOpen));
    scrim.hidden = !(overlay || menuOpen);
    if (mobile) { sb.inert = !menuOpen; } else { sb.inert = false; }
  }
  function closeTransient() { if (overlayOpen || menuOpen) { overlayOpen = false; menuOpen = false; apply(); return true; } return false; }

  /* Disclosure groups (Assembly, plus the split groups Workspace / Weldments / Projects). Every group is an accessible disclosure: a toggle (the whole row for
     Assembly, the caret button beside the parent link for split groups) with aria-expanded + aria-controls. Open state is a persisted preference per group
     (mca.ui.sb.<group>); showing a route opens every group that contains it without overwriting the saved preference. */
  var groups = [];
  function gOpen(g) { return g.toggle.getAttribute('aria-expanded') === 'true'; }
  function setGroup(g, open, remember) {
    g.toggle.setAttribute('aria-expanded', String(open)); g.list.hidden = !open;
    g.el.classList.toggle('is-open', open);
    if (remember) McA.persist.set('mca.ui.sb.' + g.name, open);
  }
  function visibleLinks(list) {
    return Array.prototype.slice.call(list.querySelectorAll('a')).filter(function (a) { return !a.closest('[hidden]'); });
  }
  function initGroups() {
    Array.prototype.forEach.call(document.querySelectorAll('#sidebar .sb-group'), function (el) {
      var toggle = el.querySelector(':scope > .sb-group-btn, :scope > .sb-row > .sb-twirl'), list = el.querySelector(':scope > .sb-sublist');
      if (!toggle || !list) return;
      var g = { el: el, name: el.getAttribute('data-group'), toggle: toggle, list: list };
      groups.push(g);
      setGroup(g, McA.persist.get('mca.ui.sb.' + g.name, el.getAttribute('data-default-open') === 'true') === true, false);
      toggle.addEventListener('click', function () { setGroup(g, !gOpen(g), true); });
      toggle.addEventListener('keydown', function (e) {
        if (e.key !== 'ArrowDown') return;
        e.preventDefault(); if (!gOpen(g)) setGroup(g, true, true);
        var l = visibleLinks(list); if (l.length) l[0].focus();
      });
      list.addEventListener('keydown', function (e) {
        if (e.target.closest('.sb-sublist') !== list) return;           // a nested group handles its own keys
        var links = visibleLinks(list), i = links.indexOf(document.activeElement);
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); setGroup(g, false, true); toggle.focus(); return; }
        if (i < 0) return;
        if (e.key === 'ArrowDown') { e.preventDefault(); links[Math.min(i + 1, links.length - 1)].focus(); }
        else if (e.key === 'ArrowUp') { e.preventDefault(); if (i === 0) toggle.focus(); else links[i - 1].focus(); }
        else if (e.key === 'Home') { e.preventDefault(); links[0].focus(); }
        else if (e.key === 'End') { e.preventDefault(); links[links.length - 1].focus(); }
      });
    });
  }

  McA.sidebar = {
    syncRoute: function () {
      groups.forEach(function (g) {
        var cur = !!g.el.querySelector('[aria-current="page"]');           // the router has already set aria-current on the active link
        g.toggle.classList.toggle('has-current', cur);
        g.el.classList.toggle('has-current', cur);
        if (cur && !gOpen(g)) setGroup(g, true, false);
      });
    },
    init: function () {
      initGroups();
      sb = document.getElementById('sidebar'); toggle = document.getElementById('sb-toggle');
      menuBtn = document.getElementById('sb-menu'); scrim = document.getElementById('sb-scrim');
      mqWide = window.matchMedia('(min-width: 1440px)'); mqMobile = window.matchMedia('(max-width: 799.98px)');
      toggle.addEventListener('click', function () {
        if (mqMobile.matches) { menuOpen = false; apply(); menuBtn.focus(); }
        else if (mqWide.matches) McA.dom.setUi({ sidebarCollapsed: !ui().sidebarCollapsed });
        else { overlayOpen = !overlayOpen; apply(); }
      });
      menuBtn.addEventListener('click', function () { menuOpen = !menuOpen; apply(); if (menuOpen) toggle.focus(); });
      scrim.addEventListener('click', closeTransient);
      document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape' && !McA.dialog.isOpen() && closeTransient()) { e.preventDefault(); (mqMobile.matches ? menuBtn : toggle).focus(); }
      });
      sb.addEventListener('click', function (e) { if (e.target.closest('a.sb-item') && !mqWide.matches) closeTransient(); });
      [mqWide, mqMobile].forEach(function (m) { m.addEventListener('change', apply); });
      McA.store.subscribe(function (s) { return s.ui && s.ui.sidebarCollapsed; }, apply);
      McA.store.subscribe(function (s) { var r = s.run && s.run.state; return r === 'running' || r === 'queued'; }, function (on) {
        var dot = sb.querySelector('.sb-run'); var item = dot.parentNode;
        dot.hidden = !on; item.classList.toggle('is-running', on);
        dot.setAttribute('aria-hidden', 'true');
        var lbl = item.querySelector('.sb-label'); lbl.setAttribute('data-running', on ? 'true' : 'false');
        item.setAttribute('aria-label', on ? '2D → 3D Workspace, pipeline running' : '2D → 3D Workspace');
      });
      apply();
    },
    reset: function () { McA.dom.setUi({ sidebarCollapsed: false }); },
  };
})();
