"use strict";
// Chạy trước khi vẽ trang để menu đang thu gọn không bị nháy.
try { if (localStorage.getItem("menu") === "gon") document.documentElement.classList.add("mini"); } catch { /* trình duyệt chặn lưu */ }
document.addEventListener("DOMContentLoaded", () => {
  const root = document.documentElement;
  const fold = document.querySelector("[data-fold]");
  const open = document.querySelector("[data-menu]");
  if (!fold) return;
  const name = () => fold.setAttribute("aria-label", root.classList.contains("mini") ? "Mở rộng menu" : "Thu gọn menu");
  name();
  fold.addEventListener("click", () => {
    root.classList.toggle("mini");
    name();
    try { localStorage.setItem("menu", root.classList.contains("mini") ? "gon" : ""); } catch { /* không lưu được thì thôi */ }
  });
  const show = (on) => { root.classList.toggle("menu-open", on); open.setAttribute("aria-expanded", String(on)); };
  open.addEventListener("click", () => show(!root.classList.contains("menu-open")));
  document.querySelector("[data-menu-close]").addEventListener("click", () => show(false));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") show(false); });
});
