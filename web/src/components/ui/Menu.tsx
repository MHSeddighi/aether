import React, { useEffect, useRef } from 'react';
import { Check } from 'lucide-react';

/**
 * A Material 3 menu item.
 *
 * `description` renders the two-line form — a title and its supporting text —
 * used when the choice carries meaning the label alone cannot hold. `supporting`
 * stays a trailing meta word ("Coming soon"), never a second line.
 */
export const MenuItem: React.FC<{
  label: string;
  /** Optional so an entry can advertise a capability that does not exist yet. */
  onClick?: () => void;
  icon?: React.ReactNode;
  selected?: boolean;
  /** Inert entries advertise future capability instead of pretending to work today. */
  disabled?: boolean;
  supporting?: string;
  description?: string;
  testId?: string;
}> = ({ label, onClick, icon, selected, disabled, supporting, description, testId }) => (
  <div
    role="menuitem"
    aria-disabled={disabled || undefined}
    aria-current={selected || undefined}
    tabIndex={-1}
    data-testid={testId}
    onClick={() => !disabled && onClick?.()}
    className={`flex min-h-8 cursor-pointer items-center gap-2.5 px-3 py-1.5 select-none ${
      disabled
        ? 'cursor-default text-[var(--md-sys-color-on-surface-variant)] opacity-60'
        : 'text-[var(--md-sys-color-on-surface)] hover:bg-[var(--md-sys-color-state-hover)] active:bg-[var(--md-sys-color-state-pressed)]'
    } ${description ? 'min-h-12' : ''}`}
  >
    {selected ? (
      <Check size={14} className="shrink-0 self-start mt-2 text-[var(--md-sys-color-primary)]" />
    ) : icon ? (
      <span
        className={`flex w-3.5 shrink-0 justify-center text-[var(--md-sys-color-on-surface-variant)] ${
          description ? 'mt-2 self-start' : ''
        }`}
      >
        {icon}
      </span>
    ) : (
      <span className="w-3.5 shrink-0" />
    )}
    {description ? (
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="truncate text-[length:var(--md-sys-typescale-label-md)] font-medium">{label}</span>
        <span className="mt-0.5 line-clamp-2 text-[length:var(--md-sys-typescale-body-sm)] leading-4 text-[var(--md-sys-color-on-surface-variant)]">
          {description}
        </span>
      </span>
    ) : (
      <span className="flex-1 truncate text-[13px] leading-5">{label}</span>
    )}
    {supporting && (
      <span className="shrink-0 self-center rounded-full bg-[var(--md-sys-color-surface-container-high)] px-2 py-0.5 text-[10px] font-medium tracking-wide text-[var(--md-sys-color-on-surface-variant)]">
        {supporting}
      </span>
    )}
  </div>
);

/**
 * A Material 3 menu anchored to its trigger.
 *
 * `placement` points the panel at the content it acts on: menus hanging off a
 * bottom-anchored composer open *above* it, so nothing ever scrolls the page to
 * reach an item. Escape closes it, and roving focus lands on the first item on
 * open without scrolling — a menu the keyboard cannot reach is not a menu, and a
 * menu that yanks the viewport is not either.
 */
export const Menu: React.FC<{
  open: boolean;
  anchorRef: React.RefObject<HTMLElement | null>;
  onClose: () => void;
  children: React.ReactNode;
  label: string;
  align?: 'start' | 'end';
  width?: number;
  placement?: 'above' | 'below';
}> = ({ open, anchorRef, onClose, children, label, align = 'start', width = 200, placement = 'below' }) => {
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        onClose();
        return;
      }
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
      const items = Array.from(
        menuRef.current?.querySelectorAll<HTMLElement>('[role=menuitem]:not([aria-disabled=true])') ?? []
      );
      if (items.length === 0) return;
      e.preventDefault();
      const at = items.indexOf(document.activeElement as HTMLElement);
      const next = e.key === 'ArrowDown' ? at + 1 : at - 1;
      items[(next + items.length) % items.length].focus({ preventScroll: true });
    };

    const onPointerDown = (e: MouseEvent) => {
      if (anchorRef.current?.contains(e.target as Node)) return;
      if (menuRef.current?.contains(e.target as Node)) return;
      onClose();
    };

    document.addEventListener('keydown', onKeyDown, true);
    document.addEventListener('mousedown', onPointerDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown, true);
      document.removeEventListener('mousedown', onPointerDown);
    };
  }, [open, onClose, anchorRef]);

  useEffect(() => {
    if (!open) return;
    menuRef.current
      ?.querySelector<HTMLElement>('[role=menuitem]:not([aria-disabled=true])')
      ?.focus({ preventScroll: true });
  }, [open]);

  if (!open) return null;

  return (
    <div
      ref={menuRef}
      role="menu"
      aria-label={label}
      style={{ width }}
      className={`absolute z-50 overflow-hidden rounded-[var(--md-shape-corner-sm)] border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-low)] py-1 shadow-[0_2px_8px_rgba(0,0,0,0.14)] ${
        placement === 'above' ? 'bottom-full mb-1.5' : 'top-full mt-1.5'
      } ${align === 'end' ? 'end-0' : 'start-0'}`}
    >
      {children}
    </div>
  );
};
