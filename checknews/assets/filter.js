// 分野の絞り込み。選択はブラウザに保存し、別の日のページにも引き継ぐ。
const KEY = "checknews-category";
const filters = document.querySelector(".filters");

if (filters) {
  const buttons = [...filters.querySelectorAll("button")];
  const sections = document.querySelectorAll("section[data-category]");

  const apply = (category) => {
    if (!buttons.some((b) => b.dataset.category === category)) category = "all";
    for (const b of buttons) b.setAttribute("aria-pressed", String(b.dataset.category === category));
    for (const s of sections) s.hidden = category !== "all" && s.dataset.category !== category;
  };

  let saved = "all";
  try { saved = localStorage.getItem(KEY) ?? "all"; } catch {}
  filters.hidden = false;
  apply(saved);

  filters.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    apply(button.dataset.category);
    try { localStorage.setItem(KEY, button.dataset.category); } catch {}
  });
}
