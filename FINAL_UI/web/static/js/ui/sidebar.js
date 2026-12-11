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

  /* Assembly group: an accessible disclosure (button + aria-expanded + aria-controls). Open state is a persisted sidebar preference
     (mca.ui.sb.assembly); opening the Assembly route also opens it. Works in the icon rail: the two mode icons show with tooltips. */
  var GROUP_KEY = 'mca.ui.sb.assembly', gBtn, gList;
  function groupOpen() { return gBtn.getAttribute('aria-expanded') === 'true'; }
  function setGroup(open, remember) {
    gBtn.setAttribute('aria-expanded', String(open)); gList.hidden = !open;
    gBtn.closest('.sb-group').classList.toggle('is-open', open);
    if (remember) McA.persist.set(GROUP_KEY, open);
  }
  function initGroup() {
    gBtn = document.getElementById('sb-asm-btn'); gList = document.getElementById('sb-asm-list');
    if (!gBtn || !gList) return;
    setGroup(McA.persist.get(GROUP_KEY, false) === true, false);
    gBtn.addEventListener('click', function () { setGroup(!groupOpen(), true); });
    gBtn.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown' && groupOpen()) { e.preventDefault(); gList.querySelector('a').focus(); }
      else if (e.key === 'ArrowDown' && !groupOpen()) { e.preventDefault(); setGroup(true, true); gList.querySelector('a').focus(); }
    });
    gList.addEventListener('keydown', function (e) {
      var links = Array.prototype.slice.call(gList.querySelectorAll('a')), i = links.indexOf(document.activeElement);
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); setGroup(false, true); gBtn.focus(); return; }
      if (i < 0) return;
      if (e.key === 'ArrowDown') { e.preventDefault(); links[Math.min(i + 1, links.length - 1)].focus(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); if (i === 0) gBtn.focus(); else links[i - 1].focus(); }
      else if (e.key === 'Home') { e.preventDefault(); links[0].focus(); }
      else if (e.key === 'End') { e.preventDefault(); links[links.length - 1].focus(); }
    });
  }

  McA.sidebar = {
    syncRoute: function (page) {
      if (!gBtn) return;
      var on = page === 'assembly';
      gBtn.classList.toggle('has-current', on);
      if (on && !groupOpen()) setGroup(true, false);             // showing the route opens its group without overwriting the saved preference
    },
    init: function () {
      initGroup();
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
        item.setAttribute('aria-label', on ? 'Workspace, pipeline running' : 'Workspace');
      });
      apply();
    },
    reset: function () { McA.dom.setUi({ sidebarCollapsed: false }); },
  };
})();
