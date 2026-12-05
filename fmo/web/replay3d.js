// 3D replay of the run log for the demo page. Body pose (position, heading, tilt size) is from
// the 10 Hz log; the legs and the tilt direction are illustrative. The page works without this file.
import * as THREE from './vendor/three.module.js';
import { OrbitControls } from './vendor/OrbitControls.js';

const $ = id => document.getElementById(id);
const SIDES = {
  empty: { lane: -1.0, color: 0xe3b341, css: '#e3b341', name: 'no memory' },
  published: { lane: 1.0, color: 0x58a6ff, css: '#58a6ff', name: 'with memory' },
};
const BODY = [1.1, 0.5, 0.2], LEG = 0.34, STRIDE_M = 0.5, ARROW_M_PER_N = 1 / 500;
const HIPS = [[1, 1, 0], [1, -1, Math.PI], [-1, 1, Math.PI], [-1, -1, 0]]; // front/back, left/right, trot phase
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const lerp = (a, b, f) => a + (b - a) * f;
const Z = new THREE.Vector3(0, 0, 1), X = new THREE.Vector3(1, 0, 0), Y = new THREE.Vector3(0, 1, 0);

// ---- data -------------------------------------------------------------------------------------
export function prepare(r) {
  const s = r && r.series;
  if (!s || !s.x || !s.t || s.t.length < 2) return null;
  const n = s.t.length, p = r.params || {};
  const yaw = [s.yaw[0]];
  for (let i = 1; i < n; i++) { // unwrap so interpolation never spins the long way round
    let d = s.yaw[i] - s.yaw[i - 1];
    while (d > Math.PI) d -= 2 * Math.PI;
    while (d < -Math.PI) d += 2 * Math.PI;
    yaw.push(yaw[i - 1] + d);
  }
  const dist = [0], speed = [0];
  for (let i = 1; i < n; i++) {
    const step = Math.hypot(s.x[i] - s.x[i - 1], s.y[i] - s.y[i - 1]);
    dist.push(dist[i - 1] + step);
    speed.push(step / Math.max(1e-3, s.t[i] - s.t[i - 1]));
  }
  // Tilt direction is not logged. Tip toward the sideways motion of the body; default from the push side.
  const pushDir = (p.push_dir_deg || 0) * Math.PI / 180;
  let sign = Math.sin(pushDir) < -1e-6 ? -1 : 1, locked = false;
  const tilt = [];
  for (let i = 0; i < n; i++) {
    const a = Math.max(0, i - 2), b = Math.min(n - 1, i + 2), dt = Math.max(1e-3, s.t[b] - s.t[a]);
    const lat = ((s.x[b] - s.x[a]) * -Math.sin(yaw[i]) + (s.y[b] - s.y[a]) * Math.cos(yaw[i])) / dt;
    const up = clamp(s.up_z[i], -1, 1);
    if (!locked && Math.abs(lat) > 0.05) sign = lat > 0 ? 1 : -1;
    if (up < 0.85) locked = true; // once it is going over, do not flip sides
    tilt.push(sign * Math.acos(up));
  }
  return {
    n, t: s.t, x: s.x, y: s.y, z: s.height, yaw, up: s.up_z, pushN: s.push_n, reflex: s.reflex, dist, speed, tilt,
    pushDir, friction: p.friction == null ? 1 : +p.friction, fellAt: r.fell_at_s, minDistance: r.min_distance_m,
    end: s.t[n - 1],
  };
}

export function sample(d, time) {
  const t = clamp(time, d.t[0], d.end);
  let lo = 0, hi = d.n - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (d.t[m] <= t) lo = m; else hi = m; }
  const f = clamp((t - d.t[lo]) / Math.max(1e-6, d.t[hi] - d.t[lo]), 0, 1);
  const g = k => lerp(d[k][lo], d[k][hi], f);
  return {
    i: lo, x: g('x'), y: g('y'), z: g('z'), yaw: g('yaw'), up: g('up'), tilt: g('tilt'), dist: g('dist'),
    speed: g('speed'), pushN: d.pushN[lo], reflex: !!d.reflex[lo],
    fallen: d.fellAt != null && time >= d.fellAt,
  };
}

