/* MIR MEDIA LABS — @Name list for any prompt box.
   Mention.watch('#a,#b')  → typing @ in a matching textarea / input lists your CAST characters.
   Picking one inserts @Name; the server swaps it for the character + its reference sheet (characters.expand_mentions).
   Same names and rules as the lab prompt (index.html). */
(function () {
  if (window.Mention) return;
  var LIST = { t: 0, items: [] }, BOX = null, CUR = null, SEL = 0;
  var css = '#mention-ac{position:fixed;z-index:99996;min-width:240px;max-width:340px;max-height:300px;overflow:auto;background:var(--panel,#15161a);' +
    'border:1px solid rgba(255,255,255,.14);border-radius:12px;box-shadow:0 14px 44px rgba(0,0,0,.55);padding:4px;color:var(--ink,#eee);font-size:13px}' +
    '#mention-ac .mn-i{display:flex;align-items:center;gap:9px;padding:5px 7px;border-radius:9px;cursor:pointer}' +
    '#mention-ac .mn-i.sel,#mention-ac .mn-i:hover{background:rgba(255,255,255,.08)}' +
    '#mention-ac img{width:30px;height:38px;object-fit:cover;border-radius:6px;background:#0006;flex:none}' +
    '#mention-ac code{font-weight:600;color:var(--acc,#f5b041);font-family:inherit}#mention-ac small{display:block;opacity:.6;font-size:11px}';
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function key(s) { return String(s || '').toLowerCase().replace(/[^a-z0-9]/g, ''); }
  function get(u) { return fetch(u, { credentials: 'same-origin' }).then(function (r) { return r.json(); }).catch(function () { return {}; }); }
  function load() {
    if (Date.now() - LIST.t < 60000) return Promise.resolve();
    LIST.t = Date.now();
    return get('/api/char').then(function (d) {
      var thumb = function (c, ks) { var k = ks.filter(function (x) { return c.files[x]; })[0];
        return k ? '/api/assets/file?id=' + encodeURIComponent(c.id) + '&f=' + encodeURIComponent(c.files[k]) : ''; };
      LIST.items = (d.characters || []).filter(function (c) { return c.name && c.files && (c.files.ref_sheet || c.files.copycat || c.files.front || c.files.hero); })
        .map(function (c) { return { name: c.name, img: thumb(c, ['hero', 'front', 'ref_sheet']), what: 'CAST character' + (c.files.ref_sheet ? ' · reference sheet attached' : '') }; });
    });
  }
  function close() { if (BOX) BOX.style.display = 'none'; CUR = null; }
  function match(el) { var pos = el.selectionStart == null ? el.value.length : el.selectionStart, m = el.value.slice(0, pos).match(/(^|\s)@([\w-]*)$/); return m ? { pos: pos, q: m[2] } : null; }
  function show(el) {
    var m = match(el); if (!m) return close();
    load().then(function () {
      var m2 = match(el); if (!m2 || document.activeElement !== el) return close();
      var q = key(m2.q), it = LIST.items.filter(function (c) { return key(c.name).indexOf(q) === 0; }).slice(0, 8);
      if (!it.length) return close();
      if (!BOX) {
        var st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
        BOX = document.createElement('div'); BOX.id = 'mention-ac'; document.body.appendChild(BOX);
        BOX.addEventListener('mousedown', function (e) { e.preventDefault(); var b = e.target.closest('.mn-i'); if (b) pick(+b.dataset.i); });
      }
      CUR = { el: el, items: it }; SEL = 0;
      BOX.innerHTML = it.map(function (c, i) { return '<div class="mn-i' + (i ? '' : ' sel') + '" data-i="' + i + '">' + (c.img ? '<img src="' + esc(c.img) + '" alt="">' : '') +
        '<div><code>@' + esc(c.name.replace(/\s+/g, '')) + '</code><small>' + esc(c.what) + '</small></div></div>'; }).join('');
      var r = el.getBoundingClientRect(), h = Math.min(300, it.length * 50 + 8);
      BOX.style.display = 'block'; BOX.style.left = Math.max(8, Math.min(r.left, innerWidth - 348)) + 'px';
      BOX.style.top = (r.bottom + h + 8 < innerHeight ? r.bottom + 4 : Math.max(8, r.top - h - 4)) + 'px';
    });
  }
  function pick(i) {
    if (!CUR) return; var el = CUR.el, c = CUR.items[i], m = match(el); close(); if (!c || !m) return;
    var start = m.pos - m.q.length - 1, tag = '@' + c.name.replace(/\s+/g, '') + ' ';
    el.value = el.value.slice(0, start) + tag + el.value.slice(m.pos);
    el.selectionStart = el.selectionEnd = start + tag.length; el.focus();
    el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true }));
  }
  function mark(i) { SEL = (i + CUR.items.length) % CUR.items.length; BOX.querySelectorAll('.mn-i').forEach(function (b, n) { b.classList.toggle('sel', n === SEL); }); }
  function watch(sel) {
    document.addEventListener('input', function (e) { if (e.target.matches && e.target.matches(sel)) show(e.target); }, true);
    document.addEventListener('keydown', function (e) {
      if (!CUR || e.target !== CUR.el) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); e.stopPropagation(); mark(SEL + (e.key === 'ArrowDown' ? 1 : -1)); }
      else if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); e.stopPropagation(); pick(SEL); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
    }, true);
    document.addEventListener('focusout', function (e) { if (CUR && e.target === CUR.el) setTimeout(close, 120); }, true);
    window.addEventListener('scroll', close, true); window.addEventListener('resize', close);
    load();
  }
  window.Mention = { watch: watch };
})();
