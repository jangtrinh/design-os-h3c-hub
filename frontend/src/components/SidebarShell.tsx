import { useState, type ReactNode } from 'react'
import {
  Activity,
  Film,
  History,
  Layers,
  Menu,
  PanelRightClose,
  PanelRightOpen,
  Plus,
  RefreshCw,
  Sliders,
} from 'lucide-react'
import type { PrinterSnapshot } from '../types'
import { OnboardingView } from './OnboardingView'
import { DsDialog, StatusDot, type StatusKind } from './ui'

export type TabKey = 'overview' | 'controls' | 'queue' | 'media' | 'history'

interface SidebarShellProps {
  tab: TabKey
  onSelectTab: (tab: TabKey) => void
  printers: PrinterSnapshot[]
  selectedId: string
  onSelectPrinter: (id: string) => void
  wsConnected: boolean
  onRefresh: () => Promise<void>
  onNotify: (kind: 'ok' | 'warn' | 'err', msg: string) => void
  onAddedPrinter: (printer: PrinterSnapshot) => void
  unlockOpen: boolean
  onSetUnlockOpen: (open: boolean) => void
  children: ReactNode
}

export function SidebarShell({
  tab,
  onSelectTab,
  printers,
  selectedId,
  onSelectPrinter,
  wsConnected,
  onRefresh,
  onNotify,
  onAddedPrinter,
  unlockOpen,
  onSetUnlockOpen,
  children,
}: SidebarShellProps) {
  const active = printers.find((p) => p.id === selectedId) ?? printers[0]
  const [collapsed, setCollapsed] = useState(false)
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
  const [addOpen, setAddOpen] = useState(false)
  const [refreshing, setRefreshing] = useState(false)

  const navItems: Array<{ key: TabKey; label: string; icon: typeof Activity; alertDot?: boolean }> = [
    { key: 'overview', label: 'Overview', icon: Activity },
    { key: 'controls', label: 'Controls', icon: Sliders },
    { key: 'queue', label: 'Queue', icon: Layers },
    { key: 'media', label: 'Media', icon: Film },
    {
      key: 'history',
      label: 'History',
      icon: History,
      alertDot: Boolean(active && active.hms.length > 0),
    },
  ]

  const modeMeta: { kind: StatusKind; label: string } = !active
    ? { kind: 'idle', label: 'Offline' }
    : active.control_mode === 'unlocked_lan_dev'
      ? { kind: 'ok', label: 'LAN Dev' }
      : active.control_mode === 'read_only_cloud'
        ? { kind: 'warn', label: 'Cloud Read-Only' }
        : { kind: 'idle', label: 'Offline' }

  const handleRefresh = async () => {
    setRefreshing(true)
    try {
      await onRefresh()
      onNotify('ok', 'Requested fresh printer telemetry.')
    } catch (e) {
      onNotify('err', e instanceof Error ? e.message : 'Refresh failed')
    } finally {
      setRefreshing(false)
    }
  }

  const renderSidebarBody = (isCompactRail: boolean, inMobileDrawer: boolean) => (
    <div className="flex h-full flex-col justify-between">
      <div className="space-y-6">
        {!inMobileDrawer && (
          <div className={`flex items-center ${isCompactRail ? 'justify-center' : 'justify-between'}`}>
            {!isCompactRail && (
              <span className="font-[family-name:var(--typography-font-family-display)] text-[length:var(--typography-font-size-heading)] font-semibold tracking-tight text-[var(--colors-bg-foreground)]">
                Bambu Hub
              </span>
            )}
            <button
              type="button"
              aria-label={isCompactRail ? 'Expand navigation sidebar' : 'Collapse navigation sidebar'}
              onClick={() => setCollapsed((v) => !v)}
              className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-[var(--radius-radius-md)] text-[var(--colors-muted-foreground)] transition-[background-color,color] duration-100 hover:bg-[var(--colors-surface-hover)] hover:text-[var(--colors-bg-foreground)] lg:min-h-[32px] lg:min-w-[32px]"
            >
              {isCompactRail ? <PanelRightOpen className="size-4" /> : <PanelRightClose className="size-4" />}
            </button>
          </div>
        )}

        <nav aria-label="Primary navigation" className="space-y-1">
          {navItems.map(({ key, label, icon: Icon, alertDot }) => {
            const isActive = tab === key
            return (
              <button
                key={key}
                type="button"
                aria-label={isCompactRail ? label : undefined}
                aria-current={isActive ? 'page' : undefined}
                onClick={() => {
                  onSelectTab(key)
                  if (inMobileDrawer) setMobileMenuOpen(false)
                }}
                className={`flex min-h-[44px] w-full items-center rounded-[var(--radius-radius-md)] text-sm transition-[background-color,color] duration-100 lg:min-h-[36px] ${
                  isCompactRail ? 'justify-center px-2' : 'justify-between px-3.5'
                } ${
                  isActive
                    ? 'bg-[var(--colors-surface-active)] font-medium text-[var(--colors-bg-foreground)]'
                    : 'text-[var(--colors-muted-foreground)] hover:bg-[var(--colors-surface-hover)] hover:text-[var(--colors-bg-foreground)]'
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="size-4 shrink-0" strokeWidth={1.75} />
                  {!isCompactRail && <span>{label}</span>}
                </span>
                {!isCompactRail && alertDot && (
                  <span className="size-1.5 shrink-0 rounded-full bg-[var(--colors-primary)]" aria-label="Active HMS alerts" />
                )}
              </button>
            )
          })}
        </nav>

        {!isCompactRail && (
          <div className="space-y-2 border-t border-[var(--colors-border-subtle)] pt-4">
            <div className="px-3.5 text-xs font-medium text-[var(--colors-muted-foreground)]">Printers</div>
            <div className="space-y-1">
              {printers.map((p) => {
                const isSel = p.id === active?.id
                return (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => {
                      onSelectPrinter(p.id)
                      if (inMobileDrawer) setMobileMenuOpen(false)
                    }}
                    className={`flex min-h-[44px] w-full items-center justify-between gap-2 rounded-[var(--radius-radius-md)] px-3.5 text-left text-xs transition-[background-color,color] duration-100 lg:min-h-[34px] ${
                      isSel
                        ? 'bg-[var(--colors-surface)] font-medium text-[var(--colors-bg-foreground)]'
                        : 'text-[var(--colors-muted-foreground)] hover:bg-[var(--colors-surface-hover)] hover:text-[var(--colors-bg-foreground)]'
                    }`}
                  >
                    <span className="flex min-w-0 items-center gap-2">
                      <span
                        className={`size-1.5 shrink-0 rounded-full ${
                          p.online ? 'bg-[var(--colors-success)]' : 'bg-[var(--colors-destructive)]'
                        }`}
                        aria-hidden="true"
                      />
                      <span className="break-words">{p.name}</span>
                    </span>
                    {p.wifi_signal && (
                      <span className="tnum shrink-0 text-xs text-[var(--colors-muted-foreground)]">
                        {p.wifi_signal}
                      </span>
                    )}
                  </button>
                )
              })}
              <button
                type="button"
                onClick={() => {
                  setMobileMenuOpen(false)
                  setAddOpen(true)
                }}
                className="flex min-h-[44px] w-full items-center gap-2 rounded-[var(--radius-radius-md)] px-3.5 text-xs font-medium text-[var(--colors-muted-foreground)] transition-[background-color,color] duration-100 hover:bg-[var(--colors-surface-hover)] hover:text-[var(--colors-bg-foreground)] lg:min-h-[34px]"
              >
                <Plus className="size-3.5 shrink-0" />
                <span>Add printer</span>
              </button>
            </div>
          </div>
        )}
      </div>

      <div className={`space-y-2 border-t border-[var(--colors-border)] pt-4 ${isCompactRail ? 'flex flex-col items-center' : ''}`}>
        {!isCompactRail && (
          <button
            type="button"
            onClick={() => {
              setMobileMenuOpen(false)
              onSetUnlockOpen(true)
            }}
            className="flex min-h-[44px] w-full items-center justify-between rounded-[var(--radius-radius-md)] px-3.5 text-xs transition-[background-color] duration-100 hover:bg-[var(--colors-surface-hover)] lg:min-h-[34px]"
          >
            <StatusDot kind={modeMeta.kind} label={modeMeta.label} />
          </button>
        )}

        <div className={`flex items-center ${isCompactRail ? 'justify-center' : 'justify-between px-3.5'}`}>
          {!isCompactRail && (
            <StatusDot kind={wsConnected ? 'ok' : 'err'} label={wsConnected ? 'Live' : 'Offline'} />
          )}
          <button
            type="button"
            aria-label="Refresh telemetry"
            disabled={refreshing}
            onClick={handleRefresh}
            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-[var(--radius-radius-md)] text-[var(--colors-muted-foreground)] transition-[background-color,color] duration-100 hover:bg-[var(--colors-surface-hover)] hover:text-[var(--colors-bg-foreground)] disabled:opacity-45 lg:min-h-[32px] lg:min-w-[32px]"
          >
            <RefreshCw className={`size-3.5 ${refreshing ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>
    </div>
  )

  return (
    <div
      id="app-shell-root"
      className="flex min-h-dvh flex-col bg-[var(--colors-canvas)] text-[var(--colors-bg-foreground)] lg:flex-row"
    >
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-[var(--radius-radius-md)] focus:bg-[var(--colors-bg)] focus:px-3.5 focus:py-2 focus:text-sm focus:font-medium focus:text-[var(--colors-bg-foreground)]"
      >
        Skip to content
      </a>

      {/* Mobile / Tablet Compact Header (< 1024px) */}
      <header className="sticky top-0 z-30 flex h-14 shrink-0 items-center justify-between border-b border-[var(--colors-border)] bg-[var(--colors-bg)] px-4 lg:hidden">
        <div className="flex min-w-0 items-center gap-3">
          <span className="font-[family-name:var(--typography-font-family-display)] text-[length:var(--typography-font-size-title)] font-semibold tracking-tight text-[var(--colors-bg-foreground)]">
            Bambu Hub
          </span>
          {active && <StatusDot kind={active.online ? 'ok' : 'err'} label={active.model} className="shrink-0" />}
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            aria-label="Refresh telemetry"
            disabled={refreshing}
            onClick={handleRefresh}
            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-[var(--radius-radius-md)] text-[var(--colors-muted-foreground)] hover:bg-[var(--colors-surface-hover)] hover:text-[var(--colors-bg-foreground)] disabled:opacity-45"
          >
            <RefreshCw className={`size-4 ${refreshing ? 'animate-spin' : ''}`} />
          </button>
          <button
            type="button"
            aria-label="Open navigation menu"
            aria-expanded={mobileMenuOpen}
            onClick={() => setMobileMenuOpen(true)}
            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-[var(--radius-radius-md)] text-[var(--colors-bg-foreground)] hover:bg-[var(--colors-surface-hover)]"
          >
            <Menu className="size-5" />
          </button>
        </div>
      </header>

      <div className="min-w-0 flex-1">{children}</div>

      {/* Desktop Right-Hand Sidebar (>= 1024px) */}
      <aside
        aria-label="Workspace navigation"
        className={`hidden shrink-0 border-l border-[var(--colors-border)] bg-[var(--colors-bg)] p-4 lg:sticky lg:top-0 lg:flex lg:h-dvh lg:flex-col ${
          collapsed ? 'lg:w-[72px]' : 'lg:w-[260px]'
        }`}
      >
        {renderSidebarBody(collapsed, false)}
      </aside>

      {/* Mobile Navigation Drawer */}
      <DsDialog open={mobileMenuOpen} title="Navigation" onClose={() => setMobileMenuOpen(false)}>
        {renderSidebarBody(false, true)}
      </DsDialog>

      {/* Unlock Guide Dialog */}
      <DsDialog open={unlockOpen} title="Control Access & RTSP" onClose={() => onSetUnlockOpen(false)}>
        <div className="space-y-3 text-sm text-[var(--colors-bg-foreground)]">
          <div className="rounded-[var(--radius-radius-lg)] bg-[var(--colors-surface)] p-4">
            <div className="font-semibold">Live RTSP Camera</div>
            <p className="mt-1 text-xs text-[var(--colors-muted-foreground)]">
              Enable Network then LAN Only Liveview on the printer touchscreen to stream RTSP while keeping Cloud access.
            </p>
          </div>
          <div className="rounded-[var(--radius-radius-lg)] bg-[var(--colors-surface)] p-4">
            <div className="font-semibold">Full LAN Developer Control</div>
            <p className="mt-1 text-xs text-[var(--colors-muted-foreground)]">
              Enable LAN Only Mode and Developer Mode on the printer touchscreen for pause, stop, lights, fans, drying, and FTPS uploads.
            </p>
          </div>
        </div>
      </DsDialog>

      {/* Add Printer Dialog */}
      <DsDialog open={addOpen} title="Add Printer" onClose={() => setAddOpen(false)} maxWidthClass="max-w-2xl">
        <OnboardingView
          variant="dialog"
          hasExistingPrinter={printers.length > 0}
          onConnected={(p) => {
            onAddedPrinter(p)
            setAddOpen(false)
          }}
          onCancel={() => setAddOpen(false)}
          onNotify={onNotify}
        />
      </DsDialog>
    </div>
  )
}
