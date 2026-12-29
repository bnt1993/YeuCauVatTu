"use strict";

// Chặn bấm hai lần; nút "Trả về" cần có lý do.
document.querySelectorAll("form[data-once]").forEach((form) => {
  form.addEventListener("submit", (e) => {
    if (form.dataset.sent) { e.preventDefault(); return; }
    const need = e.submitter && e.submitter.dataset.needs;
    const box = need && form.elements[need];
    if (box && !box.value.trim()) {
      e.preventDefault();
      box.setCustomValidity("Ghi lý do trả về để cấp trước biết cần xem lại điều gì.");
      box.reportValidity();
      box.addEventListener("input", () => box.setCustomValidity(""), { once: true });
      return;
    }
    form.dataset.sent = "1";
  });
});
window.addEventListener("pageshow", () => document.querySelectorAll("form[data-once]").forEach((f) => delete f.dataset.sent));

// Cài đặt: chỉ hiện các ô của cách gửi mail đang chọn.
const mode = document.querySelector("[data-mode]");
if (mode) {
  const sync = () => document.querySelectorAll("[data-show]").forEach((el) => {
    el.hidden = !el.dataset.show.split(" ").includes(mode.value);
  });
  mode.addEventListener("change", sync);
  sync();
}
const role = document.querySelector("[data-role]");
if (role) {
  const box = document.querySelector("[data-halls]");
  const sync = () => { if (box) box.hidden = !["requester", "sup", "head_hall"].includes(role.value); };
  role.addEventListener("change", sync);
  sync();
}

