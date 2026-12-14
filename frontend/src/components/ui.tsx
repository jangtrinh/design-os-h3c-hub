import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown, Minus, Plus, X } from 'lucide-react'

export type StatusKind = 'ok' | 'warn' | 'err' | 'info' | 'idle'

const DOT_COLOR_CLASS: Record<StatusKind, string> = {
  ok: 'bg-[var(--colors-success)]',
  warn: 'bg-[var(--colors-warning)]',
  err: 'bg-[var(--colors-destructive)]',
  info: 'bg-[var(--colors-info)]',
  idle: 'bg-[var(--colors-muted-foreground)]',
}

const EMOJI_STRIP_RE = new RegExp('[\\u{1F300}-\\u{1FAFF}\\u{2600}-\\u{27BF}\\uFE0F]', 'gu')

export function cleanPrintText(raw: string): string {
  return raw
    .replace(EMOJI_STRIP_RE, '')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/\*/g, '')
    .replace(/`/g, '')
    .replace(/\s+/g, ' ')
    .trim()
}

export function stripStatusEmoji(raw: string): { kind: StatusKind; label: string } {
  const cleaned = cleanPrintText(raw)
  const lower = cleaned.toLowerCase()
  if (raw.includes('\u2705') || lower.includes('đã in') || lower.includes('pass') || lower.includes('ok')) {
    return { kind: 'ok', label: cleaned || 'Completed' }
  }
  if (raw.includes('\u274c') || lower.includes('fail') || lower.includes('lỗi') || lower.includes('hỏng')) {
    return { kind: 'err', label: cleaned || 'Failed' }
  }
  if (raw.includes('\u26a0') || lower.includes('warn') || lower.includes('partial')) {
    return { kind: 'warn', label: cleaned || 'Warning' }
  }
  return { kind: 'idle', label: cleaned || 'Pending' }
}

export function SwatchDot({ color }: { color: string | null | undefined }) {
  const fill = color || '#e6e4e0'
  return (
    <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true" className="shrink-0">
      <circle cx="5" cy="5" r="4.25" fill={fill} stroke="#d4d4d8" strokeWidth="1" />
    </svg>
  )
}

export function StatusDot({
  kind,
  label,
  className = '',
}: {
  kind: StatusKind
  label?: string
  className?: string
}) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 text-xs font-medium text-[var(--colors-muted-foreground)] ${className}`}
    >
      <span className={`size-1.5 shrink-0 rounded-full ${DOT_COLOR_CLASS[kind]}`} aria-hidden="true" />
      {label !== undefined && <span className="text-[var(--colors-bg-foreground)]">{label}</span>}
    </span>
  )
}

export function SegmentedControl<T extends string | number>({
  ariaLabel,
  options,
  value,
  onChange,
  className = '',
}: {
  ariaLabel: string
  options: Array<{ value: T; label: string; disabled?: boolean }>
  value: T
  onChange: (value: T) => void
  className?: string
}) {
  return (
    <div
      role="group"
      aria-label={ariaLabel}
      className={`inline-flex items-center rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-surface)] p-1 ${className}`}
    >
      {options.map((opt) => {
        const active = opt.value === value
        return (
          <button
            key={String(opt.value)}
            type="button"
            disabled={opt.disabled}
            aria-pressed={active}
            onClick={() => onChange(opt.value)}
            className={`tnum inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-[var(--radius-radius-sm)] px-3 text-xs font-medium transition-[background-color,color,opacity] duration-100 disabled:cursor-not-allowed disabled:opacity-45 lg:min-h-[30px] lg:min-w-[36px] ${
              active
                ? 'bg-[var(--colors-bg)] text-[var(--colors-bg-foreground)]'
                : 'text-[var(--colors-muted-foreground)] hover:text-[var(--colors-bg-foreground)]'
            }`}
          >
            {opt.label}
          </button>
        )
      })}
    </div>
  )
}

