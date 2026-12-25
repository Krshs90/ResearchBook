// Hộp thoại và menu có thể được vẽ ở những portal khác nhau trên document.body.
// Chỉ lớp mở sau cùng xử lý Escape. Gỡ lớp theo phần tử khi đóng hoặc unmount.
type Layer = { root: HTMLElement; owner: HTMLElement | null };
const layers: Layer[] = [];

export function registerLayer(root: HTMLElement, owner: HTMLElement | null = null) {
  const layer = { root, owner };
  layers.push(layer);
  return () => {
    const index = layers.indexOf(layer);
    if (index >= 0) layers.splice(index, 1);
  };
}

export function isTopLayer(root: HTMLElement) {
  return layers.at(-1)?.root === root;
}

export function visibleControls(root: HTMLElement, selector: string) {
  return Array.from(root.querySelectorAll<HTMLElement>(selector)).filter(
    (el) =>
      !el.matches(":disabled") &&
      !el.closest('[hidden], [inert], [aria-hidden="true"]') &&
      el.getClientRects().length > 0 &&
      getComputedStyle(el).visibility !== "hidden",
  );
}

const TAB_STOPS = 'a[href], button, input, select, textarea, [contenteditable="true"], [tabindex]';

export function watchDialog(root: HTMLElement, close: () => void, initial?: HTMLElement | null) {
  const prev = document.activeElement;
  const unregister = registerLayer(root);
  const onKey = (event: KeyboardEvent) => {
    if (event.isComposing || event.defaultPrevented) return;
    const top = layers.at(-1);
    if (event.key === "Escape" && top?.root === root) {
      event.preventDefault();
      event.stopImmediatePropagation();
      close();
      return;
    }
    if (event.key !== "Tab" || (top?.root !== root && top?.owner !== root)) return;
    // Menu và hộp thoại con nằm ngoài cây DOM của hộp thoại mẹ.
    const controls = [root, ...layers.filter((layer) => layer.owner === root).map((layer) => layer.root)]
      .flatMap((part) => visibleControls(part, TAB_STOPS))
      .filter((el) => el.tabIndex >= 0);
    const index = controls.findIndex((el) => el === document.activeElement);
    const next = index < 0 ? undefined : controls[index + (event.shiftKey ? -1 : 1)];
    if (top.root === root && next) return;
    event.preventDefault();
    (next ?? (event.shiftKey ? controls.at(-1) : controls[0]) ?? root).focus();
  };
  document.addEventListener("keydown", onKey);
  if (initial) initial.focus();
  else if (!root.contains(prev)) root.focus();
  return () => {
    document.removeEventListener("keydown", onKey);
    const restore = isTopLayer(root);
    unregister();
    if (restore && prev instanceof HTMLElement && prev.isConnected) prev.focus();
  };
}

/** Menu quay vòng bằng phím mũi tên. Bỏ qua các phím của ô nhập và phím tắt khác. */
export function menuIndex(key: string, index: number, count: number): number | null {
  if (index < 0 || index >= count) return null;
  switch (key) {
    case "Home": return 0;
    case "End": return count - 1;
    case "ArrowDown": return (index + 1) % count;
    case "ArrowUp": return (index + count - 1) % count;
    default: return null;
  }
}