// ---- scene ------------------------------------------------------------------------------------
function segment(mesh, a, b) {
  const dir = new THREE.Vector3().subVectors(b, a), len = dir.length() || 1e-6;
  mesh.position.copy(a).addScaledVector(dir, 0.5);
  mesh.scale.set(1, len, 1);
  mesh.quaternion.setFromUnitVectors(Y, dir.divideScalar(len));
}

function makeRobot(side) {
  const root = new THREE.Group();
  const bodyMat = new THREE.MeshStandardMaterial({ color: side.color, roughness: 0.55, emissive: 0x000000 });
  const dark = new THREE.MeshStandardMaterial({ color: 0xaab4c0, roughness: 0.6 });
  root.add(new THREE.Mesh(new THREE.BoxGeometry(...BODY), bodyMat));
  const head = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.3, 0.12), dark);
  head.position.set(BODY[0] / 2 + 0.06, 0, 0.03);
  root.add(head);
  const tube = new THREE.CylinderGeometry(0.035, 0.035, 1, 10), ball = new THREE.SphereGeometry(0.05, 12, 8);
  const legs = HIPS.map(([sx, sy, phase]) => {
    const leg = { sx, sy, phase, hip: new THREE.Vector3(sx * 0.42, sy * 0.2, -0.06),
      upper: new THREE.Mesh(tube, dark), lower: new THREE.Mesh(tube, dark), foot: new THREE.Mesh(ball, dark) };
    root.add(leg.upper, leg.lower, leg.foot);
    return leg;
  });
  return { root, bodyMat, legs };
}

function poseLegs(robot, s, laneY) {
  const limp = Math.max(clamp((0.8 - s.up) / 0.3, 0, 1), s.z < 0.25 ? 1 : 0);
  const amp = clamp(s.speed / 0.4, 0, 1) * (1 - limp);
  const cos = Math.cos(s.yaw), sin = Math.sin(s.yaw);
  robot.root.updateMatrixWorld(true);
  for (const leg of robot.legs) {
    const phi = 2 * Math.PI * s.dist / STRIDE_M + leg.phase;
    const fx = leg.hip.x - 0.14 * Math.cos(phi) * amp, fy = leg.hip.y * 1.15;
    // Foot target on the ground under the hip (world), so feet stay planted while the body tilts.
    const target = robot.root.worldToLocal(new THREE.Vector3(
      s.x + cos * fx - sin * fy, s.y + laneY + sin * fx + cos * fy, 0.03 + 0.09 * Math.max(0, Math.sin(phi)) * amp));
    const limpTarget = new THREE.Vector3(leg.hip.x + leg.sx * 0.14, leg.hip.y + leg.sy * 0.4, leg.hip.z - 0.1);
    target.lerp(limpTarget, limp);
    const reach = new THREE.Vector3().subVectors(target, leg.hip);
    const len = clamp(reach.length(), 0.12, 2 * LEG - 0.005);
    reach.setLength(len);
    target.copy(leg.hip).add(reach);
    const along = reach.clone().normalize();
    const bend = new THREE.Vector3(-1, 0, 0).addScaledVector(along, along.x); // knee points backward
    if (bend.lengthSq() < 1e-6) bend.set(0, 0, 1);
    const knee = new THREE.Vector3().copy(leg.hip).addScaledVector(reach, 0.5)
      .addScaledVector(bend.normalize(), Math.sqrt(Math.max(0, LEG * LEG - len * len / 4)));
    segment(leg.upper, leg.hip, knee);
    segment(leg.lower, knee, target);
    leg.foot.position.copy(target);
  }
}

function makeArrow() {
  const mat = new THREE.MeshBasicMaterial({ color: 0xf85149 });
  const group = new THREE.Group();
  const shaft = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.035, 1, 10), mat);
  const tip = new THREE.Mesh(new THREE.ConeGeometry(0.11, 0.26, 14), mat);
  group.add(shaft, tip);
  group.visible = false;
  return { group, shaft, tip };
}

function makeFallFrame() {
  const group = new THREE.Group(), w = 0.9, h = 0.55;
  const pts = [[-w, -h], [w, -h], [w, h], [-w, h], [-w, -h]].map(([a, b]) => new THREE.Vector3(a, b, 0));
  const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts),
    new THREE.LineDashedMaterial({ color: 0xf85149, dashSize: 0.12, gapSize: 0.08 }));
  line.computeLineDistances();
  const fill = new THREE.Mesh(new THREE.PlaneGeometry(2 * w, 2 * h),
    new THREE.MeshBasicMaterial({ color: 0xf85149, transparent: true, opacity: 0.07, side: THREE.DoubleSide, depthWrite: false }));
  group.add(line, fill);
  return group;
}