export function DsSelect<T extends string | number>({
  label,
  value,
  options,
  onChange,
  className = '',
  hideLabel = false,
}: {
  label: string
  value: T
  options: Array<{ value: T; label: string }>
  onChange: (value: T) => void
  className?: string
  hideLabel?: boolean
}) {
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const labelId = useId()
  const listId = useId()

  const selected = options.find((o) => o.value === value) ?? options[0]

  useEffect(() => {
    if (!open) return
    const onPointerDown = (ev: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(ev.target as Node)) {
        setOpen(false)
      }
    }
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') {
        setOpen(false)
        triggerRef.current?.focus()
      }
    }
    window.addEventListener('mousedown', onPointerDown)
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('mousedown', onPointerDown)
      window.removeEventListener('keydown', onKey)
    }
  }, [open])

  const stepSelection = (dir: 1 | -1) => {
    if (!options.length) return
    const idx = Math.max(
      0,
      options.findIndex((o) => o.value === value),
    )
    const next = options[(idx + dir + options.length) % options.length]
    if (next) onChange(next.value)
  }

  return (
    <div ref={rootRef} className={`relative ${className}`}>
      <span
        id={labelId}
        className={hideLabel ? 'sr-only' : 'mb-1 block text-xs font-medium text-[var(--colors-muted-foreground)]'}
      >
        {label}
      </span>
      <button
        ref={triggerRef}
        type="button"
        aria-labelledby={labelId}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={listId}
        onClick={() => setOpen((prev) => !prev)}
        onKeyDown={(ev) => {
          if (ev.key === 'ArrowDown') {
            ev.preventDefault()
            if (!open) setOpen(true)
            else stepSelection(1)
          } else if (ev.key === 'ArrowUp') {
            ev.preventDefault()
            if (!open) setOpen(true)
            else stepSelection(-1)
          }
        }}
        className="flex min-h-[44px] w-full items-center justify-between gap-2 rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-3 py-1.5 text-left text-sm text-[var(--colors-bg-foreground)] transition-[border-color,background-color] duration-100 hover:border-[var(--colors-border-strong)] lg:min-h-[36px]"
      >
        <span className="min-w-0 flex-1 break-words">{selected?.label ?? 'Select'}</span>
        <ChevronDown
          className={`size-4 shrink-0 text-[var(--colors-muted-foreground)] transition-transform duration-100 ${open ? 'rotate-180' : ''}`}
        />
      </button>

      {open && (
        <ul
          id={listId}
          role="listbox"
          aria-labelledby={labelId}
          className="shadow-ring-border absolute right-0 left-0 z-50 mt-1.5 max-h-60 overflow-auto rounded-[var(--radius-radius-lg)] bg-[var(--colors-popover)] p-2"
        >
          {options.map((opt) => {
            const isSel = opt.value === value
            return (
              <li key={String(opt.value)} role="option" aria-selected={isSel}>
                <button
                  type="button"
                  onClick={() => {
                    onChange(opt.value)
                    setOpen(false)
                    triggerRef.current?.focus()
                  }}
                  className={`flex min-h-[44px] w-full items-center justify-between gap-2 rounded-[var(--radius-radius-sm)] px-3 py-1.5 text-left text-xs transition-[background-color,color] duration-100 lg:min-h-[32px] ${
                    isSel
                      ? 'bg-[var(--colors-surface-active)] font-medium text-[var(--colors-bg-foreground)]'
                      : 'text-[var(--colors-bg-foreground)] hover:bg-[var(--colors-surface-hover)]'
                  }`}
                >
                  <span className="min-w-0 flex-1 break-words">{opt.label}</span>
                  {isSel && <Check className="size-3.5 shrink-0 text-[var(--colors-primary)]" />}
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

export function DsStepper({
  label,
  value,
  min,
  max,
  step = 1,
  unit,
  onChange,
}: {
  label: string
  value: number
  min: number
  max: number
  step?: number
  unit?: string
  onChange: (value: number) => void
}) {
  const inputId = useId()
  const clamp = (n: number) => Math.max(min, Math.min(max, Math.round(n)))

  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={inputId} className="text-xs font-medium text-[var(--colors-muted-foreground)]">
        {label}
      </label>
      <div className="inline-flex min-h-[44px] items-center rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-1 lg:min-h-[36px]">
        <button
          type="button"
          aria-label={`Decrease ${label}`}
          onClick={() => onChange(clamp(value - step))}
          disabled={value <= min}
          className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-[var(--radius-radius-sm)] text-[var(--colors-muted-foreground)] transition-[background-color,color] duration-100 hover:bg-[var(--colors-surface-hover)] hover:text-[var(--colors-bg-foreground)] disabled:opacity-40 lg:min-h-[32px] lg:min-w-[32px]"
        >
          <Minus className="size-3.5" />
        </button>
        <input
          id={inputId}
          type="text"
          inputMode="numeric"
          autoComplete="off"
          value={String(value)}
          onChange={(e) => {
            const parsed = Number(e.target.value.replace(/[^0-9.-]/g, ''))
            if (!Number.isNaN(parsed)) onChange(parsed)
          }}
          onBlur={() => onChange(clamp(value))}
          className="tnum min-h-[44px] w-14 bg-transparent text-center text-base font-medium text-[var(--colors-bg-foreground)] focus:outline-none lg:min-h-[32px] lg:text-sm"
        />
        {unit && <span className="pr-1 text-xs text-[var(--colors-muted-foreground)]">{unit}</span>}
        <button
          type="button"
          aria-label={`Increase ${label}`}
          onClick={() => onChange(clamp(value + step))}
          disabled={value >= max}
          className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-[var(--radius-radius-sm)] text-[var(--colors-muted-foreground)] transition-[background-color,color] duration-100 hover:bg-[var(--colors-surface-hover)] hover:text-[var(--colors-bg-foreground)] disabled:opacity-40 lg:min-h-[32px] lg:min-w-[32px]"
        >
          <Plus className="size-3.5" />
        </button>
      </div>
    </div>
  )
}

export function DsDialog({
  open,
  title,
  onClose,
  maxWidthClass = 'max-w-lg',
  children,
}: {
  open: boolean
  title: string
  onClose: () => void
  maxWidthClass?: string
  children: ReactNode
}) {
  const titleId = useId()
  const panelRef = useRef<HTMLDivElement>(null)
  const prevFocusRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    if (!open) return
    prevFocusRef.current = document.activeElement as HTMLElement | null
    const rootApp = document.getElementById('app-shell-root')
    if (rootApp) rootApp.setAttribute('inert', '')

    const timer = window.setTimeout(() => {
      const focusable = panelRef.current?.querySelector<HTMLElement>(
        'button, [href], input:not([type=hidden]), textarea, [tabindex]:not([tabindex="-1"])',
      )
      focusable?.focus()
    }, 10)

    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') {
        ev.preventDefault()
        onClose()
      }
      if (ev.key === 'Tab' && panelRef.current) {
        const list = [
          ...panelRef.current.querySelectorAll<HTMLElement>(
            'button:not([disabled]), [href], input:not([disabled]):not([type=hidden]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
          ),
        ]
        if (!list.length) return
        const first = list[0]
        const last = list[list.length - 1]
        if (ev.shiftKey && document.activeElement === first) {
          ev.preventDefault()
          last.focus()
        } else if (!ev.shiftKey && document.activeElement === last) {
          ev.preventDefault()
          first.focus()
        }
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => {
      window.clearTimeout(timer)
      window.removeEventListener('keydown', onKeyDown)
      if (rootApp) rootApp.removeAttribute('inert')
      prevFocusRef.current?.focus()
    }
  }, [open, onClose])

  if (!open) return null

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#18181b]/35 p-4 backdrop-blur-[1px]"
      onMouseDown={(ev) => {
        if (ev.target === ev.currentTarget) onClose()
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className={`shadow-ring-border w-full ${maxWidthClass} max-h-[90dvh] overflow-auto rounded-[var(--radius-radius-xl)] bg-[var(--colors-popover)] p-6 text-[var(--colors-popover-foreground)]`}
      >
        <div className="mb-4 flex items-center justify-between gap-3">
          <h2 id={titleId} className="text-base font-semibold text-[var(--colors-bg-foreground)]">
            {title}
          </h2>
          <button
            type="button"
            aria-label={`Close ${title}`}
            onClick={onClose}
            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-[var(--radius-radius-md)] text-[var(--colors-muted-foreground)] transition-[background-color,color] duration-100 hover:bg-[var(--colors-surface-hover)] hover:text-[var(--colors-bg-foreground)] lg:min-h-[32px] lg:min-w-[32px]"
          >
            <X className="size-4" />
          </button>
        </div>
        {children}
      </div>
    </div>,
    document.body,
  )
}
