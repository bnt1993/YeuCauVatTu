// Cảnh 3D ở trang đăng nhập: thùng vật tư đi trên băng tải qua từng cổng duyệt, mỗi cổng đóng một dấu lên phiếu.
// Sửa xong chạy: npm install && npm run build
import {
  ACESFilmicToneMapping, AmbientLight, BoxGeometry, CanvasTexture, CylinderGeometry, DirectionalLight, Group, HemisphereLight,
  Mesh, MeshStandardMaterial, OrthographicCamera, PCFSoftShadowMap, PlaneGeometry, Scene, SRGBColorSpace, WebGLRenderer,
} from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";

const INK = 0x16324f, WAIT = 0xf2b705, OK = 0x1a9153, STEEL = 0xb9c4cd;
const GATES = ["Kho", "Sup", "Head of Hall", "Maintenance"];
const GATE_X = [-4.5, -1.5, 1.5, 4.5], FROM = -7.7, TO = 7.7;
const MOVE = 1.5, STAMP = 1.3, REST = 0.8;                     // giây
const TOTAL = GATES.length * (MOVE + STAMP) + MOVE + REST;

const mats = new Map();
const mat = (color, rough = 0.62, metal = 0) => {
  const k = `${color}/${rough}/${metal}`;
  if (!mats.has(k)) mats.set(k, new MeshStandardMaterial({ color, roughness: rough, metalness: metal }));
  return mats.get(k);
};
function block(parent, [w, h, d], [x, y, z], material, r = 0.05) {
  const geo = r ? new RoundedBoxGeometry(w, h, d, 3, Math.min(r, w / 2.1, h / 2.1, d / 2.1)) : new BoxGeometry(w, h, d);
  const m = new Mesh(geo, material);
  m.position.set(x, y, z);
  m.castShadow = m.receiveShadow = true;
  parent.add(m);
  return m;
}
function picture(w, h, draw) {
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  const t = new CanvasTexture(c);
  t.colorSpace = SRGBColorSpace;
  t.anisotropy = 8;
  t.redraw = (...a) => { const g = c.getContext("2d"); g.clearRect(0, 0, w, h); draw(g, ...a); t.needsUpdate = true; };
  return t;
}