function init() {
  const block = $('r3d'), canvas = $('r3canvas');
  if (!block || !canvas) return;
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  } catch (error) {
    console.warn('3D replay disabled: WebGL is not available.', error);
    return; // The block stays hidden; the rest of the page is unaffected.
  }
  renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
  THREE.Object3D.DEFAULT_UP.set(0, 0, 1); // The simulator is z-up, x forward, y left.
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x0d1117);
  scene.fog = new THREE.Fog(0x0d1117, 14, 42);
  const camera = new THREE.PerspectiveCamera(42, 2, 0.1, 200);
  camera.up.set(0, 0, 1);
  const VIEW = new THREE.Vector3(-2.6, -4.6, 2.5);
  camera.position.copy(VIEW);
  const controls = new OrbitControls(camera, canvas);
  controls.target.set(0, 0, 0.3);
  controls.maxPolarAngle = Math.PI / 2 - 0.03;
  controls.minDistance = 2;
  controls.maxDistance = 30;
  controls.update();
  scene.add(new THREE.HemisphereLight(0xffffff, 0x30363d, 1.6));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6);
  sun.position.set(-3, -4, 8);
  scene.add(sun);

  const groundMat = new THREE.MeshStandardMaterial({ color: 0x202833, roughness: 0.95 });
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(80, 80), groundMat);
  ground.position.set(0, 0, -0.005);
  scene.add(ground);
  const grids = [[0x6b7685, 0x3a4350], [0x9fd0f5, 0x4f86b3]].map(([major, minor]) => {
    const grid = new THREE.GridHelper(80, 80, major, minor);
    grid.rotation.x = Math.PI / 2;
    scene.add(grid);
    return grid;
  });
  const startLine = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(0, -2.2, 0.01), new THREE.Vector3(0, 2.2, 0.01)]),
    new THREE.LineBasicMaterial({ color: 0x9aa4af }));
  const minLine = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(0, -2.2, 0.01), new THREE.Vector3(0, 2.2, 0.01)]),
    new THREE.LineDashedMaterial({ color: 0x3fb950, dashSize: 0.15, gapSize: 0.1 }));
  minLine.computeLineDistances();
  scene.add(startLine, minLine);

  const overlay = $('r3labels');
  const label = css => { const el = document.createElement('div'); el.className = 'r3lab'; if (css) el.style.borderColor = css; overlay.appendChild(el); return el; };
  const minLabel = label('#3fb950');
  const actors = {};
  for (const [mem, side] of Object.entries(SIDES)) {
    const robot = makeRobot(side), arrow = makeArrow(), frame = makeFallFrame();
    const trail = new THREE.Line(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: side.color }));
    trail.frustumCulled = false;
    const group = new THREE.Group();
    group.add(robot.root, arrow.group, frame, trail);
    group.visible = false;
    scene.add(group);
    actors[mem] = { side, robot, arrow, frame, trail, group, label: label(side.css), data: null };
  }

  const clock = { t: 0, playing: false, speed: 1, end: 6, last: performance.now() };
  const play = $('r3play'), scrub = $('r3scrub'), readout = $('r3time'), note = $('r3note');
  const active = () => Object.values(actors).filter(a => a.data);
  const setPlaying = on => { clock.playing = on; play.textContent = on ? 'Pause' : (clock.t >= clock.end ? 'Replay' : 'Play'); };
  play.onclick = () => { if (!clock.playing && clock.t >= clock.end) clock.t = 0; setPlaying(!clock.playing); };
  scrub.oninput = () => { clock.t = +scrub.value; if (!clock.playing) setPlaying(false); };
  document.querySelectorAll('#r3speed button').forEach(b => b.onclick = () => {
    clock.speed = +b.dataset.s;
    document.querySelectorAll('#r3speed button').forEach(o => o.classList.toggle('on', o === b));
  });

  const follow = new THREE.Vector3(0, 0, 0.3);
  let snap = true;

  // Both traces share the same height and time scales. Rebuild only when the loaded runs change.
  const profile = $('height-lines');
  const playhead = document.querySelector('.playhead');
  function drawHeightProfile(live) {
    let lowest = 0, highest = 0.5;
    for (const actor of live) {
      for (const height of actor.data.z) {
        if (Number.isFinite(height)) {
          lowest = Math.min(lowest, height);
          highest = Math.max(highest, height);
        }
      }
    }
    const bottom = Math.floor(lowest * 4) / 4;
    const top = Math.ceil(highest * 4) / 4;
    const y = height => 100 * (top - height) / (top - bottom);
    const threshold = y(0.25);
    // Paint the dashed empty-memory trace last so coincident traces still show both colors.
    const lines = [...live].reverse().map(actor => {
      const {t, z} = actor.data;
      let move = true;
      const path = [];
      for (let i = 0; i < t.length; i++) {
        if (!Number.isFinite(z[i]) || !Number.isFinite(t[i])) { move = true; continue; }
        const x = 1000 * t[i] / (clock.end || 1);
        path.push(`${move ? 'M' : 'L'}${x.toFixed(2)},${y(z[i]).toFixed(2)}`);
        move = false;
      }
      const dash = actor.side === SIDES.empty ? 'stroke-dasharray="5 3"' : '';
      return `<path d="${path.join(' ')}" stroke="${actor.side.css}" ${dash}/>`;
    });
    profile.innerHTML = `<path class="fall-line" d="M0 ${threshold} H1000"/>${lines.join('')}`;
    profile.parentElement.style.setProperty('--threshold', threshold + '%');
    $('height-max').textContent = top + ' m';
    $('height-min').textContent = bottom + ' m';
    $('height-end').textContent = +clock.end.toFixed(2) + ' s';
    $('height-legend').innerHTML = live.map(actor =>
      `<span class="${actor.side === SIDES.empty ? 'without' : 'with'}">${actor.side.name}</span>`).join('');
  }

  function load(mem) {
    const actor = actors[mem];
    if (!actor) return;
    const run = (window.fmoRuns || {})[mem];
    actor.data = prepare(run);
    actor.group.visible = !!actor.data;
    actor.label.style.display = actor.data ? '' : 'none';
    if (actor.data) {
      const d = actor.data, pts = [];
      for (let i = 0; i < d.n; i++) pts.push(new THREE.Vector3(d.x[i], d.y[i] + actor.side.lane, 0.02));
      actor.trail.geometry.dispose();
      actor.trail.geometry = new THREE.BufferGeometry().setFromPoints(pts);
      actor.name = mem === 'published' && run.memory_version != null ? `with memory v${run.memory_version}` : actor.side.name;
    }
    const live = active();
    block.hidden = !live.length;
    if (!live.length) return;
    clock.end = Math.max(...live.map(a => a.data.end));
    scrub.max = clock.end.toFixed(2);
    drawHeightProfile(live);
    const icy = live.some(a => a.data.friction < 1);
    groundMat.color.set(icy ? 0x1c4263 : 0x202833);
    grids[0].visible = !icy;
    grids[1].visible = icy;
    const minimum = live.map(a => a.data.minDistance).find(v => v != null);
    minLine.visible = minimum != null;
    minLabel.style.display = minimum != null ? '' : 'none';
    if (minimum != null) { minLine.position.x = minimum; minLabel.textContent = `${(+minimum).toFixed(1)} m minimum distance`; }
    note.textContent = icy ? 'Blue floor: slippery (friction ' + Math.min(...live.map(a => a.data.friction)) + ')' : '';
    if (actor.data) { clock.t = 0; snap = true; setPlaying(true); } // A new result restarts both robots on one clock.
  }

  const projected = new THREE.Vector3();
  function place(el, x, y, z, w, h) {
    projected.set(x, y, z).project(camera);
    const shown = projected.z < 1 && Math.abs(projected.x) < 1.1 && Math.abs(projected.y) < 1.1;
    el.style.visibility = shown ? 'visible' : 'hidden';
    if (shown) el.style.transform = `translate(-50%,-100%) translate(${((projected.x + 1) / 2 * w).toFixed(1)}px,${((1 - projected.y) / 2 * h).toFixed(1)}px)`;
  }

  const qYaw = new THREE.Quaternion(), qRoll = new THREE.Quaternion();
  function frame(now) {
    requestAnimationFrame(frame);
    const dt = Math.min(0.1, (now - clock.last) / 1000);
    clock.last = now;
    const live = active();
    if (block.hidden || !live.length) return;
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    if (canvas.width !== Math.floor(w * renderer.getPixelRatio()) || canvas.height !== Math.floor(h * renderer.getPixelRatio())) {
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    }
    if (clock.playing) {
      clock.t += dt * clock.speed;
      if (clock.t >= clock.end) { clock.t = clock.end; setPlaying(false); }
    }
    scrub.value = clock.t;
    playhead.style.left = (100 * clock.t / (clock.end || 1)) + '%';
    readout.textContent = clock.t.toFixed(2) + ' s';

    const centre = new THREE.Vector3();
    const states = [];
    for (const actor of live) {
      const d = actor.data, s = sample(d, clock.t), lane = actor.side.lane, root = actor.robot.root;
      root.position.set(s.x, s.y + lane, s.z);
      qYaw.setFromAxisAngle(Z, s.yaw);
      qRoll.setFromAxisAngle(X, -s.tilt); // positive tilt tips toward the robot's left (+y)
      root.quaternion.copy(qYaw).multiply(qRoll);
      poseLegs(actor.robot, s, lane);
      actor.robot.bodyMat.color.set(s.reflex ? 0x3fb950 : actor.side.color); // green glow while the reflex is active
      actor.robot.bodyMat.emissive.set(s.reflex ? 0x2ea043 : 0x000000);
      actor.robot.bodyMat.emissiveIntensity = s.reflex ? 0.9 : 0;
      actor.frame.position.set(s.x, s.y + lane, 0.25);
      actor.frame.rotation.z = s.yaw;
      actor.trail.geometry.setDrawRange(0, s.i + 2);
      const pushing = s.pushN > 0;
      actor.arrow.group.visible = pushing;
      if (pushing) { // push_dir_deg is a world-frame angle: 0 = +x (forward), 90 = +y (left), 180 = -x
        const dir = new THREE.Vector3(Math.cos(d.pushDir), Math.sin(d.pushDir), 0), len = Math.max(0.5, s.pushN * ARROW_M_PER_N);
        actor.arrow.group.position.set(s.x, s.y + lane, s.z).addScaledVector(dir, -(len + 0.4));
        actor.arrow.group.quaternion.setFromUnitVectors(Y, dir);
        actor.arrow.shaft.scale.y = len - 0.26;
        actor.arrow.shaft.position.y = (len - 0.26) / 2;
        actor.arrow.tip.position.y = len - 0.13;
      }
      centre.add(root.position);
      states.push([actor, s]);
    }
    centre.divideScalar(live.length).setZ(0.3);
    const before = follow.clone();
    if (snap) { // New data: go back to the default chase view.
      follow.copy(centre);
      controls.target.copy(follow);
      camera.position.copy(follow).add(VIEW);
      snap = false;
    } else {
      follow.lerp(centre, 0.12);
      const move = follow.clone().sub(before);
      camera.position.add(move);
      controls.target.add(move);
    }
    controls.update();
    renderer.render(scene, camera);

    for (const [actor, s] of states) {
      const tags = [];
      if (s.pushN > 0) tags.push(`<b class="fall">PUSH ${s.pushN.toFixed(0)} N</b>`);
      if (s.reflex) tags.push('<b class="pass">REFLEX</b>');
      if (s.fallen) tags.push('<b class="fall">FELL</b>');
      const html = actor.name + (tags.length ? ' ' + tags.join(' ') : '');
      if (actor.html !== html) { actor.html = html; actor.label.innerHTML = html; }
      place(actor.label, s.x, s.y + actor.side.lane, Math.max(s.z, 0.3) + 0.45, w, h);
    }
    if (minLine.visible) place(minLabel, minLine.position.x, -2.3, 0, w, h);
  }

  window.addEventListener('fmo-run', e => { try { load(e.detail.mem); } catch (error) { console.warn('3D replay failed', error); block.hidden = true; } });
  for (const mem of Object.keys(SIDES)) load(mem);
  requestAnimationFrame(frame);
}

if (typeof document !== 'undefined') {
  try { init(); } catch (error) { console.warn('3D replay disabled', error); const b = $('r3d'); if (b) b.hidden = true; }
}
