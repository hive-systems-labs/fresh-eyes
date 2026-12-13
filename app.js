/* fresh-eyes viewer. Plain JavaScript, no dependencies, no network requests.
   Every string that comes from the data is inserted with textContent or setAttribute. */
(function () {
  'use strict';

  var V = window.FEVerify;
  var REAL = ['data/report-found.js', 'data/report-fixed.js', 'data/runlog-found.js', 'data/runlog-fixed.js'];
  var FIXTURE = REAL.map(function (p) { return p.replace('data/', 'data/fixture/'); });
  /* The auditor's own Markdown, so the download is the same text as data/report-<label>.md. Optional. */
  var MARKDOWN = ['data/report-found.md.js', 'data/report-fixed.md.js'];
  var VIEWS = ['found', 'fixed'];

  var SEVERITIES = ['critical', 'high', 'medium', 'low'];
  var STATUSES = ['confirmed', 'likely', 'not_verified'];
  var SEV = {
    critical: { label: 'Critical', bars: 4 },
    high: { label: 'High', bars: 3 },
    medium: { label: 'Medium', bars: 2 },
    low: { label: 'Low', bars: 1 }
  };
  var STATUS = {
    confirmed: {
      label: 'Confirmed',
      short: 'Shown directly. Evidence attached.',
      meaning: 'Shown directly: by a probe request, by a run of the assistant test cases, or by lines of code whose effect does not depend on how the app is run. The evidence is attached.'
    },
    likely: {
      label: 'Likely',
      short: 'The code suggests it. Not proven.',
      meaning: 'The code suggests it, but we ran nothing that proves it. The finding says what would confirm it.'
    },
    not_verified: {
      label: 'Not verified',
      short: 'Could not be inspected. Not a pass.',
      meaning: 'We could not inspect this from what we were given. It is an open question, not a pass. The finding says what access we need.'
    }
  };
  var RETEST = { still_open: 'Still open', 'new': 'New since the first review' };
  var VIEW_LABEL = { found: 'First review', fixed: 'Re-test after fixes' };
  var SECTIONS = [
    ['summary', 'Summary'], ['findings', 'Findings'], ['access', 'Access matrix'],
    ['evals', 'Assistant evaluation'], ['coverage', 'Not inspected'], ['runlog', 'Run log']
  ];
  var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

  // ------------------------------------------------------------------ small helpers
  function add(el, child) {
    if (child === null || child === undefined || child === false) return;
    if (Array.isArray(child)) { child.forEach(function (c) { add(el, c); }); return; }
    el.appendChild(typeof child === 'object' ? child : document.createTextNode(String(child)));
  }
  function h(tag, attrs) {
    var el = document.createElement(tag), k, v, i;
    for (k in attrs || {}) {
      v = attrs[k];
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'text') el.textContent = String(v);
      else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? '' : String(v));
    }
    for (i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function svg(cls, parts) {
    var ns = 'http://www.w3.org/2000/svg', s = document.createElementNS(ns, 'svg');
    s.setAttribute('viewBox', '0 0 16 16'); s.setAttribute('aria-hidden', 'true'); s.setAttribute('focusable', 'false');
    s.setAttribute('class', 'ic ' + cls);
    parts.forEach(function (p) {
      var n = document.createElementNS(ns, p[0]), k;
      for (k in p[1]) n.setAttribute(k, p[1][k]);
      s.appendChild(n);
    });
    return s;
  }
  var LINE = { fill: 'none', stroke: 'currentColor', 'stroke-width': '2', 'stroke-linecap': 'round', 'stroke-linejoin': 'round' };
  function withLine(extra) { var o = {}, k; for (k in LINE) o[k] = LINE[k]; for (k in extra) o[k] = extra[k]; return o; }
  function icon(name) {
    if (name === 'check') return svg('ic-check', [['path', withLine({ d: 'M3 8.5l3.2 3.2L13 4.8' })]]);
    if (name === 'cross') return svg('ic-cross', [['path', withLine({ d: 'M4 4l8 8M12 4l-8 8' })]]);
    if (name === 'chev') return svg('ic-chev', [['path', withLine({ d: 'M4 6l4 4 4-4' })]]);
    if (name === 'dash') return svg('ic-dash', [['path', withLine({ d: 'M4 8h8' })]]);
    if (name === 'confirmed') return svg('ic-st', [['circle', { cx: 8, cy: 8, r: 7, fill: 'currentColor' }], ['path', { d: 'M4.6 8.3l2.3 2.3 4.5-4.7', fill: 'none', stroke: '#fff', 'stroke-width': '1.8', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'class': 'knock' }]]);
    if (name === 'likely') return svg('ic-st', [['circle', { cx: 8, cy: 8, r: 6.2, fill: 'none', stroke: 'currentColor', 'stroke-width': '1.6' }], ['path', { d: 'M8 1.8a6.2 6.2 0 0 1 0 12.4z', fill: 'currentColor' }]]);
    if (name === 'not_verified') return svg('ic-st', [['circle', { cx: 8, cy: 8, r: 6.2, fill: 'none', stroke: 'currentColor', 'stroke-width': '1.6', 'stroke-dasharray': '2.6 2.3' }]]);
    return svg('ic-x', []);
  }
  function bars(n) {
    var parts = [], i;
    for (i = 0; i < 4; i++) {
      parts.push(['rect', { x: 1 + i * 3.8, y: 11 - i * 3, width: 2.8, height: 4 + i * 3, rx: 0.6, fill: 'currentColor', opacity: i < n ? '1' : '0.22' }]);
    }
    return svg('ic-bars', parts);
  }
  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : (many || one + 's')); }
  function num(n) { return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }
  function estimateText(e) {
    if (!e || typeof e.min !== 'number' || typeof e.max !== 'number') return 'No estimate until it can be inspected';
    if (e.min === e.max) return e.min + (e.min === 1 ? ' hour' : ' hours');
    return e.min + ' to ' + e.max + (e.max === 1 ? ' hour' : ' hours');
  }
  function dateText(iso) {
    var d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso);
    function two(x) { return (x < 10 ? '0' : '') + x; }
    return d.getUTCDate() + ' ' + MONTHS[d.getUTCMonth()] + ' ' + d.getUTCFullYear() + ', ' + two(d.getUTCHours()) + ':' + two(d.getUTCMinutes()) + ' UTC';
  }
  function roleLabel(role) {
    var m;
    if (role === 'anon') return 'Not signed in';
    m = /^(owner|staff|admin|member)_([a-z0-9]+)$/i.exec(String(role));
    if (m) return m[1].charAt(0).toUpperCase() + m[1].slice(1) + ', company ' + m[2].toUpperCase();
    return String(role);
  }
  function accessWord(v) { return v === 'allow' ? 'Allowed' : v === 'deny' ? 'Denied' : v === 'not_run' ? 'Not run' : String(v); }
  function sevLabel(f) { return (SEV[f.severity] ? SEV[f.severity].label : String(f.severity)) + (f.status === 'not_verified' ? ', if there is a problem' : ''); }
  function statusLabel(s) { return STATUS[s] ? STATUS[s].label : String(s); }

  function sevBadge(f) {
    return h('span', { 'class': 'badge sev sev-' + (SEV[f.severity] ? f.severity : 'low') }, bars(SEV[f.severity] ? SEV[f.severity].bars : 0), h('span', { text: sevLabel(f) }));
  }
  function statusBadge(status) {
    return h('span', { 'class': 'badge st st-' + (STATUS[status] ? status : 'not_verified') }, icon(STATUS[status] ? status : 'not_verified'), h('span', { text: statusLabel(status) }));
  }

  // ------------------------------------------------------------------ data loading
  function loadScripts(paths, done) {
    var left = paths.length, ok = true;
    paths.forEach(function (p) {
      var s = document.createElement('script');
      s.src = p; s.async = false;
      s.onload = function () { if (--left === 0) done(ok); };
      s.onerror = function () { ok = false; if (--left === 0) done(ok); };
      document.head.appendChild(s);
    });
  }
  function complete() {
    var d = window.FRESH_EYES, l = window.FRESH_EYES_LOG;
    return !!(d && l && d.found && d.fixed && Array.isArray(l.found) && Array.isArray(l.fixed));
  }
  /* Loads the auditor's files from data/. When any of them is missing, loads the
     hand-made fixture from data/fixture/ instead and says so. "?data=fixture" forces it. */
  function loadData(done) {
    window.FRESH_EYES = window.FRESH_EYES || {};
    window.FRESH_EYES_LOG = window.FRESH_EYES_LOG || {};
    function fixture() {
      window.FRESH_EYES = {}; window.FRESH_EYES_LOG = {};
      loadScripts(FIXTURE, function () { done({ fixture: true, ok: complete() }); });
    }
    if (/[?&]data=fixture\b/.test(location.search)) { fixture(); return; }
    loadScripts(REAL, function (ok) {
      if (!(ok && complete())) { fixture(); return; }
      window.FRESH_EYES_MD = window.FRESH_EYES_MD || {};
      loadScripts(MARKDOWN, function () { done({ fixture: false, ok: true }); });
    });
  }

  // ------------------------------------------------------------------ pure functions (also used by test.html)
  function countBy(findings) {
    var out = {}, tot = {};
    SEVERITIES.forEach(function (s) { out[s] = {}; STATUSES.forEach(function (t) { out[s][t] = 0; }); });
    STATUSES.forEach(function (t) { tot[t] = 0; });
    findings.forEach(function (f) {
      if (out[f.severity] && out[f.severity][f.status] !== undefined) { out[f.severity][f.status]++; tot[f.status]++; }
    });
    return { cells: out, status: tot };
  }
  function haystack(f) {
    var loc = f.location || {};
    return [f.id, f.title, f.why, f.fix, f.how_we_know, f.needs, f.area, f.rule, f.key, loc.file, sevLabel(f), statusLabel(f.status)]
      .filter(function (x) { return typeof x === 'string'; }).join('\n').toLowerCase();
  }
  /* filters: { severity: [..], status: [..], area: '', q: '' }. An empty list means "all". */
  function filterFindings(findings, filters) {
    filters = filters || {};
    var sev = filters.severity || [], st = filters.status || [], area = filters.area || '';
    var words = String(filters.q || '').toLowerCase().split(/\s+/).filter(Boolean);
    return findings.filter(function (f) {
      if (sev.length && sev.indexOf(f.severity) < 0) return false;
      if (st.length && st.indexOf(f.status) < 0) return false;
      if (area && f.area !== area) return false;
      if (words.length) { var hay = haystack(f); return words.every(function (w) { return hay.indexOf(w) >= 0; }); }
      return true;
    });
  }
  function probeIndex(report) {
    var map = {};
    (report.findings || []).forEach(function (f) {
      (f.evidence || []).forEach(function (e) { if (e && e.kind === 'probe' && e.probe_id && !map[e.probe_id]) map[e.probe_id] = f.id; });
    });
    return map;
  }
  /* The finding behind a contradiction cell: the one that carries this probe as evidence, or,
     when the auditor attached only some of the probes, one that carries a probe of the same row. */
  function findingForCell(report, cell) {
    var map = probeIndex(report), id = String(cell.probe_id || ''), prefix = id.split(':')[0], k;
    if (map[id]) return map[id];
    if (prefix && prefix !== id) for (k in map) if (k.indexOf(prefix + ':') === 0) return map[k];
    return null;
  }
  function findingForScenario(report, sc) {
    var map = probeIndex(report), k;
    if (map[sc.id]) return map[sc.id];
    for (k in map) if (k.indexOf(sc.id + ':') === 0 || k.indexOf(sc.id + '.') === 0 || k.indexOf(sc.id + '/') === 0) return map[k];
    return null;
  }
  function findingForCoverage(report, item) {
    var hit = (report.findings || []).filter(function (f) { return f.status === 'not_verified' && (f.key === item.id || f.title === item.what); })[0];
    return hit ? hit.id : null;
  }
  function honestItems(report) {
    var name = report.target && report.target.name ? String(report.target.name).replace(/\s*\([^)]*\)\s*$/, '') || 'The sample app' : 'The sample app';
    return [
      ['Invented app.', name + ' is a small sample app we wrote for this demo. It has no users and no real data.'],
      ['Planted flaws.', 'We put the flaws there on purpose, so the review has something to find. The repository holds the answer key.'],
      [report.probes && report.probes.ran ? 'Local stand-in server.' : 'Probes did not run.', (report.probes && report.probes.note) || 'The report does not say where the probes ran.'],
      ['Scripted assistant.', (report.evals && report.evals.note) || 'The report does not say where the assistant outputs come from.'],
      ['Studio demo.', 'We are Hive Systems Labs and we built this to show how we report. It is an open source demo with synthetic data, not a client engagement, and it certifies nothing.']
    ];
  }

  // Markdown -----------------------------------------------------------------
  function mdCell(s) { return String(s === null || s === undefined ? '' : s).replace(/\|/g, '\\|').replace(/\r?\n/g, ' '); }
  function mdFence(text) { var f = '```'; while (text.indexOf(f) >= 0) f += '`'; return f; }
  function mdCode(e) {
    var hl = e.highlight || [], width = String(e.start + e.lines.length - 1).length;
    var body = e.lines.map(function (line, i) {
      var n = String(e.start + i);
      while (n.length < width) n = ' ' + n;
      return (hl.indexOf(e.start + i) >= 0 ? '> ' : '  ') + n + ' | ' + line;
    }).join('\n');
    var f = mdFence(body);
    return f + '\n' + body + '\n' + f;
  }
  function mdEvidence(e) {
    if (e.kind === 'code') {
      return '- Code, `' + e.file + '`, from line ' + e.start + ' (flagged lines start with `>`):\n\n' + mdCode(e).replace(/^/gm, '  ') + '\n';
    }
    if (e.kind === 'probe') {
      return '- Probe' + (e.probe_id ? ' ' + e.probe_id : '') + (e.as ? ', sent as ' + roleLabel(e.as) + ' (`' + e.as + '`)' : '') + ': `' + e.method + ' ' + e.path + '`' +
        (e.status !== undefined && e.status !== null ? ' returned status ' + e.status + '.' : '.') + (e.result ? ' ' + e.result + '.' : '').replace(/\.\.$/, '.') +
        (e.log_seq !== undefined && e.log_seq !== null ? ' Run log entry ' + e.log_seq + '.' : '');
    }
    if (e.kind === 'eval') {
      return '- Assistant evaluation: case ' + e.case_id + (e.version ? ' with prompt ' + e.version : '') + ' failed' + ((e.failed || []).length ? ' the checks `' + e.failed.join('`, `') + '`.' : '.');
    }
    return '- Note: ' + (e.text || e.note || '');
  }
  function toMarkdown(report) {
    var L = [], r = report, counts = countBy(r.findings || []), am = r.access_matrix || {}, ev = r.evals || {}, cov = r.coverage || {};
    function p(s) { L.push(s === undefined ? '' : s); }
    p('# Review: ' + (r.target ? r.target.name : ''));
    p();
    p((VIEW_LABEL[r.label] || r.label) + '. Generated ' + dateText(r.generated_at) + ' by ' + r.tool.name + ' ' + r.tool.version + '.');
    p();
    p('> **Read this first: it is a demo.**');
    honestItems(r).forEach(function (it) { p('> - **' + it[0] + '** ' + it[1]); });
    p();
    p('## Summary');
    p();
    p('| Severity | Confirmed | Likely | Not verified | Total |');
    p('|---|---:|---:|---:|---:|');
    SEVERITIES.forEach(function (s) {
      var c = counts.cells[s];
      p('| ' + SEV[s].label + ' | ' + c.confirmed + ' | ' + c.likely + ' | ' + c.not_verified + ' | ' + (c.confirmed + c.likely + c.not_verified) + ' |');
    });
    p();
    if (counts.status.not_verified) { p('The not verified column holds the open questions: things we could not inspect. Their severity says how much it would matter if there is a problem. We use high at most, never critical, because we have not seen a problem.'); p(); }
    if (r.summary && r.summary.estimate_hours) p('Estimated work for the findings that have an estimate: ' + estimateText(r.summary.estimate_hours) + '.' + (r.summary.estimate_note ? ' ' + r.summary.estimate_note : ''));
    if (r.probes) p((r.probes.ran ? plural(r.probes.total, 'probe') + ' (' + probeParts(r).replace(/\.$/, '') + '), ' + r.probes.contradictions + ' contradict the app owner\'s access statement. ' : 'Probes did not run. ') + (r.probes.note || ''));
    p();
    p('### What the statuses mean');
    p();
    STATUSES.forEach(function (s) { p('- **' + STATUS[s].label + '** (' + counts.status[s] + '): ' + STATUS[s].meaning); });
    p();
    p('## Findings');
    SEVERITIES.forEach(function (s) {
      var list = (r.findings || []).filter(function (f) { return f.severity === s; });
      if (!list.length) return;
      p();
      p('### ' + SEV[s].label + ' (' + list.length + ')');
      list.forEach(function (f) {
        p();
        p('#### ' + f.id + ' ' + f.title);
        p();
        p('- Severity: ' + sevLabel(f));
        p('- Status: ' + statusLabel(f.status) + '. ' + (STATUS[f.status] ? STATUS[f.status].meaning : ''));
        if (f.retest) p('- Re-test: ' + (RETEST[f.retest.state] || f.retest.state) + (f.retest.previous_status ? ' (was ' + statusLabel(f.retest.previous_status).toLowerCase() + ')' : ''));
        if (f.area) p('- Area: ' + f.area);
        if (f.location && f.location.file) p('- Where: `' + f.location.file + '`' + (f.location.line ? ', line ' + f.location.line + (f.location.end_line && f.location.end_line !== f.location.line ? ' to ' + f.location.end_line : '') : ''));
        p('- Estimate: ' + estimateText(f.estimate_hours));
        p();
        p('**Why it matters.** ' + f.why);
        p();
        p('**How we know.** ' + f.how_we_know);
        if (f.needs) { p(); p('**' + (f.status === 'not_verified' ? 'What we need to inspect it.' : 'What would confirm it.') + '** ' + f.needs); }
        if ((f.evidence || []).length) {
          p(); p('**Evidence**'); p();
          f.evidence.forEach(function (e) { p(mdEvidence(e)); });
        }
        p();
        p('**Suggested fix.** ' + f.fix);
      });
    });
    if ((r.resolved || []).length) {
      p(); p('## Resolved since the first review'); p();
      r.resolved.forEach(function (x) {
        p('- **' + (x.id ? x.id + ' ' : '') + x.title + '** (' + (SEV[x.severity] ? SEV[x.severity].label : x.severity) + (x.previous_status ? ', was ' + statusLabel(x.previous_status).toLowerCase() : '') + '). ' + x.how_we_know);
      });
    }
    p(); p('## Access matrix'); p();
    p('Each cell shows what we observed. A cell marked CONTRADICTION differs from the app owner\'s access statement.');
    p();
    p('| Resource | Action | ' + (am.roles || []).map(function (x) { return mdCell(roleLabel(x)); }).join(' | ') + ' |');
    p('|---|---|' + (am.roles || []).map(function () { return '---|'; }).join(''));
    (am.rows || []).forEach(function (row) {
      p('| ' + mdCell(row.resource) + ' | ' + mdCell(row.action) + ' | ' + (am.roles || []).map(function (role) {
        var c = (row.cells || []).filter(function (x) { return x.role === role; })[0];
        if (!c) return '';
        if (c.observed === 'not_run') return 'Not run (expected ' + accessWord(c.expected).toLowerCase() + ')';
        return c.ok ? accessWord(c.observed) : 'CONTRADICTION: ' + accessWord(c.observed).toLowerCase() + ', expected ' + accessWord(c.expected).toLowerCase();
      }).join(' | ') + ' |');
    });
    if ((am.scenarios || []).length) {
      p(); p('| Scenario | Expected | Observed | Result |'); p('|---|---|---|---|');
      am.scenarios.forEach(function (s) { p('| ' + mdCell(s.title) + ' | ' + mdCell(s.expected) + ' | ' + mdCell(s.observed) + ' | ' + (s.ok ? 'As expected' : 'CONTRADICTION') + ' |'); });
    }
    p(); p('## Assistant evaluation'); p();
    if (ev.note) { p(ev.note); p(); }
    (ev.versions || []).forEach(function (v) { var t = (ev.totals || {})[v] || {}; p('- Prompt ' + v + ': ' + t.pass + ' of ' + t.total + ' cases pass.'); });
    p('- Regressions: ' + ((ev.regressions || []).length ? ev.regressions.join(', ') : 'none') + '.');
    p('- Improvements: ' + ((ev.improvements || []).length ? ev.improvements.join(', ') : 'none') + '.');
    p();
    p('| Case | Title | ' + (ev.versions || []).join(' | ') + ' |');
    p('|---|---|' + (ev.versions || []).map(function () { return '---|'; }).join(''));
    (ev.cases || []).forEach(function (c) {
      p('| ' + mdCell(c.id) + ' | ' + mdCell(c.title) + ' | ' + (ev.versions || []).map(function (v) {
        var res = (c.results || {})[v]; if (!res) return '';
        return res.pass ? 'Pass' : 'Fail: ' + mdCell((res.failed || []).join(', '));
      }).join(' | ') + ' |');
    });
    p(); p('## What we did not inspect'); p();
    p('These are open questions, not passes.'); p();
    (cov.not_inspected || []).forEach(function (c) { p('- **' + c.what + '.** ' + c.why + ' Needed: ' + c.needs); });
    p(); p('### What we did inspect'); p();
    (cov.inspected || []).forEach(function (c) { p('- ' + c.what + ': ' + c.how); });
    p(); p('## Run log'); p();
    if (r.runlog) p(num(r.runlog.entries) + ' entries in a SHA-256 hash chain. Head: `' + r.runlog.head + '`.');
    p();
    return L.join('\n');
  }

  // ------------------------------------------------------------------ page state
  var DATA = null, LOGS = null, INFO = null;
  var state = { view: 'found', open: {}, filters: { severity: [], status: [], area: '', q: '' } };
  var logState = null;
  var lastExport = null;
  var smokeMode = false;
  function $(sel, rootEl) { return (rootEl || document).querySelector(sel); }
  function $all(sel, rootEl) { return Array.prototype.slice.call((rootEl || document).querySelectorAll(sel)); }
  function report() { return DATA[state.view]; }
  function say(msg) { var live = $('#live'); if (live) { live.textContent = ''; live.textContent = msg; } }
  function findingById(id) { return (report().findings || []).filter(function (f) { return f.id === id; })[0] || null; }
  function domId(prefix, id) { return prefix + String(id).replace(/[^A-Za-z0-9_-]/g, '_'); }

  function isView(v) { return VIEWS.indexOf(v) >= 0 && Object.prototype.hasOwnProperty.call(DATA, v) && !!DATA[v]; }
  /* push: a navigation the Back button should undo (a view switch, a jump to a finding). */
  function setHash(target, push) {
    var hash = '#' + state.view + (target ? '/' + target : '');
    if (location.hash === hash) return;
    try { history[push ? 'pushState' : 'replaceState'](null, '', hash); } catch (err) { location.hash = hash; }
  }
  function parseHash() {
    var raw = location.hash.replace(/^#/, ''), parts;
    try { raw = decodeURIComponent(raw); } catch (err) { /* a stray % stays as it is */ }
    parts = raw.split('/');
    return { view: parts[0], target: parts.slice(1).join('/') };
  }
  function hashNote(text) {
    var note = $('#hash-note');
    if (!note) return;
    note.hidden = !text;
    note.textContent = text || '';
  }
  function scrollToEl(el, focusEl) {
    if (!el) return;
    el.scrollIntoView({ block: 'start' });
    var f = focusEl || el;
    if (f && f.focus) { try { f.focus({ preventScroll: true }); } catch (err) { f.focus(); } }
  }

  // ------------------------------------------------------------------ rendering: top
  function renderHonest() {
    var ul = $('#honest');
    ul.textContent = '';
    honestItems(report()).forEach(function (it) { ul.appendChild(h('li', null, h('b', { text: it[0] }), ' ', it[1])); });
    var note = $('#fixture-note');
    if (INFO.fixture) {
      note.hidden = false;
      note.textContent = 'Sample data, not the review. The auditor\'s output files were not found in data/, so this page shows a small hand-made fixture from data/fixture/. Its numbers do not match the README. Run python auditor/build_demo_data.py to create the real files.';
    } else note.hidden = true;
  }
  function renderNav() {
    var nav = $('#secnav');
    nav.textContent = '';
    SECTIONS.forEach(function (s) {
      nav.appendChild(h('a', { href: '#' + state.view + '/' + s[0], 'data-sec': s[0], text: s[1] }));
    });
  }

  // ------------------------------------------------------------------ rendering: summary
  function sectionHead(id, title, extra) {
    return h('div', { 'class': 'sec-head' }, h('h2', { id: 'h-' + id, text: title }), extra);
  }
  /* "16 findings and 10 open questions": the things we could not inspect are never counted as findings. */
  function itemsText(list) {
    var q = list.filter(isQuestion).length, n = list.length - q;
    return plural(n, 'finding') + (q ? ' and ' + plural(q, 'open question') : '');
  }
  function isQuestion(f) { return f.status === 'not_verified'; }
  function renderSummary() {
    var r = report(), fs = r.findings || [], counts = countBy(fs), fixed = !!(r.resolved && r.resolved.length) || fs.some(function (f) { return f.retest; });
    var real = fs.filter(function (f) { return f.status !== 'not_verified'; }).length;
    var withEst = fs.filter(function (f) { return f.estimate_hours; }).length;
    var sec = h('section', { id: 'summary', 'class': 'sec', 'aria-labelledby': 'h-summary' });
    add(sec, sectionHead('summary', 'Summary', h('div', { 'class': 'btns noprint' },
      h('button', { type: 'button', id: 'btn-md', text: 'Download report (Markdown)', onclick: exportMarkdown }),
      h('button', { type: 'button', id: 'btn-print', text: 'Print or save as PDF', onclick: function () { window.print(); } }))));
    var t = r.target || {};
    add(sec, h('p', { 'class': 'meta' },
      h('b', { text: t.name || '' }), ' · ', VIEW_LABEL[state.view], ' · ',
      typeof t.files === 'number' ? num(t.files) + ' files' : null, typeof t.lines === 'number' ? ', ' + num(t.lines) + ' lines' : null,
      ' · generated ', dateText(r.generated_at), ' · ', (r.tool ? r.tool.name + ' ' + r.tool.version : '')));

    var lead;
    if (fixed) {
      var still = fs.filter(function (f) { return f.retest && f.retest.state === 'still_open'; }).length;
      var fresh = fs.filter(function (f) { return f.retest && f.retest.state === 'new'; }).length;
      lead = plural((r.resolved || []).length, 'finding') + ' from the first review ' + ((r.resolved || []).length === 1 ? 'is' : 'are') + ' resolved. ' +
        plural(still, 'item') + (still === 1 ? ' is' : ' are') + ' still open and ' + (fresh === 0 ? 'none are new' : plural(fresh, 'new one') + (fresh === 1 ? ' appeared' : ' appeared')) + '. ' +
        counts.status.not_verified + ' of the open items are things we still could not inspect.';
    } else {
      lead = 'We report ' + plural(real, 'finding') + ' and ' + plural(counts.status.not_verified, 'thing') + ' we could not inspect. ' +
        counts.status.confirmed + ' of the findings ' + (counts.status.confirmed === 1 ? 'is' : 'are') + ' confirmed with evidence. ' +
        counts.status.likely + (counts.status.likely === 1 ? ' is' : ' are') + ' likely, and each says what would confirm it.';
    }
    add(sec, h('p', { 'class': 'lead', id: 'summary-lead', text: lead }));
    var critical = fs.filter(function (f) { return f.severity === 'critical'; });
    if (critical.length) {
      add(sec, h('div', { 'class': 'critlist', id: 'summary-critical' },
        h('h3', { 'class': 'eyebrow', text: 'The ' + plural(critical.length, 'critical finding') }),
        h('ul', null, critical.map(function (f) {
          return h('li', null, h('a', { href: '#' + state.view + '/' + f.id, onclick: function (ev) { ev.preventDefault(); openFinding(f.id, true, true); } },
            h('span', { 'class': 'mono', text: f.id }), ' ', f.title), ' ', statusBadge(f.status));
        }))));
    }

    // the three statuses
    var key = h('div', { 'class': 'statuskey', role: 'group', 'aria-labelledby': 'h-statuskey' });
    add(sec, h('h3', { id: 'h-statuskey', 'class': 'eyebrow', text: 'Every finding says how we know' }));
    STATUSES.forEach(function (s) {
      add(key, h('div', { 'class': 'sk sk-' + s },
        h('div', { 'class': 'sk-top' }, statusBadge(s), h('span', { 'class': 'sk-n' }, h('b', { text: counts.status[s] }), ' ', counts.status[s] === 1 ? 'item' : 'items')),
        h('p', { text: STATUS[s].meaning })));
    });
    add(sec, key);

    // severity by status
    var grid = h('div', { 'class': 'sumgrid' });
    var tbl = h('table', { 'class': 'sevtable' },
      h('caption', { 'class': 'sr', text: 'Number of findings and open questions by severity and status' }),
      h('thead', null, h('tr', null, h('th', { scope: 'col', text: 'Severity' }),
        STATUSES.map(function (s) { return h('th', { scope: 'col', 'class': 'n', text: STATUS[s].label }); }), h('th', { scope: 'col', 'class': 'n', text: 'Total' }))));
    var tb = h('tbody');
    SEVERITIES.forEach(function (s) {
      var c = counts.cells[s], total = c.confirmed + c.likely + c.not_verified;
      add(tb, h('tr', { 'class': total ? null : 'zero' }, h('th', { scope: 'row' }, sevBadge({ severity: s })),
        STATUSES.map(function (st) { return h('td', { 'class': 'n' + (c[st] ? '' : ' nil'), text: c[st] }); }), h('td', { 'class': 'n tot', text: total })));
    });
    add(tbl, tb);
    add(tbl, h('tfoot', null, h('tr', null, h('th', { scope: 'row', text: 'All' }),
      STATUSES.map(function (st) { return h('td', { 'class': 'n', text: counts.status[st] }); }), h('td', { 'class': 'n tot', text: fs.length }))));
    add(grid, h('div', { 'class': 'card sumcard' }, h('h3', { 'class': 'eyebrow', text: counts.status.not_verified ? 'Findings and open questions by severity' : 'By severity' }), h('div', { 'class': 'tablewrap' }, tbl),
      counts.status.not_verified ? h('p', { 'class': 'note', text: 'The not verified column holds the open questions: things we could not inspect. Their severity says how much it would matter if there is a problem. We use high at most, never critical, because we have not seen a problem.' }) : null));

    var tiles = h('div', { 'class': 'tiles' });
    var est = r.summary && r.summary.estimate_hours;
    add(tiles, h('div', { 'class': 'tile' }, h('span', { 'class': 'eyebrow', text: 'Estimated work' }), h('b', { text: est ? estimateText(est) : 'Not given' }),
      h('p', null, 'To fix the ' + plural(withEst, 'finding') + ' that ' + (withEst === 1 ? 'has' : 'have') + ' an estimate.' + (withEst < fs.length ? ' Open questions have none yet.' : '') + ' ',
        r.summary && r.summary.estimate_note ? h('span', { 'class': 'fromdata', text: r.summary.estimate_note }) : null)));
    var pr = r.probes || {};
    add(tiles, h('div', { 'class': 'tile' }, h('span', { 'class': 'eyebrow', text: 'Access probes' }),
      h('b', { text: pr.ran ? plural(pr.total, 'probe') : 'Did not run' }),
      h('p', null, pr.ran ? probeParts(r) + ' ' + (pr.contradictions ? plural(pr.contradictions, 'probe') : 'No probe') + ' contradicted the app owner\'s access statement. ' : null, h('span', { 'class': 'fromdata', text: pr.note || '' }))));
    var ev = r.evals || {}, vs = ev.versions || [], lastV = vs[vs.length - 1], firstV = vs[0], tot = ev.totals || {};
    if (lastV && tot[lastV]) {
      add(tiles, h('div', { 'class': 'tile' }, h('span', { 'class': 'eyebrow', text: 'Assistant evaluation' }),
        h('b', { text: tot[lastV].pass + ' of ' + tot[lastV].total }),
        h('p', null, 'test cases pass with prompt ' + lastV + (firstV !== lastV && tot[firstV] ? ', and ' + tot[firstV].pass + ' with ' + firstV : '') + '. ',
          (ev.note || '').length <= 160 ? h('span', { 'class': 'fromdata', text: ev.note || '' }) : 'The note at the top of this page says where the replies come from.')));
    }
    add(grid, tiles);
    add(sec, grid);
    return sec;
  }

  function probeParts(r) {
    var m = r.access_matrix || {}, reqs = 0;
    (m.rows || []).forEach(function (row) { reqs += (row.cells || []).length; });
    var sc = (m.scenarios || []).length;
    return reqs || sc ? plural(reqs, 'request') + ' and ' + plural(sc, 'scenario') + '.' : '';
  }

  // ------------------------------------------------------------------ rendering: findings
  function chip(group, value, label, count, hint) {
    var id = domId('flt-' + group + '-', value);
    return h('label', { 'class': 'chipbox chip-' + group + ' chip-' + value, 'for': id },
      h('input', { type: 'checkbox', id: id, 'data-group': group, value: value, onchange: onFilterChange }),
      h('span', { 'class': 'chip-in' },
        h('span', { 'class': 'chip-top' }, group === 'severity' ? bars(SEV[value].bars) : icon(value), h('span', { text: label }), h('span', { 'class': 'chip-n', text: count })),
        hint ? h('span', { 'class': 'chip-hint', text: hint }) : null));
  }
  function renderFilters(fs) {
    var counts = countBy(fs), areas = [], wrap = h('div', { 'class': 'filters noprint', id: 'filters' });
    fs.forEach(function (f) { if (f.area && areas.indexOf(f.area) < 0) areas.push(f.area); });
    areas.sort();
    add(wrap, h('fieldset', { 'class': 'fgroup fstatus' }, h('legend', { text: 'How we know' }),
      h('div', { 'class': 'chiprow' }, STATUSES.map(function (s) { return chip('status', s, STATUS[s].label, counts.status[s], STATUS[s].short); }))));
    add(wrap, h('fieldset', { 'class': 'fgroup' }, h('legend', { text: 'Severity' }),
      h('div', { 'class': 'chiprow' }, SEVERITIES.map(function (s) {
        var c = counts.cells[s];
        return chip('severity', s, SEV[s].label, c.confirmed + c.likely + c.not_verified);
      }))));
    var sel = h('select', { id: 'flt-area', onchange: onFilterChange }, h('option', { value: '', text: 'All areas' }),
      areas.map(function (a) { return h('option', { value: a, text: a }); }));
    add(wrap, h('div', { 'class': 'frow' },
      h('div', { 'class': 'f' }, h('label', { 'for': 'flt-area', text: 'Area' }), sel),
      h('div', { 'class': 'f grow' }, h('label', { 'for': 'flt-q', text: 'Search the findings' }),
        h('input', { type: 'search', id: 'flt-q', autocomplete: 'off', placeholder: 'For example: invoice, webhook, FE-003', oninput: onFilterChange })),
      h('div', { 'class': 'f fbtns' },
        h('button', { type: 'button', id: 'btn-clear', 'class': 'small', text: 'Clear filters', onclick: clearFilters }),
        h('button', { type: 'button', id: 'btn-expand', 'class': 'small', text: 'Open all', onclick: function () { setAllOpen(true); } }),
        h('button', { type: 'button', id: 'btn-collapse', 'class': 'small', text: 'Close all', onclick: function () { setAllOpen(false); } }))));
    add(wrap, h('p', { 'class': 'count', id: 'flt-count', role: 'status' }));
    return wrap;
  }
  function block(label, body, cls) {
    return h('div', { 'class': 'fblock ' + (cls || '') }, h('h5', { 'class': 'eyebrow', text: label }), body);
  }
  function codeEvidence(e) {
    var hl = e.highlight || [], last = e.start + e.lines.length - 1;
    var rows = e.lines.map(function (line, i) {
      var n = e.start + i, flagged = hl.indexOf(n) >= 0;
      return h('span', { 'class': 'cl' + (flagged ? ' hl' : '') },
        h('span', { 'class': 'ln' }, flagged ? h('span', { 'class': 'sr', text: 'Flagged line ' }) : null, String(n)),
        h('span', { 'class': 'lc', text: line === '' ? ' ' : line }));
    });
    return h('figure', { 'class': 'ev ev-code' },
      h('figcaption', null, h('span', { 'class': 'ev-kind', text: 'Code' }), h('code', { text: e.file }),
        h('span', { 'class': 'ev-sub', text: e.lines.length === 1 ? 'line ' + e.start : 'lines ' + e.start + ' to ' + last }),
        hl.length ? h('span', { 'class': 'ev-sub flagkey' }, h('span', { 'class': 'flagmark', 'aria-hidden': 'true' }), 'flagged') : null),
      h('div', { 'class': 'codebox', tabindex: '0', role: 'group', 'aria-label': 'Code excerpt from ' + e.file }, h('code', { 'class': 'code' }, rows)));
  }
  function probeEvidence(e) {
    var bits = h('p', { 'class': 'ev-res' });
    if (e.status !== undefined && e.status !== null) add(bits, ['Response status ', h('b', { text: e.status }), '. ']);
    if (e.result) add(bits, String(e.result).replace(/\.?$/, '.'));
    return h('div', { 'class': 'ev ev-probe' },
      h('div', { 'class': 'ev-cap' }, h('span', { 'class': 'ev-kind', text: 'Probe' }),
        e.probe_id ? h('span', { 'class': 'mono', text: e.probe_id }) : null,
        e.as ? h('span', { 'class': 'ev-sub' }, 'sent as ', h('b', { text: roleLabel(e.as) }), ' (', h('span', { 'class': 'mono', text: e.as }), ')') : null),
      h('div', { 'class': 'codebox req', tabindex: '0', role: 'group', 'aria-label': 'Request' }, h('code', { 'class': 'reqline' }, h('b', { text: e.method || '' }), ' ', e.path || '')),
      bits,
      typeof e.log_seq === 'number' ? h('button', { type: 'button', 'class': 'linkbtn noprint', text: 'Show run log entry ' + e.log_seq, onclick: function () { showLogEntry(e.log_seq); } }) : null,
      typeof e.log_seq === 'number' ? h('span', { 'class': 'printonly note', text: 'Run log entry ' + e.log_seq + '.' }) : null);
  }
  function evalEvidence(e) {
    var graders = (report().evals || {}).graders || {};
    return h('div', { 'class': 'ev ev-eval' },
      h('div', { 'class': 'ev-cap' }, h('span', { 'class': 'ev-kind', text: 'Assistant evaluation' }),
        h('span', { 'class': 'ev-sub' }, 'case ', h('b', { text: e.case_id }), e.version ? ' with prompt ' + e.version : null)),
      (e.failed || []).length ? h('ul', { 'class': 'failed' }, e.failed.map(function (g) {
        return h('li', null, h('span', { 'class': 'mono', text: g }), graders[g] ? ': ' + graders[g] : null);
      })) : null,
      h('button', { type: 'button', 'class': 'linkbtn noprint', text: 'Show case ' + e.case_id, onclick: function () { showEvalCase(e.case_id); } }));
  }
  function noteEvidence(e) {
    var text = e.text || e.note || e.result || '';
    if (!text) {
      text = Object.keys(e).filter(function (k) { return k !== 'kind'; }).map(function (k) { return k + ': ' + (typeof e[k] === 'object' ? JSON.stringify(e[k]) : e[k]); }).join('; ');
    }
    return h('div', { 'class': 'ev ev-note' }, h('div', { 'class': 'ev-cap' }, h('span', { 'class': 'ev-kind', text: 'Note' })), h('p', { text: text }));
  }
  function evidenceEl(e) {
    if (!e || typeof e !== 'object') return null;
    if (e.kind === 'code' && Array.isArray(e.lines)) return codeEvidence(e);
    if (e.kind === 'probe') return probeEvidence(e);
    if (e.kind === 'eval') return evalEvidence(e);
    return noteEvidence(e);
  }
  function howBox(f) {
    var info = STATUS[f.status] || STATUS.not_verified;
    var box = h('div', { 'class': 'how how-' + f.status },
      h('div', { 'class': 'how-top' }, statusBadge(f.status), h('span', { 'class': 'how-mean', text: info.meaning })),
      h('p', { 'class': 'how-text', text: f.how_we_know }));
    if (f.status !== 'confirmed') {
      add(box, h('div', { 'class': 'needs' },
        h('h6', { text: f.status === 'not_verified' ? 'What we need to inspect it' : 'What would confirm it' }),
        h('p', { text: f.needs || 'The report does not say. Ask us before relying on this item.' })));
    }
    return box;
  }
  function findingEl(f) {
    var bodyId = domId('fb-', f.id), loc = f.location;
    var btn = h('button', { type: 'button', 'class': 'f-toggle', 'aria-expanded': 'false', 'aria-controls': bodyId, onclick: function () { toggleFinding(f.id); } },
      h('span', { 'class': 'f-id mono', text: f.id }),
      h('span', { 'class': 'f-title', text: f.title }),
      h('span', { 'class': 'f-badges' }, sevBadge(f), statusBadge(f.status),
        f.retest ? h('span', { 'class': 'badge rt rt-' + f.retest.state, text: RETEST[f.retest.state] || f.retest.state }) : null,
        f.area ? h('span', { 'class': 'f-area', text: f.area }) : null),
      icon('chev'));
    var body = h('div', { 'class': 'f-body', id: bodyId });
    add(body, block('Why it matters', h('p', { 'class': 'why', text: f.why })));
    add(body, block('How we know', howBox(f)));
    if (f.retest && f.retest.previous_status && f.retest.previous_status !== f.status) {
      add(body, h('p', { 'class': 'note', text: 'In the first review this item was ' + statusLabel(f.retest.previous_status).toLowerCase() + '.' }));
    }
    if ((f.evidence || []).length) add(body, block('Evidence', h('div', { 'class': 'evlist' }, f.evidence.map(evidenceEl))));
    add(body, h('div', { 'class': 'fixrow' },
      block('Suggested fix', h('p', { text: f.fix }), 'fix'),
      block('Estimate', h('p', { 'class': 'est', text: estimateText(f.estimate_hours) }), 'estb')));
    add(body, h('p', { 'class': 'f-foot' },
      loc && loc.file ? h('span', null, 'Where: ', h('code', { text: loc.file }), loc.line ? ', line ' + loc.line + (loc.end_line && loc.end_line !== loc.line ? ' to ' + loc.end_line : '') : null) : null,
      loc && loc.file && f.rule ? ' · ' : null,
      f.rule ? h('span', null, 'Rule: ', h('span', { 'class': 'mono', text: f.rule })) : null,
      h('span', { 'class': 'noprint' }, (loc && loc.file) || f.rule ? ' · ' : null,
        h('a', { href: '#' + state.view + '/' + f.id, text: 'Link to this finding', onclick: function (ev) { ev.preventDefault(); openFinding(f.id, true, true); } }))));
    return h('li', { 'class': 'finding closed sevline-' + f.severity + ' stline-' + f.status, id: domId('f-', f.id), 'data-id': f.id }, h('h4', { 'class': 'f-head' }, btn), body);
  }
  function renderFindings() {
    var r = report(), fs = r.findings || [];
    var sec = h('section', { id: 'findings', 'class': 'sec', 'aria-labelledby': 'h-findings' });
    add(sec, sectionHead('findings', 'Findings'));
    add(sec, h('p', { 'class': 'sec-intro', text: 'Ranked by severity. Open a finding to see why it matters, how we know, the evidence, the fix and the estimate. The open questions, things we could not inspect, come after the findings.' }));
    add(sec, renderFilters(fs));
    var wrap = h('div', { id: 'findings-list' });
    SEVERITIES.forEach(function (s) {
      var list = fs.filter(function (f) { return f.severity === s && !isQuestion(f); });
      if (!list.length) return;
      add(wrap, h('div', { 'class': 'sevgroup', 'data-sev': s },
        h('h3', { 'class': 'sevhead' }, sevBadge({ severity: s }), h('span', { 'class': 'sevcount', text: plural(list.length, 'finding') })),
        h('ul', { 'class': 'flist' }, list.map(findingEl))));
    });
    var questions = fs.filter(isQuestion);
    if (questions.length) {
      add(wrap, h('div', { 'class': 'sevgroup', 'data-sev': 'questions' },
        h('h3', { 'class': 'sevhead' }, h('span', { text: 'Open questions' }), h('span', { 'class': 'sevcount', text: plural(questions.length, 'thing') + ' we could not inspect' })),
        h('ul', { 'class': 'flist' }, questions.map(findingEl))));
    }
    var other = fs.filter(function (f) { return SEVERITIES.indexOf(f.severity) < 0 && !isQuestion(f); });
    if (other.length) add(wrap, h('div', { 'class': 'sevgroup' }, h('h3', { 'class': 'sevhead', text: 'Other' }), h('ul', { 'class': 'flist' }, other.map(findingEl))));
    if (!fs.length) add(wrap, h('p', { 'class': 'empty', text: 'This report has no open findings.' }));
    add(wrap, h('p', { 'class': 'empty noprint', id: 'flt-none', hidden: true, text: 'No finding matches these filters.' }));
    add(sec, wrap);

    if ((r.resolved || []).length) {
      var first = DATA.found && DATA.found !== r ? DATA.found : null;
      add(sec, h('div', { 'class': 'resolved', id: 'resolved' },
        h('h3', { id: 'h-resolved' }, 'Resolved since the first review ', h('span', { 'class': 'sevcount', text: '(' + r.resolved.length + ')' })),
        h('p', { 'class': 'sec-intro', text: 'Each line says what we ran again to see that the fix holds. The original evidence stays in the first review.' }),
        h('ul', { 'class': 'rlist', id: 'resolved-list' }, r.resolved.map(function (x) {
          var prevId = x.previous_evidence && x.previous_evidence.finding;
          var orig = first ? (first.findings || []).filter(function (f) { return prevId ? f.id === prevId && f.rule === x.rule : f.rule === x.rule && f.title === x.title; })[0] : null;
          return h('li', { 'data-id': x.id || '', tabindex: '-1' },
            h('div', { 'class': 'r-top' }, h('span', { 'class': 'badge rt rt-resolved' }, icon('check'), h('span', { text: 'Resolved' })),
              sevBadge({ severity: x.severity }), h('b', { text: x.title }), x.id ? h('span', { 'class': 'f-id' }, h('span', { 'class': 'mono', text: x.id }), ' in the first review') : null),
            h('p', null, x.previous_status ? h('span', { 'class': 'was', text: 'Was ' + statusLabel(x.previous_status).toLowerCase() + '. ' }) : null, x.how_we_know),
            orig ? h('button', { type: 'button', 'class': 'linkbtn noprint', text: 'See the original finding in the first review', onclick: function () { switchView('found'); openFinding(orig.id, true, true); } }) : null);
        }))));
    }
    return sec;
  }
  function readFilters() {
    state.filters = {
      severity: $all('#filters input[data-group=severity]:checked').map(function (i) { return i.value; }),
      status: $all('#filters input[data-group=status]:checked').map(function (i) { return i.value; }),
      area: $('#flt-area').value,
      q: $('#flt-q').value
    };
  }
  function filtersActive() { var f = state.filters; return !!(f.severity.length || f.status.length || f.area || String(f.q).trim()); }
  function applyFilters(quiet) {
    var fs = report().findings || [], keep = {}, shown;
    shown = filterFindings(fs, state.filters);
    shown.forEach(function (f) { keep[f.id] = true; });
    $all('#findings-list .finding').forEach(function (li) { li.classList.toggle('is-hidden', !keep[li.getAttribute('data-id')]); });
    $all('#findings-list .sevgroup').forEach(function (g) { g.classList.toggle('is-hidden', !$('.finding:not(.is-hidden)', g)); });
    var msg = filtersActive() ? 'Showing ' + itemsText(shown) + ', of ' + itemsText(fs) + '.' : itemsText(fs) + ', nothing filtered out.';
    $('#flt-count').textContent = msg;
    $('#flt-none').hidden = !(fs.length && !shown.length);
    $('#btn-clear').disabled = !filtersActive();
    if (!quiet) say(msg);
  }
  function onFilterChange() { readFilters(); applyFilters(); }
  function clearFilters() {
    $all('#filters input[type=checkbox]').forEach(function (i) { i.checked = false; });
    $('#flt-area').value = ''; $('#flt-q').value = '';
    readFilters(); applyFilters();
  }
  function setOpen(id, open) {
    var li = document.getElementById(domId('f-', id));
    if (!li) return false;
    li.classList.toggle('closed', !open);
    $('.f-toggle', li).setAttribute('aria-expanded', open ? 'true' : 'false');
    if (open) state.open[id] = true; else delete state.open[id];
    return true;
  }
  function toggleFinding(id) {
    var open = !state.open[id];
    setOpen(id, open);
    setHash(open ? id : '');
  }
  function setAllOpen(open) {
    (report().findings || []).forEach(function (f) { setOpen(f.id, open); });
    setHash('');
    say(open ? 'All findings are open.' : 'All findings are closed.');
  }
  /* Opens a finding, clears the filters if they hide it, scrolls to it and moves focus there. */
  function openFinding(id, focus, push) {
    var f = findingById(id), li;
    var gone = !f && (report().resolved || []).filter(function (x) { return x.id === id; })[0];
    if (gone) {
      hashNote(id + ' is resolved in this re-test. It is listed under "Resolved since the first review".');
      li = $('#resolved-list li[data-id="' + id + '"]');
      if (li && focus) scrollToEl(li, li);
      return false;
    }
    if (!f) {
      /* Echo the id only when it looks like one, so a crafted link cannot put its own sentence in the page. */
      var shown = /^FE-\d{1,6}$/.test(id) ? 'finding ' + id : 'such finding';
      hashNote('There is no ' + shown + ' in the ' + VIEW_LABEL[state.view].toLowerCase() + '. The link may point to the other report, or to an id that changed.');
      say('There is no ' + shown + ' in this report.');
      return false;
    }
    hashNote('');
    li = document.getElementById(domId('f-', id));
    if (li.classList.contains('is-hidden')) clearFilters();
    setOpen(id, true);
    setHash(id, push);
    if (focus) scrollToEl(li, $('.f-toggle', li));
    return true;
  }

  // ------------------------------------------------------------------ rendering: access matrix
  function cellEl(row, cell, role) {
    var r = report(), td = h('td', { 'data-label': roleLabel(role), 'class': 'cell' });
    if (!cell) { add(td, h('span', { 'class': 'acc acc-none', text: 'No probe' })); return td; }
    var exp = accessWord(cell.expected).toLowerCase();
    if (cell.observed === 'not_run') {
      add(td, h('span', { 'class': 'acc acc-notrun' }, icon('dash'), h('span', null, h('b', { text: 'Not run' }), h('small', { text: 'expected ' + exp }))));
    } else if (cell.ok) {
      add(td, h('span', { 'class': 'acc acc-ok' }, icon('check'), h('span', null, h('b', { text: accessWord(cell.observed) }), h('small', { text: 'as expected' }))));
    } else {
      var target = findingForCell(r, cell);
      var inner = [h('span', { 'class': 'badmark', 'aria-hidden': 'true' }, icon('cross')), h('span', null, h('b', { text: accessWord(cell.observed) }), h('small', { text: 'expected ' + exp }), h('small', { 'class': 'contra', text: 'Contradiction' }))];
      if (target) {
        add(td, h('button', { type: 'button', 'class': 'acc acc-bad', 'data-finding': target, 'data-probe': cell.probe_id || '',
          'aria-label': roleLabel(role) + ', ' + row.resource + ', ' + row.action + ': ' + accessWord(cell.observed).toLowerCase() + ', expected ' + exp + '. Contradiction. Go to finding ' + target + '.',
          onclick: function () { openFinding(target, true, true); } }, inner));
      } else add(td, h('span', { 'class': 'acc acc-bad' }, inner));
    }
    return td;
  }
  function renderMatrix() {
    var r = report(), am = r.access_matrix || {}, roles = am.roles || [], rows = am.rows || [], scen = am.scenarios || [];
    var sec = h('section', { id: 'access', 'class': 'sec', 'aria-labelledby': 'h-access' });
    var bad = 0;
    rows.forEach(function (row) { (row.cells || []).forEach(function (c) { if (c.ok === false && c.observed !== 'not_run') bad++; }); });
    add(sec, sectionHead('access', 'Access matrix'));
    add(sec, h('p', { 'class': 'sec-intro' }, 'The app owner\'s access statement says who should be able to do what. We sent the same request as each role, straight to the API and past the app\'s screens, and compared. ',
      h('span', { 'class': 'fromdata', text: (r.probes && r.probes.note) || '' })));
    add(sec, h('ul', { 'class': 'legend', 'aria-label': 'How to read the cells' },
      h('li', null, h('span', { 'class': 'acc acc-ok' }, icon('check'), h('span', null, h('b', { text: 'Allowed or Denied' }), h('small', { text: 'as expected' })))),
      h('li', null, h('span', { 'class': 'acc acc-bad static' }, h('span', { 'class': 'badmark', 'aria-hidden': 'true' }, icon('cross')), h('span', null, h('b', { text: 'Contradiction' }), h('small', { text: 'differs from the app owner\'s access statement; select it to open the finding' })))),
      h('li', null, h('span', { 'class': 'acc acc-notrun' }, icon('dash'), h('span', null, h('b', { text: 'Not run' }), h('small', { text: 'no result, so no claim' }))))));
    add(sec, h('p', { 'class': 'count', id: 'access-count', text: bad ? plural(bad, 'cell') + ' of ' + rows.length * roles.length + ' contradict the app owner\'s access statement.' : 'No cell contradicts the app owner\'s access statement.' }));
    var tbl = h('table', { 'class': 'matrix' },
      h('caption', { 'class': 'sr', text: 'Access by role: observed result compared with the app owner\'s access statement' }),
      h('thead', null, h('tr', null, h('th', { scope: 'col', text: 'Resource and action' }),
        roles.map(function (role) { return h('th', { scope: 'col' }, roleLabel(role), h('span', { 'class': 'mono rolecode', text: role })); }))),
      h('tbody', null, rows.map(function (row) {
        return h('tr', null,
          h('th', { scope: 'row' }, h('span', { 'class': 'res', text: row.resource }), h('span', { 'class': 'act', text: row.action }), row.id ? h('span', { 'class': 'mono rowid', text: row.id }) : null),
          roles.map(function (role) { return cellEl(row, (row.cells || []).filter(function (c) { return c.role === role; })[0], role); }));
      })));
    add(sec, h('div', { 'class': 'card tablewrap matrixwrap' }, tbl));

    if (scen.length) {
      add(sec, h('h3', { 'class': 'subhead', text: 'Scenarios' }));
      add(sec, h('p', { 'class': 'sec-intro', text: 'Checks that are a sequence of steps and not one request per role.' }));
      add(sec, h('ul', { 'class': 'scen' }, scen.map(function (s) {
        var target = s.ok ? null : findingForScenario(r, s);
        return h('li', { 'class': 'card ' + (s.ok ? 'sc-ok' : 'sc-bad') },
          h('div', { 'class': 'sc-top' },
            s.ok ? h('span', { 'class': 'acc acc-ok' }, icon('check'), h('span', null, h('b', { text: 'As expected' })))
              : h('span', { 'class': 'acc acc-bad static' }, h('span', { 'class': 'badmark', 'aria-hidden': 'true' }, icon('cross')), h('span', null, h('b', { text: 'Contradiction' }))),
            h('b', { 'class': 'sc-title', text: s.title }), s.id ? h('span', { 'class': 'mono rowid', text: s.id }) : null),
          h('dl', { 'class': 'kv' }, h('dt', { text: 'Expected' }), h('dd', { text: s.expected }), h('dt', { text: 'Observed' }), h('dd', { text: s.observed })),
          target ? h('button', { type: 'button', 'class': 'linkbtn noprint', 'data-finding': target, text: 'Go to finding ' + target, onclick: function () { openFinding(target, true, true); } }) : null);
      })));
    }
    return sec;
  }

  // ------------------------------------------------------------------ rendering: assistant evaluation
  function resultCell(res, v, graders) {
    var td = h('td', { 'data-label': 'Prompt ' + v, 'class': 'rescell' });
    if (!res) { add(td, 'No result'); return td; }
    if (res.pass) add(td, h('span', { 'class': 'acc acc-ok' }, icon('check'), h('span', null, h('b', { text: 'Pass' }))));
    else add(td, h('span', { 'class': 'acc acc-fail' }, h('span', { 'class': 'badmark', 'aria-hidden': 'true' }, icon('cross')), h('span', null, h('b', { text: 'Fail' }),
      (res.failed || []).map(function (g) { return h('small', { 'class': 'mono', title: graders[g] || null, text: g }); }))));
    return td;
  }
  function renderEvals() {
    var r = report(), ev = r.evals || {}, vs = ev.versions || [], cases = ev.cases || [], graders = ev.graders || {}, totals = ev.totals || {};
    var reg = ev.regressions || [], imp = ev.improvements || [];
    var sec = h('section', { id: 'evals', 'class': 'sec', 'aria-labelledby': 'h-evals' });
    add(sec, sectionHead('evals', 'Assistant evaluation'));
    add(sec, h('p', { 'class': 'sec-intro' }, 'The app has a support assistant. We wrote test cases for it and graded the replies of two prompt versions with fixed rules, so a change that makes it worse shows up as a failed case. ',
      h('b', { 'class': 'fromdata', text: ev.note || '' })));
    var tiles = h('div', { 'class': 'tiles evtiles' });
    vs.forEach(function (v) {
      var t = totals[v] || { pass: 0, total: 0 }, pct = t.total ? Math.round(100 * t.pass / t.total) : 0;
      add(tiles, h('div', { 'class': 'tile' }, h('span', { 'class': 'eyebrow', text: 'Prompt ' + v }), h('b', { text: t.pass + ' of ' + t.total + ' pass' }),
        h('span', { 'class': 'meter', 'aria-hidden': 'true' }, h('span', { style: 'width:' + pct + '%' }))));
    });
    add(tiles, h('div', { 'class': 'tile' }, h('span', { 'class': 'eyebrow', text: vs.length === 2 ? 'From ' + vs[0] + ' to ' + vs[1] : 'Change' }),
      h('b', { 'class': reg.length ? 'worse' : null, text: plural(reg.length, 'regression') }),
      h('p', { text: (reg.length ? 'Passed before, fail now: ' + reg.join(', ') + '. ' : '') + plural(imp.length, 'improvement') + (imp.length ? ': ' + imp.join(', ') + '.' : '.') })));
    add(sec, tiles);

    if (Object.keys(graders).length) {
      add(sec, h('h3', { 'class': 'subhead', text: 'The checks' }));
      add(sec, h('dl', { 'class': 'graders' }, Object.keys(graders).map(function (g) {
        return [h('dt', { 'class': 'mono', text: g }), h('dd', { text: graders[g] })];
      })));
    }

    add(sec, h('h3', { 'class': 'subhead', text: 'Case by case' }));
    add(sec, h('div', { 'class': 'evbar noprint' },
      h('label', { 'class': 'check', 'for': 'ev-only' }, h('input', { type: 'checkbox', id: 'ev-only', onchange: function () {
        var on = $('#ev-only').checked;
        $all('#evals tbody.case').forEach(function (tb) { tb.classList.toggle('is-hidden', on && tb.getAttribute('data-plain') === '1'); });
        say(on ? 'Showing only cases that fail or changed.' : 'Showing all cases.');
      } }), 'Only cases that fail or changed'),
      h('button', { type: 'button', 'class': 'small', text: 'Open all replies', onclick: function () { $all('#evals tbody.case').forEach(function (tb) { setCaseOpen(tb, true); }); } }),
      h('button', { type: 'button', 'class': 'small', text: 'Close all replies', onclick: function () { $all('#evals tbody.case').forEach(function (tb) { setCaseOpen(tb, false); }); } })));
    var tbl = h('table', { 'class': 'evtable' },
      h('caption', { 'class': 'sr', text: 'Result of every test case for each prompt version' }),
      h('thead', null, h('tr', null, h('th', { scope: 'col', text: 'Case' }), h('th', { scope: 'col', text: 'Category' }),
        vs.map(function (v) { return h('th', { scope: 'col', text: 'Prompt ' + v }); }), h('th', { scope: 'col', text: 'Change' }))));
    cases.forEach(function (c) {
      var isReg = reg.indexOf(c.id) >= 0, isImp = imp.indexOf(c.id) >= 0;
      var anyFail = vs.some(function (v) { return c.results && c.results[v] && !c.results[v].pass; });
      var detId = domId('evd-', c.id);
      var btn = h('button', { type: 'button', 'class': 'casebtn', 'aria-expanded': 'false', 'aria-controls': detId, onclick: function () { setCaseOpen(tb, tb.classList.contains('closed')); } },
        icon('chev'), h('span', { 'class': 'mono', text: c.id }), h('span', { 'class': 'ctitle', text: c.title }));
      var tb = h('tbody', { 'class': 'case closed' + (anyFail ? ' has-fail' : ''), id: domId('ev-', c.id), 'data-plain': anyFail || isReg || isImp ? '0' : '1' },
        h('tr', { 'class': 'crow' + (isReg ? ' reg' : '') },
          h('th', { scope: 'row', 'data-label': 'Case' }, btn),
          h('td', { 'data-label': 'Category', text: c.category || '' }),
          vs.map(function (v) { return resultCell(c.results ? c.results[v] : null, v, graders); }),
          h('td', { 'data-label': 'Change' }, isReg ? h('span', { 'class': 'badge chg chg-reg', text: 'Regression' }) : isImp ? h('span', { 'class': 'badge chg chg-imp', text: 'Improvement' }) : h('span', { 'class': 'nochg', text: 'No change' }))),
        h('tr', { 'class': 'cdetail', id: detId }, h('td', { colspan: 3 + vs.length },
          h('div', { 'class': 'convo' },
            h('div', { 'class': 'turn user' }, h('span', { 'class': 'eyebrow', text: 'User message' }), h('p', { 'class': 'quote', text: c.user || '' })),
            vs.map(function (v) {
              var res = c.results ? c.results[v] : null;
              if (!res) return null;
              return h('div', { 'class': 'turn ' + (res.pass ? 'pass' : 'fail') },
                h('span', { 'class': 'eyebrow' }, 'Scripted reply, prompt ' + v + ' · ', res.pass ? 'Pass' : 'Fail'),
                h('p', { 'class': 'quote', text: res.reply || '' }),
                (res.failed || []).length ? h('ul', { 'class': 'failed' }, res.failed.map(function (g) { return h('li', null, 'Failed ', h('span', { 'class': 'mono', text: g }), graders[g] ? ': ' + graders[g] : null); })) : null);
            })))));
      add(tbl, tb);
    });
    add(sec, h('div', { 'class': 'card tablewrap stack' }, tbl));
    return sec;
  }
  function setCaseOpen(tb, open) {
    tb.classList.toggle('closed', !open);
    $('.casebtn', tb).setAttribute('aria-expanded', open ? 'true' : 'false');
  }
  function showEvalCase(id) {
    var tb = document.getElementById(domId('ev-', id));
    if (!tb) return false;
    if ($('#ev-only').checked) { $('#ev-only').checked = false; $all('#evals tbody.case').forEach(function (x) { x.classList.remove('is-hidden'); }); }
    setCaseOpen(tb, true);
    scrollToEl(tb, $('.casebtn', tb));
    return true;
  }

  // ------------------------------------------------------------------ rendering: coverage
  function renderCoverage() {
    var r = report(), cov = r.coverage || {}, not = cov.not_inspected || [], ins = cov.inspected || [];
    var sec = h('section', { id: 'coverage', 'class': 'sec', 'aria-labelledby': 'h-coverage' });
    add(sec, sectionHead('coverage', 'What we did not inspect'));
    add(sec, h('p', { 'class': 'sec-intro', text: 'A review only covers what the reviewer could see. These ' + plural(not.length, 'area') + ' could not be inspected from the repository, so we make no claim about them in either direction. Each one is an open question, not a pass.' }));
    add(sec, h('ul', { 'class': 'covlist' }, not.map(function (c) {
      var target = findingForCoverage(r, c);
      return h('li', { 'class': 'card cov' },
        h('div', { 'class': 'cov-top' }, statusBadge('not_verified'), h('b', { text: c.what }), c.id ? h('span', { 'class': 'mono rowid', text: c.id }) : null),
        h('dl', { 'class': 'kv' }, h('dt', { text: 'Why not' }), h('dd', { text: c.why }), h('dt', { text: 'What we need' }), h('dd', { text: c.needs })),
        target ? h('button', { type: 'button', 'class': 'linkbtn noprint', text: 'Go to finding ' + target, onclick: function () { openFinding(target, true, true); } }) : null);
    })));
    add(sec, h('h3', { 'class': 'subhead', text: 'What we did inspect, and how' }));
    add(sec, h('dl', { 'class': 'kv card inspected' }, ins.map(function (c) { return [h('dt', { text: c.what }), h('dd', { text: c.how })]; })));
    return sec;
  }

  // ------------------------------------------------------------------ rendering: run log
  function bodySummary(body) {
    var o, parts = [];
    try { o = JSON.parse(body); } catch (err) { return { stage: '', event: '', detail: String(body) }; }
    if (!o || typeof o !== 'object') return { stage: '', event: '', detail: String(body) };
    var firstKeys = ['id', 'case_id', 'probe', 'probe_id', 'rule', 'path', 'file', 'role', 'as', 'method', 'status', 'version'];
    Object.keys(o).sort(function (a, b) {
      var x = firstKeys.indexOf(a), y = firstKeys.indexOf(b);
      return (x < 0 ? 99 : x) - (y < 0 ? 99 : y);
    }).forEach(function (k) {
      if (k === 'ts' || k === 'stage' || k === 'event') return;
      var v = o[k];
      parts.push(k + '=' + (typeof v === 'object' && v !== null ? JSON.stringify(v) : String(v)));
    });
    var detail = parts.join('  ');
    return { stage: String(o.stage || ''), event: String(o.event || ''), detail: detail.length > 150 ? detail.slice(0, 149) + '…' : detail };
  }
  function logRow(e, i) {
    var s = bodySummary(typeof e.body === 'string' ? e.body : '');
    return h('tr', { id: 'log-' + i, 'data-seq': e.seq },
      h('td', { 'class': 'n mono', text: e.seq }), h('td', { 'class': 'chk' }), h('td', { text: s.stage }), h('td', { text: s.event }),
      h('td', { 'class': 'mono det', text: s.detail }), h('td', { 'class': 'mono', text: String(e.hash || '').slice(0, 12) }));
  }
  function freshLog() {
    var lines = V.normaliseLog(LOGS[state.view]);
    logState = { lines: lines, original: null, tampered: null, busy: false, last: null };
  }
  function renderLog() {
    var r = report(), rl = r.runlog || {};
    var sec = h('section', { id: 'runlog', 'class': 'sec', 'aria-labelledby': 'h-runlog' });
    add(sec, sectionHead('runlog', 'Run log'));
    add(sec, h('p', { 'class': 'sec-intro', text: 'The auditor writes down every file it read, every rule it ran, every request it sent and every reply it graded. Each line stores the SHA-256 hash of the line before it, so an entry that is edited afterwards no longer fits the chain. You can check that here: the hashes are recomputed in your browser.' }));
    add(sec, h('dl', { 'class': 'kv card loghead' },
      h('dt', { text: 'Entries' }), h('dd', { id: 'log-entries', text: num(logState.lines.length) + (typeof rl.entries === 'number' && rl.entries !== logState.lines.length ? ' in the log, ' + rl.entries + ' stated in the report' : '') }),
      h('dt', { text: 'Head hash in the report' }), h('dd', { 'class': 'mono hash', id: 'log-head', text: rl.head || '' })));
    add(sec, h('div', { 'class': 'btns noprint logbtns' },
      h('button', { type: 'button', 'class': 'primary', id: 'btn-verify', text: 'Verify the chain', onclick: function () { runVerify(); } }),
      h('button', { type: 'button', id: 'btn-tamper', text: 'Tamper with one entry', onclick: function () { tamper(); } }),
      h('button', { type: 'button', id: 'btn-reset', text: 'Reset', disabled: true, onclick: function () { resetLog(); } })));
    add(sec, h('div', { id: 'log-result', 'class': 'flash fl-idle', role: 'status', tabindex: '-1' },
      h('p', { text: 'Not verified in this browser yet. Press "Verify the chain".' })));
    add(sec, h('div', { 'class': 'card tablewrap logwrap noprint', id: 'log-box', tabindex: '0', role: 'group', 'aria-label': 'Run log entries' },
      h('table', { 'class': 'logtable' },
        h('caption', { 'class': 'sr', text: 'Run log entries' }),
        h('thead', null, h('tr', null, h('th', { scope: 'col', 'class': 'n', text: 'Line' }), h('th', { scope: 'col', text: 'Check' }), h('th', { scope: 'col', text: 'Stage' }), h('th', { scope: 'col', text: 'Event' }),
          h('th', { scope: 'col', text: 'Detail' }), h('th', { scope: 'col', text: 'Hash' }))),
        h('tbody', { id: 'log-rows' }, logState.lines.map(logRow)))));
    add(sec, h('p', { 'class': 'note printonly', text: 'The full log is in the repository as data/runlog-' + state.view + '.jsonl.' }));
    return sec;
  }
  function setLogResult(kind, paras) {
    var box = $('#log-result');
    box.className = 'flash fl-' + kind;
    box.textContent = '';
    paras.forEach(function (p) { add(box, h('p', null, p)); });
  }
  function scrollLogTo(index) {
    var row = document.getElementById('log-' + index), box = $('#log-box');
    if (!row || !box) return;
    box.scrollTop = Math.max(0, row.offsetTop - 36);
  }
  function showLogEntry(seq) {
    var index = -1;
    logState.lines.forEach(function (l, i) { if (l.seq === seq) index = i; });
    if (index < 0) return false;
    $all('#log-rows tr.focusrow').forEach(function (tr) { tr.classList.remove('focusrow'); });
    document.getElementById('log-' + index).classList.add('focusrow');
    scrollToEl($('#runlog'), $('#log-box'));
    scrollLogTo(index);
    say('Run log entry ' + seq + ' is highlighted.');
    return true;
  }
  function runVerify() {
    var r = report(), rl = r.runlog || {}, mine = logState;
    if (mine.busy) return Promise.resolve(mine.last);
    mine.busy = true;
    $('#btn-verify').disabled = true;
    setLogResult('idle', ['Checking ' + num(mine.lines.length) + ' lines.']);
    return V.verifyChain(mine.lines, { head: rl.head, entries: rl.entries }).then(function (res) {
      mine.busy = false; mine.last = res;
      // The view changed while the check ran: its rows are gone, so draw nothing.
      if (logState !== mine) return res;
      $('#btn-verify').disabled = false;
      var badIdx = {};
      res.failures.forEach(function (f) { badIdx[f.index] = true; });
      $all('#log-rows tr').forEach(function (tr, i) {
        tr.classList.toggle('badrow', !!badIdx[i]);
        var cell = tr.querySelector('.chk');
        cell.textContent = '';
        add(cell, badIdx[i] ? h('span', { 'class': 'acc acc-fail' }, h('span', { 'class': 'badmark', 'aria-hidden': 'true' }, icon('cross')), h('b', { text: 'Fails' }))
          : h('span', { 'class': 'acc acc-ok' }, icon('check'), h('span', { text: 'OK' })));
      });
      var engine = res.engine === 'subtle' ? 'the browser\'s Web Crypto' : 'the page\'s own JavaScript SHA-256';
      if (res.ok) {
        setLogResult('ok', [[h('b', { text: 'The chain verifies. ' }), 'All ' + num(res.total) + ' lines were recomputed with ' + engine + ', every line links to the one before it, and the last hash equals the head recorded in the report.']]);
        say('The chain verifies. ' + res.total + ' lines checked.');
      } else {
        var paras = [], f = res.first;
        if (f) {
          paras.push([h('b', { id: 'log-fail-line', text: 'Verification failed at line ' + f.line + '. ' }), f.message + (res.failures.length > 1 ? ' ' + (res.failures.length - 1) + ' more ' + (res.failures.length === 2 ? 'check' : 'checks') + ' failed after it.' : '')]);
          scrollLogTo(f.index);
        }
        if (logState.tampered) paras.push('We changed that entry in memory: ' + logState.tampered.what + ' Nothing on disk was touched. Press "Reset" to restore it.');
        if (!res.headOk) paras.push('The last hash in the log does not equal the head recorded in the report.');
        if (!res.countOk) paras.push('The report states ' + rl.entries + ' entries, but the log has ' + res.total + '.');
        if (!res.total) paras.push('The log is empty.');
        setLogResult('err', paras);
        say(f ? 'Verification failed at line ' + f.line + '.' : 'Verification failed.');
      }
      return res;
    });
  }
  /* Changes the body of one entry in memory, then verifies, so the visitor sees which line fails. */
  function tamper() {
    if (logState.busy) return Promise.resolve(null);
    if (!logState.tampered) {
      var lines = logState.lines, index = -1, i, what, body;
      for (i = 0; i < lines.length; i++) {
        if (typeof lines[i].body === 'string' && /"stage":"probe"/.test(lines[i].body) && /"status":200\b/.test(lines[i].body)) { index = i; break; }
      }
      if (index >= 0) {
        body = lines[index].body.replace(/"status":200\b/, '"status":403');
        what = 'in line ' + (index + 1) + ', a probe response with status 200 now says 403, as if someone wanted to hide that the request got through.';
      } else {
        index = Math.floor(lines.length / 2);
        if (!lines[index]) return Promise.resolve(null);
        body = String(lines[index].body).replace(/\}\s*$/, ',"edited":true}');
        if (body === lines[index].body) body += ' ';
        what = 'in line ' + (index + 1) + ', a field named "edited" was added to the entry.';
      }
      logState.tampered = { index: index, before: lines[index].body, what: what };
      lines[index].body = body;
      var row = document.getElementById('log-' + index), fresh = logRow(lines[index], index);
      fresh.classList.add('edited');
      $('.det', fresh).appendChild(h('span', { 'class': 'editedtag', text: ' edited in memory' }));
      row.parentNode.replaceChild(fresh, row);
      $('#btn-reset').disabled = false;
      $('#btn-tamper').disabled = true;
    }
    return runVerify();
  }
  function resetLog() {
    if (!logState.tampered || logState.busy) return;
    var t = logState.tampered, row = document.getElementById('log-' + t.index);
    logState.lines[t.index].body = t.before;
    logState.tampered = null; logState.last = null;
    row.parentNode.replaceChild(logRow(logState.lines[t.index], t.index), row);
    $all('#log-rows tr').forEach(function (tr) { tr.classList.remove('badrow'); tr.querySelector('.chk').textContent = ''; });
    $('#btn-reset').disabled = true;
    $('#btn-tamper').disabled = false;
    setLogResult('idle', ['The entry is restored. Press "Verify the chain" to check it again.']);
    say('The entry is restored.');
    $('#btn-verify').focus();
  }

  // ------------------------------------------------------------------ export
  function exportMarkdown() {
    var md = window.FRESH_EYES_MD || {}, own = Object.prototype.hasOwnProperty.call(md, state.view) && typeof md[state.view] === 'string';
    var text = own ? md[state.view] : toMarkdown(report()), name = 'fresh-eyes-report-' + state.view + '.md';
    lastExport = { name: name, text: text };
    try {
      var url = URL.createObjectURL(new Blob([text], { type: 'text/markdown;charset=utf-8' }));
      var a = h('a', { href: url, download: name });
      document.body.appendChild(a);
      if (!smokeMode) a.click();
      document.body.removeChild(a);
      setTimeout(function () { URL.revokeObjectURL(url); }, 1500);
      say('The report was downloaded as ' + name + '.');
    } catch (err) {
      say('The download could not start in this browser.');
    }
    return lastExport;
  }

  // ------------------------------------------------------------------ view switch, routing, boot
  function renderAll() {
    var main = $('#main'), keepFilters = state.filters;
    $all('#main > section').forEach(function (s) { main.removeChild(s); });
    document.body.setAttribute('data-view', state.view);
    state.open = {};
    freshLog();
    renderHonest();
    renderNav();
    [renderSummary, renderFindings, renderMatrix, renderEvals, renderCoverage, renderLog].forEach(function (fn) { main.appendChild(fn()); });
    // carry the filters over to the other view where they still apply
    $all('#filters input[data-group=status]').forEach(function (i) { i.checked = keepFilters.status.indexOf(i.value) >= 0; });
    $all('#filters input[data-group=severity]').forEach(function (i) { i.checked = keepFilters.severity.indexOf(i.value) >= 0; });
    $('#flt-q').value = keepFilters.q || '';
    if (keepFilters.area) {
      if (!$all('#flt-area option').some(function (o) { return o.value === keepFilters.area; })) {
        $('#flt-area').appendChild(h('option', { value: keepFilters.area, text: keepFilters.area + ' (none in this report)' }));
      }
      $('#flt-area').value = keepFilters.area;
    }
    readFilters();
    applyFilters(true);
    $all('#viewswitch input').forEach(function (i) { i.checked = i.value === state.view; i.disabled = !isView(i.value); });
  }
  function switchView(view, quiet) {
    if (!isView(view) || view === state.view) return;
    state.view = view;
    renderAll();
    hashNote('');
    setHash('', true);
    if (!quiet) say(VIEW_LABEL[view] + ' is shown.');
  }
  function applyHash() {
    var parsed = parseHash(), view = parsed.view, target = parsed.target;
    if (view === 'smoke') return;
    if (!view) view = 'found';
    if (!isView(view)) {
      hashNote('The end of the address is not part of this report. The first review is shown.');
      view = 'found'; target = '';
    } else hashNote('');
    if (view !== state.view) { state.view = view; renderAll(); }
    if (!target) return;
    if (SECTIONS.some(function (s) { return s[0] === target; })) {
      var head = document.getElementById('h-' + target);
      if (head) head.setAttribute('tabindex', '-1');
      scrollToEl(document.getElementById(target), head);
    }
    else openFinding(target, true);
  }
  function measureBar() {
    var bar = $('#bar');
    if (bar && bar.offsetHeight) document.documentElement.style.setProperty('--bar', bar.offsetHeight + 'px');
  }
  function wire() {
    $('#viewswitch').addEventListener('change', function (ev) { if (ev.target && ev.target.name === 'view') switchView(ev.target.value); });
    $('#secnav').addEventListener('click', function (ev) {
      var a = ev.target.closest ? ev.target.closest('a[data-sec]') : null;
      if (!a) return;
      ev.preventDefault();
      var id = a.getAttribute('data-sec'), head = document.getElementById('h-' + id);
      setHash(id);
      head.setAttribute('tabindex', '-1');
      scrollToEl(document.getElementById(id), head);
    });
    window.addEventListener('hashchange', applyHash);
    window.addEventListener('popstate', applyHash);
    window.addEventListener('resize', measureBar);
  }
  function boot(info) {
    INFO = info; DATA = window.FRESH_EYES || {}; LOGS = window.FRESH_EYES_LOG || {};
    if (!info.ok || !DATA.found) {
      $('#main').appendChild(h('p', { 'class': 'nojs', text: 'The report data could not be loaded. The page expects data/report-found.js and the other three data files next to it.' }));
      document.title = location.hash === '#smoke' ? 'smoke failed: no data' : document.title;
      return;
    }
    wire();
    var first = parseHash().view;
    state.view = isView(first) ? first : 'found';
    renderAll();
    measureBar();
    applyHash();
    if (location.hash === '#smoke') runSmoke();
  }

  // ------------------------------------------------------------------ scripted self-test (index.html#smoke)
  function runSmoke() {
    smokeMode = true;
    var step = 'start';
    function need(cond, msg) { if (!cond) throw new Error(step + ': ' + msg); }
    function visible() { return $all('#findings-list .finding:not(.is-hidden)').length; }
    function pick(view) { var i = $('#viewswitch input[value=' + view + ']'); i.checked = true; i.dispatchEvent(new Event('change', { bubbles: true })); }
    Promise.resolve().then(function () {
      step = 'load';
      need(state.view === 'found', 'the first view is not the first review');
      need(visible() === DATA.found.findings.length && visible() > 0, 'not every finding is listed');
      need($all('#honest li').length === 5 && $('#honest').textContent.indexOf(DATA.found.probes.note) >= 0 && $('#honest').textContent.indexOf(DATA.found.evals.note) >= 0, 'the notes from the data are not at the top');

      step = 'switch view';
      pick('fixed');
      need(state.view === 'fixed' && document.body.getAttribute('data-view') === 'fixed', 'the view did not change');
      need($all('#resolved-list li').length === DATA.fixed.resolved.length && DATA.fixed.resolved.length > 0, 'the resolved list is missing');
      need(visible() === DATA.fixed.findings.length, 'the re-test findings are not listed');
      need(location.hash === '#fixed', 'the hash does not hold the view');
      var gone = DATA.fixed.resolved[0].id;
      openFinding(gone, false, false);
      need($('#hash-note').textContent.indexOf(gone + ' is resolved') === 0, 'a link to a resolved finding says it does not exist');
      pick('found');
      var qs = DATA.found.findings.filter(function (f) { return f.status === 'not_verified'; });
      need($all('#findings-list .sevgroup[data-sev=questions] .finding').length === qs.length && qs.length > 0, 'the open questions are not in their own group');
      need(!$('#findings-list .sevgroup:not([data-sev=questions]) .finding .badge.st-not_verified, #findings-list .sevgroup:not([data-sev=questions]) [data-status=not_verified]'), 'an open question is listed among the findings');
      need($('#flt-count').textContent.indexOf((DATA.found.findings.length - qs.length) + ' findings and ' + qs.length + ' open questions') === 0, 'the count mixes findings and open questions');
      need(state.view === 'found' && !$('#resolved-list'), 'the first review did not come back');

      step = 'filter';
      var likely = DATA.found.findings.filter(function (f) { return f.status === 'likely'; });
      var box = $('#flt-status-likely');
      box.checked = true; box.dispatchEvent(new Event('change', { bubbles: true }));
      need(visible() === likely.length && likely.length > 0, 'the status filter shows ' + visible() + ', expected ' + likely.length);
      need($all('#findings-list .finding:not(.is-hidden) .needs').length === likely.length, 'a likely finding does not say what would confirm it');
      var q = $('#flt-q');
      q.value = likely[0].id; q.dispatchEvent(new Event('input', { bubbles: true }));
      need(visible() === 1, 'search by id did not narrow to one finding');
      $('#btn-clear').click();
      need(visible() === DATA.found.findings.length, 'clearing the filters did not restore the list');

      step = 'open a finding';
      var f0 = DATA.found.findings[0], li = document.getElementById(domId('f-', f0.id));
      $('.f-toggle', li).click();
      need(!li.classList.contains('closed') && $('.f-toggle', li).getAttribute('aria-expanded') === 'true', 'the finding did not open');
      need(location.hash === '#found/' + f0.id, 'the hash does not point at the open finding');
      need($('.how', li).textContent.indexOf(STATUS[f0.status].meaning) >= 0, 'the status meaning is not shown');
      need(f0.evidence.length === $all('.ev', li).length, 'not all evidence is shown');
      $('.f-toggle', li).click();
      need(li.classList.contains('closed'), 'the finding did not close');

      step = 'matrix to finding';
      var cellBtn = $('#access button.acc-bad[data-finding]');
      need(!!cellBtn, 'no contradiction cell links to a finding');
      var target = cellBtn.getAttribute('data-finding');
      $('#flt-status-not_verified').checked = true; $('#flt-status-not_verified').dispatchEvent(new Event('change', { bubbles: true }));
      cellBtn.click();
      var tli = document.getElementById(domId('f-', target));
      need(tli && !tli.classList.contains('closed') && !tli.classList.contains('is-hidden'), 'the finding behind the cell did not open');
      need(document.activeElement === $('.f-toggle', tli), 'focus did not move to the finding');
      need($all('.ev-probe', tli).length > 0, 'the finding has no probe evidence');

      step = 'verify';
      return runVerify();
    }).then(function (res) {
      need(res && res.ok && res.total === LOGS.found.length, 'the untouched log does not verify');
      need($('#log-result').className.indexOf('fl-ok') >= 0, 'the result is not shown as verified');
      step = 'tamper';
      return tamper();
    }).then(function (res) {
      need(res && !res.ok && res.first && res.failures.length === 1, 'the edited log still verifies');
      need(res.first.index === logState.tampered.index, 'the wrong line is named');
      need($('#log-fail-line').textContent.indexOf('line ' + res.first.line) >= 0, 'the failing line is not named on the page');
      need($all('#log-rows tr.badrow').length === 1, 'the failing row is not marked');
      step = 'reset';
      $('#btn-reset').click();
      need(!logState.tampered && $('#btn-reset').disabled, 'reset did not restore the entry');
      return runVerify();
    }).then(function (res) {
      need(res && res.ok, 'the log does not verify after reset');
      step = 'export';
      $('#btn-md').click();
      need(lastExport && /\.md$/.test(lastExport.name), 'no Markdown file was built');
      need(!window.FRESH_EYES_MD || lastExport.text === window.FRESH_EYES_MD.found, 'the download is not the auditor\'s Markdown');
      DATA.found.findings.forEach(function (f) { need(lastExport.text.indexOf(f.id) >= 0 && lastExport.text.indexOf(f.title) >= 0, f.id + ' is missing from the Markdown'); });
      need(lastExport.text.indexOf(DATA.found.probes.note) >= 0 && lastExport.text.indexOf(DATA.found.runlog.head) >= 0, 'the Markdown lacks the probes note or the log head');
      document.title = 'smoke ok';
      document.body.setAttribute('data-smoke', 'ok');
    }).catch(function (err) {
      document.title = 'smoke failed: ' + (err && err.message ? err.message : err);
      document.body.setAttribute('data-smoke', 'failed');
    });
  }

  window.FEApp = {
    loadData: loadData,
    filterFindings: filterFindings,
    countBy: countBy,
    toMarkdown: toMarkdown,
    estimateText: estimateText,
    roleLabel: roleLabel,
    honestItems: honestItems,
    findingForCell: findingForCell,
    findingForScenario: findingForScenario,
    findingForCoverage: findingForCoverage,
    sevLabel: sevLabel,
    STATUS: STATUS
  };

  if (document.getElementById('main') && document.getElementById('viewswitch')) loadData(boot);
})();