function build(scene) {
  block(scene, [18.6, 0.5, 6.6], [0, -0.27, 0], mat(0xdfe5ea, 0.85), 0.22);
  block(scene, [18.6, 0.16, 6.6], [0, -0.56, 0], mat(0x0d2238), 0.08);
  // Vạch an toàn hai bên băng tải
  for (const z of [-1.32, 1.32]) for (let x = -8; x <= 8; x += 1) block(scene, [0.56, 0.012, 0.1], [x, -0.012, z], mat(WAIT, 0.8), 0);

  // Băng tải
  const rollers = [];
  for (const z of [-0.86, 0.86]) block(scene, [16.4, 0.2, 0.13], [0, 0.72, z], mat(INK, 0.5), 0.05);
  for (let x = -7.6; x <= 7.7; x += 3.04) for (const z of [-0.8, 0.8]) block(scene, [0.15, 0.68, 0.15], [x, 0.33, z], mat(0x4c6072, 0.5), 0.03);
  const rg = new CylinderGeometry(0.1, 0.1, 1.6, 14);
  for (let x = -8; x <= 8.01; x += 0.32) {
    const m = new Mesh(rg, mat(STEEL, 0.32, 0.55));
    m.rotation.x = Math.PI / 2; m.position.set(x, 0.72, 0); m.receiveShadow = true;
    scene.add(m); rollers.push(m);
  }

  // Cổng duyệt
  const gates = GATES.map((name, i) => {
    const g = new Group(); g.position.x = GATE_X[i]; scene.add(g);
    // Chỉ có cột phía sau để không che thùng hàng
    block(g, [0.5, 2.75, 0.42], [0, 1.36, -1.3], mat(0xf4f7f9, 0.5), 0.08);
    block(g, [0.95, 0.12, 0.8], [0, 0.04, -1.3], mat(0x4c6072, 0.5), 0.04);
    block(g, [0.72, 0.42, 2.5], [0, 2.85, -0.42], mat(0x2a5580, 0.45), 0.1);
    const sign = picture(512, 128, (c) => {
      c.fillStyle = "#ffffff"; c.beginPath(); c.roundRect(4, 4, 504, 120, 18); c.fill();
      c.fillStyle = "#16324f"; c.font = "700 76px 'Be Vietnam Pro','Segoe UI',sans-serif"; c.textAlign = "center"; c.textBaseline = "middle";
      c.fillText(name, 256, 68, 470);
    });
    sign.redraw();
    document.fonts?.load("700 76px 'Be Vietnam Pro'").then(() => sign.redraw(), () => {});
    const board = new Mesh(new PlaneGeometry(2.56, 0.64), new MeshStandardMaterial({ map: sign, transparent: true, roughness: 0.7 }));
    board.position.set(0, 3.5, 0.72); g.add(board);
    block(g, [0.09, 0.44, 0.09], [0, 3.14, 0.66], mat(0x4c6072), 0.02);
    const lampMat = new MeshStandardMaterial({ color: STEEL, roughness: 0.35, emissive: 0x000000 });
    const lamp = new Mesh(new CylinderGeometry(0.17, 0.17, 0.24, 24), lampMat);
    lamp.position.set(0, 3.18, -0.95); lamp.castShadow = true; g.add(lamp);
    // Tay đóng dấu
    const arm = new Group(); g.add(arm);
    block(arm, [0.16, 0.9, 0.16], [0, 0.55, 0], mat(STEEL, 0.3, 0.6), 0.04);
    block(arm, [0.56, 0.2, 0.56], [0, 0.02, 0], mat(0xb3261e, 0.5), 0.06);
    return { arm, lampMat };
  });

  // Thùng vật tư, mặt trên là phiếu
  const crate = new Group(); scene.add(crate);
  block(crate, [1.36, 0.92, 1.2], [0, 0.46, 0], mat(0xc89058, 0.85), 0.05);
  block(crate, [0.2, 0.935, 1.215], [0.45, 0.46, 0], mat(0xe6c08c, 0.7), 0.03);
  const paper = picture(256, 256, (c, n) => {
    c.fillStyle = "#ffffff"; c.fillRect(0, 0, 256, 256);
    c.fillStyle = "#16324f"; c.fillRect(18, 20, 150, 18);
    c.fillStyle = "#c3ccd4"; for (let y = 58; y < 118; y += 20) c.fillRect(18, y, y === 98 ? 120 : 220, 8);
    for (let k = 0; k < 4; k++) {
      const x = 18 + (k % 2) * 114, y = 134 + Math.floor(k / 2) * 56;
      c.lineWidth = 5; c.strokeStyle = k < n ? "#1e6b46" : "#d3dbe1"; c.strokeRect(x, y, 104, 44);
      if (k < n) { c.lineWidth = 10; c.lineJoin = c.lineCap = "round"; c.beginPath(); c.moveTo(x + 34, y + 22); c.lineTo(x + 47, y + 33); c.lineTo(x + 72, y + 11); c.stroke(); }
    }
  });
  const sheet = new Mesh(new PlaneGeometry(0.98, 0.98), new MeshStandardMaterial({ map: paper, roughness: 0.9 }));
  sheet.rotation.x = -Math.PI / 2; sheet.position.set(-0.14, 0.928, 0); sheet.receiveShadow = true; crate.add(sheet);

  // Hàng chờ ở đầu vào, hàng đã giao ở đầu ra
  const pile = (x, z, list) => { for (const [dx, y, dz, s, c] of list) block(scene, [s, s * 0.8, s], [x + dx, y, z + dz], mat(c, 0.85), 0.05); };
  pile(-7.4, 2.35, [[0, 0.38, 0, 0.95, 0xc89058], [1.1, 0.34, 0.1, 0.84, 0xd9a56c], [0.4, 1.06, 0, 0.74, 0xe0b27c]]);
  block(scene, [2.6, 0.14, 1.5], [6.9, 0.07, 2.35], mat(0x9a6a3b, 0.9), 0.03);
  pile(6.3, 2.35, [[0, 0.52, 0, 0.95, 0xc89058], [1.1, 0.52, 0, 0.95, 0xd9a56c], [0.5, 1.26, 0, 0.86, 0xc89058]]);
  for (const [x, z] of [[-9, 2.9], [9, 2.9], [9, -2.9]]) {
    const m = new Mesh(new CylinderGeometry(0.12, 0.15, 0.8, 18), mat(WAIT, 0.6)); m.position.set(x * 0.985, 0.38, z); m.castShadow = true; scene.add(m);
  }
  return { rollers, gates, crate, paper };
}

const ease = (t) => t * t * (3 - 2 * t);

