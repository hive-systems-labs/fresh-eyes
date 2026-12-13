/* fresh-eyes: run log verification and data checks.
   No dependencies. Works from file:// and does not need crypto.subtle. */
(function (root) {
  'use strict';

  var ZERO = '0000000000000000000000000000000000000000000000000000000000000000';
  var HEX64 = /^[0-9a-f]{64}$/;

  // ---------------------------------------------------------------- SHA-256
  var K = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
  ]);

  // UTF-8 bytes of a string. A lone surrogate becomes U+FFFD, as TextEncoder does.
  function utf8(str) {
    var out = [], i, c, d;
    for (i = 0; i < str.length; i++) {
      c = str.charCodeAt(i);
      if (c >= 0xd800 && c <= 0xdbff) {
        d = i + 1 < str.length ? str.charCodeAt(i + 1) : 0;
        if (d >= 0xdc00 && d <= 0xdfff) { c = 0x10000 + ((c - 0xd800) << 10) + (d - 0xdc00); i++; }
        else c = 0xfffd;
      } else if (c >= 0xdc00 && c <= 0xdfff) c = 0xfffd;
      if (c < 0x80) out.push(c);
      else if (c < 0x800) out.push(0xc0 | (c >> 6), 0x80 | (c & 63));
      else if (c < 0x10000) out.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
      else out.push(0xf0 | (c >> 18), 0x80 | ((c >> 12) & 63), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
    }
    return new Uint8Array(out);
  }

  function sha256Bytes(bytes) {
    var len = bytes.length;
    var total = (((len + 8) >> 6) + 1) << 6; // padded length, a multiple of 64
    var m = new Uint8Array(total);
    m.set(bytes);
    m[len] = 0x80;
    var bits = len * 8;
    m[total - 4] = (bits >>> 24) & 255; m[total - 3] = (bits >>> 16) & 255;
    m[total - 2] = (bits >>> 8) & 255; m[total - 1] = bits & 255;
    var hi = Math.floor(len / 0x20000000); // high word of the bit length
    m[total - 8] = (hi >>> 24) & 255; m[total - 7] = (hi >>> 16) & 255;
    m[total - 6] = (hi >>> 8) & 255; m[total - 5] = hi & 255;

    var h = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
    var w = new Uint32Array(64);
    var off, i, a, b, c, d, e, f, g, hh, s0, s1, t1, t2, x;
    for (off = 0; off < total; off += 64) {
      for (i = 0; i < 16; i++) {
        w[i] = (m[off + i * 4] << 24) | (m[off + i * 4 + 1] << 16) | (m[off + i * 4 + 2] << 8) | m[off + i * 4 + 3];
      }
      for (i = 16; i < 64; i++) {
        x = w[i - 15]; s0 = ((x >>> 7) | (x << 25)) ^ ((x >>> 18) | (x << 14)) ^ (x >>> 3);
        x = w[i - 2]; s1 = ((x >>> 17) | (x << 15)) ^ ((x >>> 19) | (x << 13)) ^ (x >>> 10);
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) | 0;
      }
      a = h[0]; b = h[1]; c = h[2]; d = h[3]; e = h[4]; f = h[5]; g = h[6]; hh = h[7];
      for (i = 0; i < 64; i++) {
        s1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
        t1 = (hh + s1 + ((e & f) ^ (~e & g)) + K[i] + w[i]) | 0;
        s0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
        t2 = (s0 + ((a & b) ^ (a & c) ^ (b & c))) | 0;
        hh = g; g = f; f = e; e = (d + t1) | 0; d = c; c = b; b = a; a = (t1 + t2) | 0;
      }
      h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
    }
    var hex = '';
    for (i = 0; i < 8; i++) hex += ('00000000' + h[i].toString(16)).slice(-8);
    return hex;
  }

  function sha256Hex(str) { return sha256Bytes(utf8(str)); }

  function subtleAvailable() {
    try { return !!(root.crypto && root.crypto.subtle && typeof root.crypto.subtle.digest === 'function'); }
    catch (err) { return false; }
  }

  function sha256HexSubtle(str) {
    return root.crypto.subtle.digest('SHA-256', utf8(str)).then(function (buf) {
      var bytes = new Uint8Array(buf), hex = '', i;
      for (i = 0; i < bytes.length; i++) hex += (bytes[i] < 16 ? '0' : '') + bytes[i].toString(16);
      return hex;
    });
  }

  // ---------------------------------------------------------------- run log
  // Accepts an array of {seq, prev, body, hash} objects or of raw JSONL strings.
  function normaliseLog(raw) {
    if (!Array.isArray(raw)) return [];
    return raw.map(function (line) {
      var o = line;
      if (typeof line === 'string') { try { o = JSON.parse(line); } catch (err) { o = {}; } }
      o = o && typeof o === 'object' ? o : {};
      return { seq: o.seq, prev: o.prev, body: o.body, hash: o.hash };
    });
  }

  function pause() { return new Promise(function (resolve) { setTimeout(resolve, 0); }); }

  /* Recomputes the chain. For every line: seq counts up by one, prev equals the hash of the
     line before (64 zeros for the first), and hash equals sha256(prev + "\n" + body) over
     UTF-8 bytes. Then the last hash is compared with the head recorded in the report.
     options: { head, entries, engine: 'auto' | 'js' | 'subtle', chunk, onProgress } */
  function verifyChain(lines, options) {
    options = options || {};
    var useSubtle = options.engine === 'subtle' || (options.engine !== 'js' && subtleAvailable());
    var chunk = options.chunk || 64;
    var failures = [], i = 0, prevHash = ZERO, prevSeq = null;
    var started = Date.now();

    function fail(index, code, message) {
      failures.push({ index: index, line: index + 1, seq: lines[index] ? lines[index].seq : null, code: code, message: message });
    }
    function checkLine(index, digest) {
      var e = lines[index];
      if (typeof e.seq !== 'number' || (prevSeq !== null && e.seq !== prevSeq + 1)) {
        fail(index, 'seq', 'The sequence number is ' + e.seq + ', expected ' + (prevSeq === null ? 'a number' : prevSeq + 1) + '.');
      }
      if (e.prev !== prevHash) {
        fail(index, 'prev', 'Its "prev" value does not match the hash of the line before it.');
      }
      if (digest !== e.hash) {
        fail(index, 'hash', 'Its content no longer matches its recorded hash.');
      }
      prevSeq = typeof e.seq === 'number' ? e.seq : prevSeq;
      prevHash = typeof e.hash === 'string' ? e.hash : '';
    }
    function digestOf(e) {
      var text = String(e.prev) + '\n' + String(e.body);
      if (typeof e.body !== 'string' || typeof e.prev !== 'string') return Promise.resolve(null);
      return useSubtle ? sha256HexSubtle(text) : Promise.resolve(sha256Hex(text));
    }
    function step() {
      var end = Math.min(lines.length, i + chunk), jobs = [], j;
      for (j = i; j < end; j++) jobs.push(digestOf(lines[j]));
      return Promise.all(jobs).then(function (digests) {
        for (j = 0; j < digests.length; j++) checkLine(i + j, digests[j]);
        i = end;
        if (options.onProgress) options.onProgress(i, lines.length);
        if (i < lines.length) return pause().then(step);
        return null;
      });
    }
    return Promise.resolve().then(lines.length ? step : function () { return null; }).then(function () {
      var last = lines.length ? lines[lines.length - 1].hash : ZERO;
      var headGiven = typeof options.head === 'string';
      var headOk = !headGiven || options.head === last;
      var countGiven = typeof options.entries === 'number';
      var countOk = !countGiven || options.entries === lines.length;
      return {
        ok: failures.length === 0 && headOk && countOk && lines.length > 0,
        total: lines.length,
        failures: failures,
        first: failures.length ? failures[0] : null,
        lastHash: last,
        headOk: headOk,
        countOk: countOk,
        engine: useSubtle ? 'subtle' : 'js',
        ms: Date.now() - started
      };
    });
  }

  // ---------------------------------------------------------------- data sanity
  var SEVERITIES = ['critical', 'high', 'medium', 'low'];
  var STATUSES = ['confirmed', 'likely', 'not_verified'];
  var KINDS = ['code', 'probe', 'eval', 'note'];
  var OBSERVED = ['allow', 'deny', 'not_run'];
  var BANNED = ['cutting-edge', 'revolutionary', 'seamless', 'unlock', 'leverage', 'world-class', 'robust'];

  function isStr(v) { return typeof v === 'string' && v.length > 0; }
  function isNum(v) { return typeof v === 'number' && isFinite(v); }
  function isObj(v) { return !!v && typeof v === 'object' && !Array.isArray(v); }

  /* Checks one report (and its log, when given) against the schema the viewer relies on.
     Returns { errors: [...], warnings: [...] }. Errors are things the page cannot show
     correctly; warnings are things a reader would notice. */
  function checkReport(r, lines) {
    var errors = [], warnings = [];
    function err(m) { errors.push(m); }
    function warn(m) { warnings.push(m); }
    if (!isObj(r)) return { errors: ['The report is not an object.'], warnings: [] };
    if (r.schema !== 1) err('schema is ' + JSON.stringify(r.schema) + ', expected 1.');
    if (!isObj(r.tool) || !isStr(r.tool.name) || !isStr(r.tool.version)) err('tool.name and tool.version are required.');
    if (!isStr(r.label)) err('label is required.');
    if (!isObj(r.target) || !isStr(r.target.name)) err('target.name is required.');
    else {
      if (!isNum(r.target.files)) warn('target.files is not a number.');
      if (!isNum(r.target.lines)) warn('target.lines is not a number.');
    }
    if (!isStr(r.generated_at) || isNaN(Date.parse(r.generated_at))) err('generated_at is not a date.');
    if (!isObj(r.probes) || typeof r.probes.ran !== 'boolean') err('probes.ran is required.');
    else if (!isStr(r.probes.note)) err('probes.note is required: the page quotes it at the top.');

    var findings = Array.isArray(r.findings) ? r.findings : null;
    if (!findings) { err('findings is not an array.'); findings = []; }
    var ids = {}, bySev = {}, byStatus = {}, prevRank = -1, estMin = 0, estMax = 0;
    SEVERITIES.forEach(function (s) { bySev[s] = 0; });
    STATUSES.forEach(function (s) { byStatus[s] = 0; });
    findings.forEach(function (f, n) {
      var where = 'findings[' + n + ']' + (f && f.id ? ' ' + f.id : '');
      if (!isObj(f)) { err(where + ' is not an object.'); return; }
      if (!isStr(f.id)) err(where + ': id is required.');
      else if (ids[f.id]) err(where + ': id is used twice.');
      ids[f.id] = true;
      ['rule', 'title', 'why', 'fix', 'how_we_know'].forEach(function (k) {
        if (!isStr(f[k])) err(where + ': ' + k + ' is required.');
      });
      if (!isStr(f.area)) warn(where + ': area is missing, so the area filter cannot find it.');
      if (SEVERITIES.indexOf(f.severity) < 0) err(where + ': severity ' + JSON.stringify(f.severity) + ' is not one of ' + SEVERITIES.join(', ') + '.');
      else bySev[f.severity]++;
      if (STATUSES.indexOf(f.status) < 0) err(where + ': status ' + JSON.stringify(f.status) + ' is not one of ' + STATUSES.join(', ') + '.');
      else byStatus[f.status]++;
      var rank = SEVERITIES.indexOf(f.severity) * 10 + STATUSES.indexOf(f.status);
      if (rank < prevRank) warn(where + ': findings are not sorted by severity, then status.');
      prevRank = Math.max(prevRank, rank);
      if ((f.status === 'likely' || f.status === 'not_verified') && !isStr(f.needs)) {
        err(where + ': status is ' + f.status + ' but "needs" does not say what would confirm it.');
      }
      if (f.location !== null && f.location !== undefined) {
        if (!isObj(f.location) || !isStr(f.location.file)) err(where + ': location.file is required when location is given.');
      } else if (f.status !== 'not_verified') warn(where + ': no location.');
      if (f.estimate_hours !== null && f.estimate_hours !== undefined) {
        if (!isObj(f.estimate_hours) || !isNum(f.estimate_hours.min) || !isNum(f.estimate_hours.max)) err(where + ': estimate_hours needs numeric min and max.');
        else { estMin += f.estimate_hours.min; estMax += f.estimate_hours.max; if (f.estimate_hours.min > f.estimate_hours.max) err(where + ': estimate min is above max.'); }
      }
      if (!Array.isArray(f.evidence)) err(where + ': evidence is not an array.');
      else {
        if (f.status === 'confirmed' && !f.evidence.some(function (e) { return e && (e.kind === 'code' || e.kind === 'probe' || e.kind === 'eval'); })) {
          err(where + ': status is confirmed but no code, probe or eval evidence is attached.');
        }
        f.evidence.forEach(function (e, k) {
          var ew = where + ' evidence[' + k + ']';
          if (!isObj(e) || KINDS.indexOf(e.kind) < 0) { err(ew + ': kind is not one of ' + KINDS.join(', ') + '.'); return; }
          if (e.kind === 'code') {
            if (!isStr(e.file) || !isNum(e.start) || !Array.isArray(e.lines)) err(ew + ': code evidence needs file, start and lines.');
            else if (Array.isArray(e.highlight) && e.highlight.some(function (h) { return h < e.start || h >= e.start + e.lines.length; })) warn(ew + ': a highlighted line is outside the excerpt.');
          }
          if (e.kind === 'probe') {
            if (!isStr(e.method) || !isStr(e.path)) err(ew + ': probe evidence needs method and path.');
            if (lines && isNum(e.log_seq) && !lines.some(function (l) { return l.seq === e.log_seq; })) err(ew + ': log_seq ' + e.log_seq + ' is not in the run log.');
          }
          if (e.kind === 'eval') {
            if (!isStr(e.case_id)) err(ew + ': eval evidence needs case_id.');
            else if (isObj(r.evals) && Array.isArray(r.evals.cases) && !r.evals.cases.some(function (c) { return c.id === e.case_id; })) err(ew + ': case ' + e.case_id + ' is not in evals.cases.');
          }
          if (e.kind === 'note' && !isStr(e.text)) warn(ew + ': note evidence has no "text".');
        });
      }
      if (f.retest !== null && f.retest !== undefined) {
        if (!isObj(f.retest) || ['still_open', 'new'].indexOf(f.retest.state) < 0) err(where + ': retest.state must be still_open or new.');
      }
    });

    if (!isObj(r.summary)) err('summary is required.');
    else {
      STATUSES.forEach(function (s) {
        var given = isObj(r.summary.by_status) ? (r.summary.by_status[s] || 0) : null;
        if (given !== byStatus[s]) err('summary.by_status.' + s + ' is ' + given + ' but ' + byStatus[s] + ' findings have that status.');
      });
      SEVERITIES.forEach(function (s) {
        var given = isObj(r.summary.by_severity) ? (r.summary.by_severity[s] || 0) : null;
        if (given !== bySev[s]) warn('summary.by_severity.' + s + ' is ' + given + ' but ' + bySev[s] + ' findings have that severity. The page counts the findings itself.');
      });
      if (!isObj(r.summary.estimate_hours) || !isNum(r.summary.estimate_hours.min) || !isNum(r.summary.estimate_hours.max)) err('summary.estimate_hours needs numeric min and max.');
      else if (Math.abs(r.summary.estimate_hours.min - estMin) > 1e-9 || Math.abs(r.summary.estimate_hours.max - estMax) > 1e-9) {
        warn('summary.estimate_hours is ' + r.summary.estimate_hours.min + ' to ' + r.summary.estimate_hours.max + ' but the findings add up to ' + estMin + ' to ' + estMax + '.');
      }
    }

    if (!Array.isArray(r.resolved)) err('resolved is not an array.');
    else r.resolved.forEach(function (x, n) {
      if (!isObj(x) || !isStr(x.title) || !isStr(x.how_we_know) || SEVERITIES.indexOf(x.severity) < 0) err('resolved[' + n + '] needs title, severity and how_we_know.');
    });

    var am = r.access_matrix;
    if (!isObj(am) || !Array.isArray(am.roles) || !Array.isArray(am.rows)) err('access_matrix.roles and access_matrix.rows are required.');
    else {
      var bad = 0, cellsTotal = 0;
      am.rows.forEach(function (row, n) {
        var where = 'access_matrix.rows[' + n + ']';
        if (!isObj(row) || !isStr(row.resource) || !isStr(row.action) || !Array.isArray(row.cells)) { err(where + ' needs resource, action and cells.'); return; }
        am.roles.forEach(function (role) {
          var cell = row.cells.filter(function (c) { return c && c.role === role; })[0];
          if (!cell) { err(where + ': no cell for role ' + role + '.'); return; }
          cellsTotal++;
          if (['allow', 'deny'].indexOf(cell.expected) < 0) err(where + ' ' + role + ': expected must be allow or deny.');
          if (OBSERVED.indexOf(cell.observed) < 0) err(where + ' ' + role + ': observed must be allow, deny or not_run.');
          if (cell.observed === 'not_run') { if (cell.ok === true) err(where + ' ' + role + ': a probe that did not run cannot be ok.'); }
          else if (typeof cell.ok !== 'boolean') err(where + ' ' + role + ': ok must be true or false.');
          else if (cell.observed !== 'not_run' && cell.ok !== (cell.expected === cell.observed)) err(where + ' ' + role + ': ok does not agree with expected and observed.');
          if (cell.ok === false && cell.observed !== 'not_run') bad++;
        });
      });
      var scen = Array.isArray(am.scenarios) ? am.scenarios : [];
      if (!Array.isArray(am.scenarios)) err('access_matrix.scenarios is not an array.');
      scen.forEach(function (s, n) {
        if (!isObj(s) || !isStr(s.title) || !isStr(s.expected) || !isStr(s.observed) || typeof s.ok !== 'boolean') err('access_matrix.scenarios[' + n + '] needs title, expected, observed and ok.');
        else if (!s.ok) bad++;
      });
      if (isObj(r.probes) && isNum(r.probes.contradictions) && r.probes.contradictions !== bad) {
        warn('probes.contradictions is ' + r.probes.contradictions + ' but the matrix and scenarios show ' + bad + '.');
      }
      if (isObj(r.probes) && isNum(r.probes.total) && r.probes.total < cellsTotal) {
        warn('probes.total is ' + r.probes.total + ' but the matrix alone has ' + cellsTotal + ' cells.');
      }
    }

    var ev = r.evals;
    if (!isObj(ev) || !Array.isArray(ev.versions) || !Array.isArray(ev.cases) || !isObj(ev.totals)) err('evals.versions, evals.totals and evals.cases are required.');
    else {
      if (!isStr(ev.note)) err('evals.note is required: the page quotes it at the top.');
      if (!isObj(ev.graders)) warn('evals.graders is missing, so failed checks cannot be explained.');
      ev.versions.forEach(function (v) {
        var pass = 0;
        ev.cases.forEach(function (c) {
          var res = isObj(c) && isObj(c.results) ? c.results[v] : null;
          if (!isObj(res) || typeof res.pass !== 'boolean') { err('evals case ' + (c && c.id) + ' has no result for ' + v + '.'); return; }
          if (res.pass) pass++;
          if (!Array.isArray(res.failed)) err('evals case ' + c.id + ' ' + v + ': failed is not an array.');
          else {
            if (res.pass !== (res.failed.length === 0)) err('evals case ' + c.id + ' ' + v + ': pass does not agree with the failed list.');
            if (isObj(ev.graders)) res.failed.forEach(function (g) { if (!isStr(ev.graders[g])) warn('evals case ' + c.id + ' ' + v + ': grader ' + g + ' has no description.'); });
          }
        });
        var t = ev.totals[v];
        if (!isObj(t) || t.pass !== pass || t.total !== ev.cases.length) err('evals.totals.' + v + ' does not match the cases (' + pass + ' of ' + ev.cases.length + ' pass).');
      });
      if (ev.versions.length === 2) {
        var a = ev.versions[0], b = ev.versions[1], reg = [], imp = [];
        ev.cases.forEach(function (c) {
          var ra = c.results && c.results[a], rb = c.results && c.results[b];
          if (!ra || !rb) return;
          if (ra.pass && !rb.pass) reg.push(c.id);
          if (!ra.pass && rb.pass) imp.push(c.id);
        });
        if (!Array.isArray(ev.regressions) || ev.regressions.slice().sort().join() !== reg.sort().join()) err('evals.regressions does not match the cases (' + reg.join(', ') + ').');
        if (!Array.isArray(ev.improvements) || ev.improvements.slice().sort().join() !== imp.sort().join()) err('evals.improvements does not match the cases (' + imp.join(', ') + ').');
      }
    }

    var cov = r.coverage;
    if (!isObj(cov) || !Array.isArray(cov.inspected) || !Array.isArray(cov.not_inspected)) err('coverage.inspected and coverage.not_inspected are required.');
    else {
      cov.not_inspected.forEach(function (c, n) {
        if (!isObj(c) || !isStr(c.what) || !isStr(c.why) || !isStr(c.needs)) err('coverage.not_inspected[' + n + '] needs what, why and needs.');
      });
      if (cov.not_inspected.length !== byStatus.not_verified) warn('coverage.not_inspected has ' + cov.not_inspected.length + ' items but ' + byStatus.not_verified + ' findings are not verified.');
    }

    if (!isObj(r.runlog) || !isNum(r.runlog.entries) || !isStr(r.runlog.head) || !HEX64.test(r.runlog.head)) err('runlog.entries and runlog.head (64 hex characters) are required.');
    else if (lines) {
      if (lines.length !== r.runlog.entries) err('runlog.entries is ' + r.runlog.entries + ' but the log has ' + lines.length + ' lines.');
      if (lines.length && lines[lines.length - 1].hash !== r.runlog.head) err('runlog.head is not the hash of the last log line.');
      lines.forEach(function (l, n) {
        if (typeof l.seq !== 'number' || !HEX64.test(String(l.prev)) || !HEX64.test(String(l.hash)) || typeof l.body !== 'string') { err('run log line ' + (n + 1) + ' needs seq, prev, body and hash.'); return; }
        try { var b = JSON.parse(l.body); if (!isObj(b) || !isStr(b.stage) || !isStr(b.event)) warn('run log line ' + (n + 1) + ': body has no stage or event.'); }
        catch (e2) { err('run log line ' + (n + 1) + ': body is not JSON.'); }
      });
    }

    var text = JSON.stringify(r).toLowerCase();
    BANNED.forEach(function (w) { if (text.indexOf(w) >= 0) warn('The report text contains the banned word "' + w + '".'); });
    return { errors: errors, warnings: warnings };
  }

  root.FEVerify = {
    ZERO: ZERO,
    utf8: utf8,
    sha256Hex: sha256Hex,
    sha256HexSubtle: sha256HexSubtle,
    subtleAvailable: subtleAvailable,
    normaliseLog: normaliseLog,
    verifyChain: verifyChain,
    checkReport: checkReport,
    SEVERITIES: SEVERITIES,
    STATUSES: STATUSES
  };
})(window);
