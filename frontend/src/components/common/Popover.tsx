import { cloneElement, isValidElement, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { isTopLayer, menuIndex, registerLayer, visibleControls } from "./keyboard";

interface Props {
  trigger: (open: boolean, toggle: () => void) => ReactNode;
  children: (close: () => void) => ReactNode;
  align?: "left" | "right";
  side?: "top" | "bottom";
  /** "menu" cho danh sách lựa chọn, "dialog" cho bảng điều khiển (vd. thanh kéo). */
  role?: "menu" | "dialog";
  /** Menu rộng bằng nút mở (nút trải hết bề ngang như ở Studio). */
  matchWidth?: boolean;
  className?: string;
  triggerClassName?: string;
}

const EDGE = 10;
const OFFSET = 6;
const MENU_ITEM_SELECTOR = '[role="menuitem"], [role="menuitemcheckbox"], [role="menuitemradio"]';

function menuItems(menu: HTMLElement | null) {
  return menu ? visibleControls(menu, MENU_ITEM_SELECTOR).filter((item) => item.getAttribute("aria-disabled") !== "true") : [];
}

/**
 * Menu nổi vẽ qua Portal trên document.body:
 * - Không bao giờ bị cắt (clip) hay sinh thanh cuộn ngang bởi overflow-hidden của cột bên.
 * - Tự căn lề trong khung nhìn và tự lật lên/xuống nếu thiếu chỗ.
 */
export function Popover({
  trigger,
  children,
  align = "left",
  side = "top",
  role = "menu",
  matchWidth = false,
  className = "",
  triggerClassName = "",
}: Props) {
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const layerId = useId();
  const initialItemRef = useRef<"first" | "last">("first");
  const [pos, setPos] = useState<{ left: number; top: number; maxH: number; width?: number } | null>(null);

  const triggerButton = () => triggerRef.current?.querySelector<HTMLElement>("button, [href], [tabindex]");
  const close = () => {
    if (menuRef.current?.contains(document.activeElement)) triggerButton()?.focus();
    setOpen(false);
  };

  useEffect(() => {
    const panel = menuRef.current;
    if (!open || !panel) return;
    const owner = triggerRef.current?.closest<HTMLElement>('[aria-modal="true"]') ?? null;
    const unregister = registerLayer(panel, owner);
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (!triggerRef.current?.contains(target) && !panel.contains(target)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.isComposing || !isTopLayer(panel)) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      triggerButton()?.focus();
      setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey, true);
      unregister();
    };
  }, [open]);

  useLayoutEffect(() => {
    if (!open || role !== "menu" || menuRef.current?.contains(document.activeElement)) return;
    // Khi thay nội dung (ví dụ mở danh sách thư mục), nút đang có focus có thể đã bị gỡ.
    const items = menuItems(menuRef.current);
    (initialItemRef.current === "last" ? items.at(-1) : items[0])?.focus();
    initialItemRef.current = "first";
  }, [open, role, children]);

  useLayoutEffect(() => {
    if (!open) {
      setPos(null);
      return;
    }
    const place = () => {
      const anchor = triggerRef.current;
      const menu = menuRef.current;
      if (!anchor || !menu) return;
      const a = anchor.getBoundingClientRect();
      const width = matchWidth ? Math.min(Math.max(a.width, 272), window.innerWidth - 2 * EDGE) : undefined;
      const mw = width ?? menu.offsetWidth;
      const mh = menu.scrollHeight;

      const rawLeft = align === "right" ? a.right - mw : a.left;
      const left = Math.min(Math.max(EDGE, rawLeft), Math.max(EDGE, window.innerWidth - mw - EDGE));

      const spaceAbove = a.top - EDGE - OFFSET;
      const spaceBelow = window.innerHeight - a.bottom - EDGE - OFFSET;
      const openUp =
        side === "top"
          ? spaceAbove >= Math.min(mh, 200) || spaceAbove >= spaceBelow
          : spaceBelow < Math.min(mh, 200) && spaceAbove > spaceBelow;

      const maxH = Math.max(140, Math.min(420, openUp ? spaceAbove : spaceBelow));
      const actualH = Math.min(mh, maxH);
      const top = openUp ? Math.max(EDGE, a.top - OFFSET - actualH) : a.bottom + OFFSET;

      setPos({ left, top, maxH, width });
    };

    place();
    const onScroll = (e: Event) => {
      if (menuRef.current && e.target instanceof Node && menuRef.current.contains(e.target)) return;
      place();
    };
    // Nội dung đổi kích thước (vd. mở danh sách model từ nhà cung cấp) thì căn lại vị trí.
    const ro = new ResizeObserver(() => place());
    if (menuRef.current) ro.observe(menuRef.current);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", onScroll, true);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", onScroll, true);
    };
  }, [open, align, side, matchWidth]);

  const renderedTrigger = trigger(open, () => setOpen((v) => !v));
  const triggerWithControls = isValidElement<{
    "aria-controls"?: string;
    "aria-expanded"?: boolean;
    "aria-haspopup"?: "menu" | "dialog" | "listbox" | boolean;
  }>(renderedTrigger)
    ? cloneElement(renderedTrigger, {
        "aria-controls": open ? layerId : undefined,
        "aria-expanded": open,
        "aria-haspopup": renderedTrigger.props["aria-haspopup"] ?? role,
      })
    : renderedTrigger;

  return (
    <div
      ref={triggerRef}
      className={`relative ${triggerClassName}`}
      onKeyDown={(e) => {
        if (role !== "menu" || open || e.nativeEvent.isComposing) return;
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          initialItemRef.current = e.key === "ArrowUp" ? "last" : "first";
          triggerButton()?.click();
        }
      }}
    >
      {triggerWithControls}
      {open &&
        createPortal(
          <div
            ref={menuRef}
            id={layerId}
            role={role}
            tabIndex={role === "menu" ? -1 : undefined}
            style={{
              left: pos?.left ?? -9999,
              top: pos?.top ?? -9999,
              width: pos?.width,
              maxHeight: pos?.maxH ? `${pos.maxH}px` : "min(70vh, 26rem)",
            }}
            className={`rb-float rb-pop fixed z-[65] overflow-y-auto overflow-x-hidden rounded-2xl border border-line-strong/70 bg-raised p-1.5 text-sm ${className}`}
            onKeyDown={(e) => {
              if (role !== "menu" || e.nativeEvent.isComposing) return;
              const items = menuItems(menuRef.current);
              const item = e.target instanceof HTMLElement ? e.target : null;
              const index = item ? items.indexOf(item) : -1;
              if (index < 0 || !items.length) return;
              if (e.key === "Tab") {
                close();
                return;
              }
              const next = menuIndex(e.key, index, items.length);
              if (next === null) return;
              e.preventDefault();
              items[next].focus();
            }}
            onBlurCapture={(e) => {
              const next = e.relatedTarget as Node | null;
              if (role === "menu" && next && !menuRef.current?.contains(next) && !triggerRef.current?.contains(next)) setOpen(false);
            }}
          >
            {children(close)}
          </div>,
          document.body,
        )}
    </div>
  );
}