function mount(host, button) {
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const renderer = new WebGLRenderer({ antialias: true, alpha: true, powerPreference: "low-power" });
  renderer.toneMapping = ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.12;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = PCFSoftShadowMap;
  renderer.domElement.setAttribute("aria-hidden", "true");
  host.prepend(renderer.domElement);

  const scene = new Scene(), root = new Group();
  scene.add(root);
  scene.add(new HemisphereLight(0xffffff, 0x8fa6ba, 1.5), new AmbientLight(0xffffff, 0.35));
  const sun = new DirectionalLight(0xfff3dc, 2.5);
  sun.position.set(4, 12, 8); sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  Object.assign(sun.shadow.camera, { left: -11, right: 11, top: 8, bottom: -8, near: 1, far: 32 });
  sun.shadow.bias = -0.0004; sun.shadow.normalBias = 0.03;
  scene.add(sun);
  const { rollers, gates, crate, paper } = build(root);
  const camera = new OrthographicCamera(-1, 1, 1, -1, 0.1, 80);
  camera.position.set(11, 11.5, 17); camera.lookAt(0, 0.9, 0);

  let marks = -1, tilt = [0, 0], now = [0, 0];
  function pose(t) {
    // Vị trí thùng và cổng đang làm việc tại thời điểm t
    let x = TO, at = GATES.length, part = 1, done = GATES.length;
    for (let i = 0, s = 0; i < GATES.length; i++, s += MOVE + STAMP) {
      const a = i ? GATE_X[i - 1] : FROM;
      if (t < s + MOVE) { x = a + (GATE_X[i] - a) * ease((t - s) / MOVE); at = -1; done = i; break; }
      if (t < s + MOVE + STAMP) { x = GATE_X[i]; at = i; part = (t - s - MOVE) / STAMP; done = part > 0.42 ? i + 1 : i; break; }
      if (i === GATES.length - 1) { const f = Math.min(1, (t - s - MOVE - STAMP) / MOVE); x = GATE_X[i] + (TO - GATE_X[i]) * ease(f); at = -1; }
    }
    crate.position.set(x, 0.83, 0);
    const size = Math.min(1, (x - FROM) / 0.9, (TO - x) / 0.9);
    crate.scale.setScalar(Math.max(0.001, size));
    for (const r of rollers) r.rotation.y = -x / 0.1;
    if (done !== marks) { marks = done; paper.redraw(done); }
    gates.forEach((g, i) => {
      const press = i === at ? Math.sin(Math.PI * Math.min(1, part / 0.84)) : 0;
      g.arm.position.y = 2.62 - 0.76 * Math.pow(Math.max(0, press), 0.6);
      const color = i < done ? OK : i === at ? WAIT : STEEL;
      g.lampMat.color.setHex(color);
      g.lampMat.emissive.setHex(color === STEEL ? 0 : color);
      g.lampMat.emissiveIntensity = 0.3;
    });
  }
  function resize() {
    const w = host.clientWidth, h = host.clientHeight;
    if (!w || !h) return;
    renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
    renderer.setSize(w, h, false);
    const phone = w < 700, half = Math.max(phone ? 8.8 : 9.9, (phone ? 4.6 : 6.4) * w / h);     // luôn thấy trọn băng tải
    camera.left = -half; camera.right = half;
    camera.top = half * h / w; camera.bottom = -camera.top;
    camera.updateProjectionMatrix();
    draw();
  }
  const draw = () => renderer.render(scene, camera);

  let clock = still.matches ? 2 * (MOVE + STAMP) + MOVE + STAMP * 0.36 : 0, last = 0, frame = 0, paused = false;
  function tick(ms) {
    frame = 0;
    const dt = Math.min(0.05, (ms - last) / 1000); last = ms;
    clock = (clock + dt) % TOTAL;
    now = now.map((v, i) => v + (tilt[i] - v) * Math.min(1, dt * 5));
    root.rotation.set(now[1], now[0], 0);
    pose(clock); draw(); run();
  }
  const run = () => { if (!frame && !paused && !still.matches && !document.hidden) frame = requestAnimationFrame(tick); };
  const halt = () => { cancelAnimationFrame(frame); frame = 0; };
  const start = () => { halt(); last = performance.now(); run(); };
  const sync = () => { button.hidden = still.matches; if (still.matches) { halt(); pose(clock); draw(); } else start(); };

  addEventListener("pointermove", (e) => {
    if (e.pointerType === "mouse") tilt = [(e.clientX / innerWidth - 0.5) * 0.12, (e.clientY / innerHeight - 0.5) * 0.05];
  });
  button.addEventListener("click", () => { paused = !paused; button.textContent = paused ? "Chạy tiếp" : "Tạm dừng"; if (paused) halt(); else start(); });
  document.addEventListener("visibilitychange", () => (document.hidden ? halt() : start()));
  still.addEventListener("change", sync);
  renderer.domElement.addEventListener("webglcontextlost", () => { halt(); renderer.domElement.remove(); button.hidden = true; host.classList.remove("on"); });
  new ResizeObserver(resize).observe(host);
  host.classList.add("on");
  pose(clock); resize(); sync();
}

const host = document.querySelector("[data-scene]");
if (host) {
  // Máy không có WebGL: giữ danh sách các cấp duyệt bằng chữ.
  try { mount(host, host.querySelector("[data-scene-stop]")); } catch { host.querySelector("canvas")?.remove(); }
}