// Tạo và sửa phiếu.
const form = document.querySelector("form[data-request]");
if (form) {
  const lines = form.querySelector("[data-lines]");
  const tpl = form.querySelector("[data-line-template]");
  const errors = form.querySelector("[data-errors]");
  const send = form.querySelector("[data-send]");
  const picked = new Map();             // khóa dòng -> danh sách ảnh mới
  let next = lines.children.length;
  let busy = 0;
  let dirty = false;

  const keyOf = (line) => line.querySelector("[name=row]").value;
  const cell = (line, name) => line.querySelector(`[name=${name}_${keyOf(line)}]`);
  const isEmpty = (line) => ["sap", "name", "qty", "note"].every((n) => !cell(line, n).value.trim()) && !line.querySelector(".pic");

  function addLine() {
    const box = document.createElement("div");
    box.innerHTML = tpl.innerHTML.replaceAll("KEY", String(next++));
    const line = box.firstElementChild;
    lines.append(line);
    return line;
  }

  const info = (line) => line.querySelector("[data-info]");
  function setUnknown(line, on) {
    const box = line.querySelector("[data-new]");
    box.hidden = !on;
    if (!on) box.querySelector("input").checked = false;
  }

  async function lookup(line) {
    const code = cell(line, "sap").value.trim();
    info(line).replaceChildren();
    setUnknown(line, false);
    if (!code) return;
    try {
      const r = await fetch(`/api/vat-tu?ma=${encodeURIComponent(code)}&tru=${form.dataset.id}`, { headers: { "X-Requested-With": "fetch" } });
      const m = await r.json();
      if (!r.ok || cell(line, "sap").value.trim() !== code) return;
      setUnknown(line, m.unknown);
      const notes = [];
      if (m.stock) notes.push(Object.assign(document.createElement("div"), { className: "strong", textContent: m.stock }));
      for (const d of m.dup) notes.push(Object.assign(document.createElement("div"), { className: "dup", textContent: "Đang đặt ở " + d }));
      info(line).replaceChildren(...notes);
      if (m.name && !cell(line, "name").value.trim()) cell(line, "name").value = m.name;
      if (m.unit && !cell(line, "unit").value.trim()) cell(line, "unit").value = m.unit;
    } catch { /* mất mạng: người dùng tự gõ tên */ }
  }

  // Thu nhỏ ảnh ngay trên máy người dùng để gửi nhanh qua wifi.
  async function shrink(file) {
    try {
      const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
      const k = Math.min(1, 1600 / Math.max(bmp.width, bmp.height));
      const c = document.createElement("canvas");
      c.width = Math.max(1, Math.round(bmp.width * k));
      c.height = Math.max(1, Math.round(bmp.height * k));
      const x = c.getContext("2d");
      x.fillStyle = "#fff";
      x.fillRect(0, 0, c.width, c.height);
      x.drawImage(bmp, 0, 0, c.width, c.height);
      const blob = await new Promise((ok) => c.toBlob(ok, "image/jpeg", 0.85));
      return blob && blob.size < file.size ? new File([blob], file.name.replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" }) : file;
    } catch { return file; }           // không đọc được: để máy chủ kiểm tra và báo lỗi
  }

  async function addPhotos(line, files) {
    const key = keyOf(line);
    busy++;
    for (const f of files) {
      const small = await shrink(f);
      if (!line.isConnected) break;
      if (!picked.has(key)) picked.set(key, []);
      picked.get(key).push(small);
      const pic = document.createElement("div");
      pic.className = "pic";
      const img = document.createElement("img");
      img.alt = small.name;
      img.src = URL.createObjectURL(small);
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = "Bỏ ảnh";
      b.addEventListener("click", () => {
        picked.set(key, picked.get(key).filter((p) => p !== small));
        URL.revokeObjectURL(img.src);
        pic.remove();
      });
      pic.append(img, b);
      line.querySelector(".pics").append(pic);
    }
    busy--;
  }

  function showErrors(list) {
    errors.firstElementChild.replaceChildren(...list.map((t) => Object.assign(document.createElement("li"), { textContent: t })));
    errors.hidden = false;
    errors.scrollIntoView({ block: "center" });
  }

  form.addEventListener("input", () => { dirty = true; errors.hidden = true; });
  form.addEventListener("change", (e) => {
    const line = e.target.closest("[data-line]");
    if (e.target.matches("[data-sap]")) lookup(line);
    if (e.target.matches("[data-pick]")) {
      dirty = true;
      addPhotos(line, [...e.target.files]);
      e.target.value = "";
    }
  });
  form.addEventListener("click", (e) => {
    if (e.target.closest("[data-add]")) addLine().querySelector("[data-sap]").focus();
    if (e.target.closest("[data-unpic]")) { e.target.closest(".pic").remove(); dirty = true; }
    if (e.target.closest("[data-drop]")) {
      const line = e.target.closest("[data-line]");
      picked.delete(keyOf(line));
      line.remove();
      dirty = true;
      if (!lines.children.length) addLine();
    }
  });

  // Gợi ý mã khi gõ mã SAP hoặc tên vật tư.
  let timer;
  let asked = 0;
  const closeSuggest = () => { asked++; clearTimeout(timer); form.querySelectorAll(".suggest").forEach((b) => b.remove()); };
  function choose(line, m) {
    closeSuggest();
    cell(line, "sap").value = m.code;
    cell(line, "name").value = m.name;
    cell(line, "unit").value = m.unit;
    dirty = true;
    lookup(line);
    cell(line, "qty").focus();
  }
  form.addEventListener("input", (e) => {
    if (!e.target.matches("[data-suggest]")) return;
    closeSuggest();
    const input = e.target;
    const q = input.value.trim();
    if (q.length < 2) return;
    const turn = asked;
    timer = setTimeout(async () => {
      try {
        const r = await fetch("/api/tim-vat-tu?q=" + encodeURIComponent(q), { headers: { "X-Requested-With": "fetch" } });
        const list = await r.json();
        if (!r.ok || turn !== asked || !list.length || document.activeElement !== input) return;
        const line = input.closest("[data-line]");
        const box = Object.assign(document.createElement("div"), { className: "suggest" });
        for (const m of list) {
          const b = Object.assign(document.createElement("button"), { type: "button", tabIndex: -1 });
          b.append(Object.assign(document.createElement("b"), { textContent: m.code }),
            Object.assign(document.createElement("span"), { textContent: m.stock }),
            Object.assign(document.createElement("span"), { className: "nm", textContent: m.name }));
          b.addEventListener("pointerdown", (ev) => ev.preventDefault());
          b.addEventListener("click", () => choose(line, m));
          box.append(b);
        }
        input.parentElement.append(box);
      } catch { /* mất mạng: vẫn gõ tay được */ }
    }, 200);
  });
  form.addEventListener("focusout", (e) => { if (e.target.matches("[data-suggest]")) closeSuggest(); });
  form.addEventListener("keydown", (e) => {
    const box = e.target.matches("[data-suggest]") && e.target.parentElement.querySelector(".suggest");
    if (!box) return;
    const all = [...box.children];
    const at = all.findIndex((b) => b.classList.contains("on"));
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const next = (at + (e.key === "ArrowDown" ? 1 : at < 0 ? 0 : -1) + all.length) % all.length;
      all.forEach((b, i) => b.classList.toggle("on", i === next));
      all[next].scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter" && at >= 0) {
      e.preventDefault();
      all[at].click();
    } else if (e.key === "Escape") closeSuggest();
  });

  // Dán nhiều ô từ Excel: mã, tên, số lượng, đơn vị, ghi chú.
  form.addEventListener("paste", (e) => {
    if (!e.target.matches("[data-sap]")) return;
    const text = e.clipboardData.getData("text/plain").replace(/\r/g, "").replace(/\n+$/, "");
    if (!/[\t\n]/.test(text)) return;
    e.preventDefault();
    dirty = true;
    let line = e.target.closest("[data-line]");
    for (const raw of text.split("\n").filter((t) => t.trim()).slice(0, 60)) {
      const v = raw.split("\t").map((t) => t.trim());
      if (!line) line = addLine();
      ["sap", "name", "qty", "unit", "note"].forEach((n, i) => { if (v[i]) cell(line, n).value = v[i]; });
      lookup(line);
      line = line.nextElementSibling && isEmpty(line.nextElementSibling) ? line.nextElementSibling : null;
    }
  });

  // Nhập từ file Excel theo mẫu: máy chủ đọc file, ở đây chỉ điền vào phiếu.
  const imported = form.querySelector("[data-imported]");
  form.querySelector("[data-excel]").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    e.stopPropagation();
    if (!file) return;
    errors.hidden = true;
    imported.hidden = true;
    const data = new FormData();
    data.append("csrf", form.elements.csrf.value);
    data.append("file", file);
    e.target.value = "";
    try {
      const r = await fetch("/phieu/doc-excel", { method: "POST", body: data, headers: { "X-Requested-With": "fetch" } });
      const j = await r.json();
      if (!r.ok) { showErrors(j.errors); return; }
      const h = j.head;
      ["place", "machine", "purpose", "needed_by"].forEach((n) => { if (h[n]) form.elements[n].value = h[n]; });
      if ("urgent" in h) form.elements.urgent.checked = h.urgent;
      syncHall();
      for (const l of [...lines.children]) if (isEmpty(l)) l.remove();
      for (const it of j.items) {
        const line = addLine();
        for (const n of ["sap", "name", "qty", "unit", "note"]) cell(line, n).value = it[n];
        if (it.sap) lookup(line);
      }
      dirty = true;
      imported.textContent = [`Đã nhập ${j.items.length} dòng từ ${file.name}. Kiểm tra lại rồi bấm gửi.`, ...j.notes].join(" ");
      imported.classList.toggle("warn", j.notes.length > 0);
      imported.hidden = false;
    } catch {
      showErrors(["Không tải được file lên máy chủ. Kiểm tra mạng rồi chọn lại file."]);
    }
  });

  // Enter trong ô nhập không gửi phiếu khi đang điền dở.
  form.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.matches("input:not([type=file])")) e.preventDefault();
  });

  for (const l of lines.children) if (cell(l, "sap").value) lookup(l);

  const hall = form.elements.place;
  const who = form.querySelector("[data-who]");
  const syncHall = () => {
    const names = hall.selectedOptions[0]?.dataset.first;
    who.textContent = names ? `Người duyệt đầu tiên: ${names}.` : "";
  };
  hall.addEventListener("change", syncHall);
  syncHall();

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (send.disabled) return;
    if (busy) { showErrors(["Ảnh đang được xử lý. Đợi vài giây rồi gửi lại."]); return; }
    send.disabled = true;
    errors.hidden = true;
    const data = new FormData(form);
    for (const [key, files] of picked) files.forEach((f) => data.append(`photo_${key}`, f, f.name));
    try {
      const r = await fetch(location.pathname, { method: "POST", body: data, headers: { "X-Requested-With": "fetch" } });
      const j = await r.json();
      if (r.ok) { dirty = false; location.assign(j.url); return; }
      showErrors(j.errors);
      for (const l of lines.children) if ((j.unknown || []).includes(keyOf(l))) l.querySelector("[data-new]").hidden = false;
    } catch {
      showErrors(["Không kết nối được tới máy chủ. Phiếu chưa chắc đã gửi, kiểm tra mạng rồi bấm gửi lại. Bấm lại không tạo phiếu trùng."]);
    }
    send.disabled = false;
  });
  window.addEventListener("beforeunload", (e) => { if (dirty) e.preventDefault(); });
}
