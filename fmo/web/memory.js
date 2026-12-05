// The /memory page: layers, knowledge graph, one failure's story, what is in force. Data: GET /api/memory.
(function () {
  "use strict";
  var NS = "http://www.w3.org/2000/svg";
  var data = null, pinned = null, story = null, stepAt = 0;
  var $ = function (id) { return document.getElementById(id); };
  function esc(value) {
    return String(value === null || value === undefined ? "" : value)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  function cut(text, n) { text = String(text || ""); return text.length > n ? text.slice(0, n - 1) + "…" : text; }
  function when(at) {
    if (!at) return "";
    var d = new Date(at);
    return isNaN(d) ? String(at) : d.toLocaleString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", day: "numeric", month: "short" });
  }
  var STATUS = { accepted: "accepted", rejected: "rejected", withdrawn: "withdrawn", in_force: "in force", failed: "failure",
    untested: "no gate verdict", published: "published", superseded: "replaced", neutral: "" };
  function pill(status) { return STATUS[status] ? '<span class="pill ' + esc(status) + '">' + esc(STATUS[status]) + "</span>" : ""; }
  function results(map) {
    var out = Object.keys(map || {}).map(function (k) { return '<span class="chip ' + esc(map[k]) + '">' + esc(k) + ": " + esc(map[k]) + "</span>"; });
    return out.length ? '<div class="chips">' + out.join("") + "</div>" : "";
  }

  function layers() {
    var html = "";
    data.layers.forEach(function (layer, i) {
      html += '<div class="panel layer"><div class="tag">' + (i + 1) + (i === 0 ? " · fastest" : i === data.layers.length - 1 ? " · slowest" : "") +
        "</div><h3>" + esc(layer.name) + '</h3><div class="what">' + esc(layer.what) + '</div><div class="meta">Lives in: ' +
        layer.where.map(function (w) { return /\//.test(w) ? "<code>" + esc(w) + "</code>" : esc(w); }).join(", ") +
        '</div><div class="meta">Changes: ' + esc(layer.pace) + "</div><ul>" +
        layer.lines.map(function (line) { return "<li>" + esc(line) + "</li>"; }).join("") + "</ul></div>";
      var bridge = data.bridges.filter(function (b) { return !b.loop; })[i];
      if (i < data.layers.length - 1) html += '<div class="arrow"><b>&rarr;</b>' + esc(bridge ? bridge.label : "") + "</div>";
    });
    $("band").innerHTML = html;
    var names = {};
    data.layers.forEach(function (l) { names[l.key] = l.name.replace(" memory", ""); });
    $("loops").innerHTML = data.bridges.filter(function (b) { return b.loop; }).map(function (b) {
      return '<div class="loop"><b>' + esc(names[b.from]) + " &rarr; " + esc(names[b.to]) + ":</b> " + esc(b.label) + "</div>";
    }).join("");
  }

  // ---- graph ----
  var pos = {}, nodeEl = {}, edgeEls = [];
  function el(name, attrs, parent) {
    var node = document.createElementNS(NS, name);
    Object.keys(attrs || {}).forEach(function (k) { node.setAttribute(k, attrs[k]); });
    if (parent) parent.appendChild(node);
    return node;
  }
  function graph() {
    var svg = $("graph"), g = data.graph;
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    var W = Math.max(svg.parentNode.clientWidth - 28, 860), cols = g.columns.length;
    var colW = W / cols, w = Math.min(200, colW - 36), h = 48, pitch = 58, top = 40;
    var byCol = {};
    g.nodes.forEach(function (n) { (byCol[n.col] = byCol[n.col] || []).push(n); });
    var rows = Math.max.apply(null, Object.keys(byCol).map(function (c) { return byCol[c].length; }).concat([1]));
    var H = top + rows * pitch + 8;
    svg.setAttribute("viewBox", "0 0 " + W + " " + H);
    svg.setAttribute("height", H);
    var defs = el("defs", {}, svg);
    ["#6e7681", "#58a6ff", "#e3b341"].forEach(function (colour, i) {
      var m = el("marker", { id: "arr" + i, viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 8, markerHeight: 8, markerUnits: "userSpaceOnUse", orient: "auto-start-reverse" }, defs);
      el("path", { d: "M0,0 L10,5 L0,10 z", fill: colour }, m);
    });
    g.columns.forEach(function (title, c) {
      el("text", { x: c * colW + colW / 2, y: 18, "text-anchor": "middle", "class": "colhead" }, svg).textContent = colW < 150 ? title.replace(" (proposal)", "") : title;
      if (c) el("line", { x1: c * colW, y1: 28, x2: c * colW, y2: H, stroke: "#21262d" }, svg);
    });
    pos = {}; nodeEl = {}; edgeEls = [];
    Object.keys(byCol).forEach(function (c) {
      var list = byCol[c], offset = (rows - list.length) * pitch / 2;
      list.forEach(function (n, r) { pos[n.id] = { x: c * colW + (colW - w) / 2, y: top + offset + r * pitch + (pitch - h) / 2, col: +c }; });
    });
    var edgeLayer = el("g", {}, svg), nodeLayer = el("g", {}, svg);
    g.edges.forEach(function (e) {
      var a = pos[e.from], b = pos[e.to];
      if (!a || !b) return;
      var d;
      if (a.col === b.col) {
        var down = b.y > a.y;
        d = "M" + (a.x + w / 2) + "," + (down ? a.y + h : a.y) + " L" + (b.x + w / 2) + "," + (down ? b.y : b.y + h);
      } else {
        var fwd = b.col > a.col, x1 = fwd ? a.x + w : a.x, x2 = fwd ? b.x : b.x + w, y1 = a.y + h / 2, y2 = b.y + h / 2;
        var bend = Math.max(24, Math.abs(x2 - x1) * 0.45) * (fwd ? 1 : -1);
        d = "M" + x1 + "," + y1 + " C" + (x1 + bend) + "," + y1 + " " + (x2 - bend) + "," + y2 + " " + x2 + "," + y2;
      }
      var faint = e.kind === "ran" || e.kind === "source case";
      var path = el("path", { d: d, "class": "edge" + (faint ? " faint" : ""), "marker-end": "url(#arr" + (faint ? 2 : 0) + ")" }, edgeLayer);
      el("title", {}, path).textContent = e.kind;
      edgeEls.push({ e: e, path: path, faint: faint });
    });
    var chars = Math.floor((w - 16) / 8.3), subChars = Math.floor((w - 16) / 6.5);
    function fit(node, text, n) {  // A text a little too long is squeezed to fit; a much longer one is cut.
      if (text.length > n && text.length <= n * 1.3) { node.setAttribute("textLength", w - 16); node.setAttribute("lengthAdjust", "spacingAndGlyphs"); }
      node.textContent = cut(text, Math.floor(n * 1.3));
    }
    g.nodes.forEach(function (n) {
      var p = pos[n.id];
      var group = el("g", { "class": "node " + n.status, transform: "translate(" + p.x + "," + p.y + ")" }, nodeLayer);
      el("rect", { width: w, height: h, rx: 7 }, group);
      fit(el("text", { x: 8, y: 20, "font-weight": 700 }, group), String(n.label || ""), chars);
      fit(el("text", { x: 8, y: 38, "class": "sub" }, group), String(n.sub || n.events[0] || ""), subChars);
      el("title", {}, group).textContent = n.label + " — " + (n.sub || "") + (n.events.length ? " (" + n.events.join(", ") + ")" : "");
      group.addEventListener("mouseenter", function () { focus(n.id, false); });
      group.addEventListener("mouseleave", function () { focus(pinned, false); });
      group.addEventListener("click", function () { pinned = n.id; focus(n.id, true); });
      nodeEl[n.id] = group;
    });
    $("gcount").textContent = data.counts.nodes + " nodes, " + data.counts.edges + " links, from " + data.counts.events +
      " journal events (" + data.counts.runs + " simulator runs folded into the nodes that made them)";
  }
  function chain(id) {
    var seen = {}; seen[id] = true;
    [["from", "to"], ["to", "from"]].forEach(function (dir) {
      var queue = [id];
      while (queue.length) {
        var at = queue.shift();
        data.graph.edges.forEach(function (e) {
          if (e.kind === "ran" || e.kind === "restored" || e.kind === "source case") return;
          if (e[dir[0]] === at && !seen[e[dir[1]]]) { seen[e[dir[1]]] = true; queue.push(e[dir[1]]); }
        });
      }
    });
    return seen;
  }
  function focus(id, show) {
    var seen = id && nodeEl[id] ? chain(id) : null;
    Object.keys(nodeEl).forEach(function (key) {
      nodeEl[key].classList.toggle("dim", !!seen && !seen[key]);
      nodeEl[key].classList.toggle("sel", key === id);
    });
    edgeEls.forEach(function (item) {
      var e = item.e, on = !!(seen && seen[e.from] && seen[e.to] && e.kind !== "restored");
      if (item.faint) {
        var touch = e.from === id || e.to === id;
        item.path.classList.toggle("show", touch);
        if (touch) { nodeEl[e.from].classList.remove("dim"); nodeEl[e.to].classList.remove("dim"); }
        return;
      }
      item.path.classList.toggle("hot", on);
      item.path.classList.toggle("dim", !!seen && !on);
      item.path.setAttribute("marker-end", "url(#arr" + (on ? 1 : 0) + ")");
    });
    if (id && nodeEl[id] && (show || id !== detailFor)) detail(id);
  }
  var detailFor = null;
  var TYPES = { failure: "Failure", "case": "Saved case", proposal: "Diagnosis (proposal)", gate: "Verify gate", lesson: "Lesson",
    rule: "Rule", version: "Memory version", dream: "Dream", withdraw: "Withdrawal", other: "Other event" };
  function detail(id) {
    var n = data.graph.nodes.filter(function (x) { return x.id === id; })[0];
    if (!n) return;
    detailFor = id;
    var d = n.detail || {}, html = '<div class="kv">' + esc(TYPES[n.type] || n.type) + "</div><h3>" + esc(n.label) + "</h3>" + pill(n.status);
    if (n.events.length) html += '<span class="mono">' + esc(n.events.join(", ")) + "</span>";
    if (n.at) html += '<div class="kv">When: <b>' + esc(when(n.at)) + "</b></div>";
    if (n.actor) html += '<div class="kv">Produced by: <b>' + esc(n.actor) + "</b>" +
      (n.actor === "openai" ? " (language model, " + esc(data.model.default_id) + " by default in the code)" : "") + "</div>";
    if (n.case) html += '<div class="kv">Case: <b>' + esc(n.case) + "</b></div>";
    if (n.version !== null && n.version !== undefined && n.type !== "version") html += '<div class="kv">Happened under memory: <b>v' + esc(n.version) + "</b></div>";
    if (d.change) html += '<div class="kv">Change: <b>' + esc(d.change) + "</b></div>";
    if (d.changes && d.changes.length) html += '<div class="kv">Changes: <b>' + esc(d.changes.join("; ")) + "</b></div>";
    if (n.text && n.type !== "rule" && n.type !== "version") html += "<blockquote>" + (n.type === "proposal" || n.type === "lesson" ? "Reason given: " : "") + esc(n.text) + "</blockquote>";
    if (n.type === "gate") {
      html += '<div class="kv">Each saved case, rerun with the candidate memory:</div>' + results(d.results);
      html += '<div class="kv">Cases that had passed and now fail: <b>' + esc((d.broke || []).join(", ") || "none") + "</b></div>";
      html += '<div class="kv">Failing cases made worse: <b>' + esc((d.worsened || []).join(", ") || "none recorded by this gate") + "</b></div>";
      if (d.withdrawn_later) html += "<blockquote>Withdrawn later (" + esc(d.withdrawn_later.event) + "): a review found this change made a failing case worse" +
        (d.withdrawn_later.worsened ? ": " + esc(d.withdrawn_later.worsened) : "") + ".</blockquote>";
    }
    if (d.verified) html += '<div class="kv">Gate evidence kept on the lesson: <b>' + esc(d.verified.passed) + " of " + esc(d.verified.total) +
      " cases passed, target case " + esc(d.verified.target_result || "?") + "</b></div>";
    if (d.withdrawn && d.withdrawn.reason) html += "<blockquote>Withdrawn: " + esc(d.withdrawn.reason) + "</blockquote>";
    if (d.from_lessons && d.from_lessons.length) html += '<div class="kv">From lessons: <b>' + esc(d.from_lessons.join(", ")) + "</b></div>";
    if (n.type === "rule") html += '<div class="kv">' + (d.reflex ? "A reflex: it switches on during a run when the robot senses the condition." : "Matched before the run from what the case sets up.") + "</div>";
    if (n.type === "dream") ["axis", "signal", "quiet_peaks", "hazard_peaks", "gap", "uncovered", "harmless"].forEach(function (k) {
      if (d[k] !== undefined && d[k] !== null) html += '<div class="kv">' + esc(k.replace("_", " ")) + ": <b>" + esc(JSON.stringify(d[k])) + "</b></div>";
    });
    if (n.type === "withdraw" && d.worsened_words) html += '<div class="kv">Made worse: <b>' + esc(d.worsened_words) + "</b></div>";
    if (d.backfilled) html += '<div class="kv">Backfilled: this event was written into the journal after the fact, from the saved lesson and scoreboard.</div>';
    if (n.refs.length) html += '<div class="kv">Came from (refs): <b>' + esc(n.refs.join(", ")) + "</b></div>";
    if (n.runs.length) html += '<div class="kv">' + n.runs.length + ' simulator run(s):</div><div class="runs mono">' + n.runs.map(function (r) {
      return esc(r.id) + (r.case ? " · " + esc(r.case) : "") + (r.result ? " · " + esc(r.result) : "");
    }).join("<br>") + "</div>";
    $("detail").innerHTML = html;
  }

  // ---- one failure's story ----
  function pickStory(caseId, at) {
    story = data.stories.filter(function (s) { return s.case === caseId; })[0] || data.stories[0] || null;
    stepAt = story ? Math.max(0, Math.min(story.steps.length - 1, at || 0)) : 0;
    drawStep();
  }
  function drawStep() {
    if (!story) { $("step").innerHTML = "No failure has entered the loop yet, so there is no story to tell."; $("dots").innerHTML = ""; return; }
    $("dots").innerHTML = story.steps.map(function (s, i) {
      return '<span class="dot' + (i === stepAt ? " on" : "") + '" data-i="' + i + '">' + (i + 1) + ". " + esc(s.kind) + "</span>";
    }).join("");
    var s = story.steps[stepAt];
    var html = '<div class="when">Step ' + (stepAt + 1) + " of " + story.steps.length + " · " + esc(story.case) + ": " + esc(story.what) + " · " +
      esc(when(s.at)) + ' · <span class="mono">' + esc(s.event) + "</span> · by " + esc(s.actor) + "</div><h3>" + esc(s.title) + " " + pill(s.kind === "publish" ? "" : s.status) + "</h3>";
    html += '<div class="text">' + esc(s.text) + "</div>";
    if (s.kind === "proposal") {
      var tried = (s.already_tried || []).map(function (t) { return "<li>" + esc(t.change) + ": gate " + esc(t.verdict) + "</li>"; }).join("");
      if (s.is_model) {
        html += '<div class="io"><div><h4>What the language model was given</h4><ul>' +
          data.model.given.map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") + "</ul>" +
          '<div class="kv" style="margin-top:6px;color:var(--dim)">' + esc(s.facts.join("; ")) + ".</div></div>" +
          "<div><h4>What it produced (from the journal)</h4><div><b>" + esc(s.text) + "</b></div><blockquote>" + esc(s.why) + "</blockquote>" +
          (tried ? "<h4>Already tried before this</h4><ul>" + tried + "</ul>" : "") + "</div></div>" +
          '<div class="honest">The model (OpenAI, ' + esc(data.model.default_id) + " by default in fmo/llm.py) only proposes. It cannot change memory. " +
          "The simulator gate in the next step decides. The list on the left is what the code sends (fmo/diagnose.py); the journal keeps the model's reply, not the prompt.</div>";
      } else {
        html += "<blockquote>Reason given: " + esc(s.why) + '</blockquote><div class="honest">This proposal did not come from the language model. The journal records its proposer as "' +
          esc(s.actor) + '". It still has to pass the same simulator gate.</div>';
      }
      if (s.status === "untested") html += '<div class="honest">No gate verdict for this proposal is recorded in the journal.</div>';
    } else if (s.kind === "gate") {
      html += results(s.results);
      if (s.why) html += "<blockquote>" + esc(s.why) + "</blockquote>";
      html += '<div class="kv">Rule of the gate today (the worse-outcome check was added after memory v3 was withdrawn): the target case must pass, nothing that passed may now fail, and nothing that was failing may get worse. ' +
        "Made worse here: <b>" + esc((s.worsened || []).join(", ") || "none recorded by this gate") + "</b>. " + esc(s.runs) + " simulator runs back this verdict.</div>";
      if (s.later) html += '<div class="honest">This verdict did not hold. A later review (' + esc(s.later.event) + ") found the change made a failing case worse" +
        (s.later.worsened ? " (" + esc(s.later.worsened) + ")" : "") + ", so memory v" + esc(s.later.version) + " was withdrawn and the gate now checks for that.</div>";
    } else if (s.why) {
      html += "<blockquote>" + esc(s.why) + "</blockquote>";
    }
    if (s.kind !== "proposal" && s.facts && s.facts.length) html += '<div class="kv">' + esc(s.facts.join("; ")) + "</div>";
    $("step").innerHTML = html;
    if (s.node && nodeEl[s.node]) { pinned = s.node; focus(s.node, true); }
  }

  function inForce() {
    var f = data.in_force;
    var html = '<div class="kv">In force right now</div><div class="big">Memory v' + esc(f.version) + "</div><ul>" +
      f.settings.map(function (s) { return "<li>" + esc(s.words) + " = " + esc(s.value) + (s.adapter ? " (output adapter)" : "") + "</li>"; }).join("") + "</ul>";
    if (!f.settings.some(function (s) { return s.adapter; })) html += '<div class="kv">Output adapter: not changed (all at their defaults).</div>';
    html += f.rules.length ? "" : '<div class="kv">No rules in force.</div>';
    f.rules.forEach(function (r) {
      html += '<div style="margin-top:8px"><span class="pill in_force">' + esc(r.id) + "</span>" + esc(r.words) + '</div><div class="prov">' + esc(r.provenance.line) + "</div>";
      if (r.provenance.why) html += '<div class="kv">Reason recorded with the lesson: ' + esc(r.provenance.why) + "</div>";
      if (r.dreamed) html += '<div class="kv">Threshold placed by a dream: ' + esc(JSON.stringify(r.dreamed)) + "</div>";
    });
    html += '<div class="kv" style="margin-top:8px">' + (f.head ? "A learned layer is attached." : "No learned network is stored in memory (head is empty). The walking policy is frozen.") + "</div>";
    $("force").innerHTML = html;
  }

  function start(payload) {
    data = payload;
    $("sub").textContent = "memory v" + data.in_force.version + " · " + data.counts.events + " journal events";
    layers(); graph(); inForce();
    $("pick").innerHTML = data.stories.map(function (s) { return '<option value="' + esc(s.case) + '">' + esc(s.case) + ": " + esc(s.what) + "</option>"; }).join("");
    if (data.default_case) $("pick").value = data.default_case;
    $("notes").innerHTML = (data.notes.length ? data.notes : ["Nothing found."]).map(function (n) { return "<li>" + esc(n) + "</li>"; }).join("");
    $("role").innerHTML = "<b>Who decides.</b> A proposer (the language model" + (data.model.default_id ? ", " + esc(data.model.default_id) + " unless overridden" : "") +
      ", or a search over settings) only suggests a change and gives its reason. It cannot change memory. " +
      "The verify gate reruns every saved case in the simulator and decides: accepted changes are published, rejected ones are kept in the journal as things already tried.";
    var first = data.in_force.rules[0];
    // A link such as /memory#case=case_001&step=3 opens that case at that step (steps count from 1).
    var want = {};
    location.hash.replace(/^#/, "").split("&").forEach(function (part) { var kv = part.split("="); if (kv[1]) want[kv[0]] = decodeURIComponent(kv[1]); });
    var asked = want.case && data.stories.some(function (s) { return s.case === want.case; });
    if (asked) $("pick").value = want.case;
    pickStory(asked ? want.case : data.default_case, asked || want.step ? (parseInt(want.step, 10) || 1) - 1 : 0);
    pinned = !asked && !want.step && first && nodeEl[first.node] ? first.node : pinned;
    if (pinned) focus(pinned, true); else $("detail").innerHTML = '<div class="kv">Hover or click a node to see what it is and where it came from.</div>';
  }
  $("pick").addEventListener("change", function () { pickStory(this.value); });
  $("prev").addEventListener("click", function () { if (story && stepAt > 0) { stepAt--; drawStep(); } });
  $("next").addEventListener("click", function () { if (story && stepAt < story.steps.length - 1) { stepAt++; drawStep(); } });
  $("dots").addEventListener("click", function (ev) { var i = ev.target.getAttribute("data-i"); if (i !== null) { stepAt = +i; drawStep(); } });
  window.addEventListener("resize", function () { if (data) { graph(); focus(pinned, false); } });
  fetch("/api/memory").then(function (r) { return r.json(); }).then(start).catch(function (error) {
    $("err").textContent = "Could not load /api/memory: " + error;
  });
})();
