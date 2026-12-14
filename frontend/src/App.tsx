import { useCallback, useMemo, useState } from 'react'
import type { PrinterSnapshot } from './types'
import { api, useHubSocket } from './api'
import { ControlsView } from './components/ControlsView'
import { HistoryHmsView } from './components/HistoryHmsView'
import { MediaView } from './components/MediaView'
import { MissionControlView } from './components/MissionControlView'
import { OnboardingView } from './components/OnboardingView'
import { SidebarShell, type TabKey } from './components/SidebarShell'
import { StudioQueueView } from './components/StudioQueueView'
import { StatusDot } from './components/ui'

export function App() {
  const { printers, wsConnected, loading, reloadRest } = useHubSocket()
  const [pendingPrinters, setPendingPrinters] = useState<PrinterSnapshot[]>([])
  const [selectedId, setSelectedId] = useState<string>('h3c-main')
  const [tab, setTab] = useState<TabKey>('overview')
  const [unlockOpen, setUnlockOpen] = useState(false)
  const [showOnboarding, setShowOnboarding] = useState<boolean>(
    () => new URLSearchParams(window.location.search).get('onboarding') === '1',
  )
  const [toast, setToast] = useState<{ kind: 'ok' | 'warn' | 'err'; msg: string } | null>(null)

  const notify = useCallback((kind: 'ok' | 'warn' | 'err', msg: string) => {
    setToast({ kind, msg })
    window.setTimeout(() => {
      setToast((cur) => (cur?.msg === msg ? null : cur))
    }, 5500)
  }, [])

  const allPrinters = useMemo(() => {
    if (pendingPrinters.length === 0) return printers
    const map = new Map(printers.map((p) => [p.id, p]))
    for (const p of pendingPrinters) {
      if (!map.has(p.id)) map.set(p.id, p)
    }
    return Array.from(map.values())
  }, [printers, pendingPrinters])

  const activePrinter = allPrinters.find((p) => p.id === selectedId) ?? allPrinters[0]

  const addOrSelectPrinter = useCallback(
    (printer: PrinterSnapshot) => {
      setPendingPrinters((prev) => [...prev.filter((p) => p.id !== printer.id), printer])
      setSelectedId(printer.id)
      void reloadRest().finally(() => {
        setPendingPrinters((prev) => prev.filter((p) => p.id !== printer.id))
      })
    },
    [reloadRest],
  )

  const exitOnboarding = useCallback(() => {
    const url = new URL(window.location.href)
    if (url.searchParams.has('onboarding')) {
      url.searchParams.delete('onboarding')
      window.history.replaceState({}, '', `${url.pathname}${url.search}${url.hash}`)
    }
    setShowOnboarding(false)
  }, [])

  const handleAction = useCallback(
    async (action: string, params: Record<string, unknown> = {}, dryRun = false) => {
      if (!activePrinter) return
      try {
        const res = await api.sendCommand(activePrinter.id, action, params, dryRun)
        if (res.dry_run) {
          notify(
            'warn',
            `Dry-Run (${action}): ${JSON.stringify(res.payloads?.[0] ?? {}).slice(0, 100)}`,
          )
        } else {
          notify('ok', `Sent ${action} to ${activePrinter.name}.`)
        }
      } catch (e) {
        notify('err', e instanceof Error ? e.message : 'Command blocked')
      }
    },
    [activePrinter, notify],
  )

  const toastBanner = toast && (
    <div
      role={toast.kind === 'err' ? 'alert' : 'status'}
      aria-live={toast.kind === 'err' ? 'assertive' : 'polite'}
      className="mx-auto max-w-[1160px] px-4 pt-4 sm:px-6 lg:px-8"
    >
      <div className="shadow-ring-border rounded-[var(--radius-radius-md)] bg-[var(--colors-popover)] px-4 py-2.5 text-xs">
        <StatusDot kind={toast.kind} label={toast.msg} />
      </div>
    </div>
  )

  if (!activePrinter || showOnboarding) {
    return (
      <div
        id="app-shell-root"
        className="min-h-dvh bg-[var(--colors-canvas)] text-[var(--colors-bg-foreground)]"
      >
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-[var(--radius-radius-md)] focus:bg-[var(--colors-bg)] focus:px-3.5 focus:py-2 focus:text-sm focus:font-medium focus:text-[var(--colors-bg-foreground)]"
        >
          Skip to content
        </a>
        {toastBanner}
        <main id="main" className="mx-auto max-w-[1160px] px-4 py-6 sm:px-6 lg:px-8">
          {loading && !activePrinter ? (
            <div className="rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-bg)] p-8 text-center text-sm text-[var(--colors-muted-foreground)]">
              Connecting to Bambu Hub...
            </div>
          ) : (
            <OnboardingView
              variant="page"
              hasExistingPrinter={Boolean(activePrinter)}
              onConnected={(p) => {
                addOrSelectPrinter(p)
                exitOnboarding()
              }}
              onCancel={activePrinter ? exitOnboarding : undefined}
              onNotify={notify}
            />
          )}
        </main>
      </div>
    )
  }

  return (
    <SidebarShell
      tab={tab}
      onSelectTab={setTab}
      printers={allPrinters}
      selectedId={activePrinter.id}
      onSelectPrinter={setSelectedId}
      wsConnected={wsConnected}
      onRefresh={async () => {
        await api.refreshPrinter(activePrinter.id)
        await reloadRest()
      }}
      onNotify={notify}
      onAddedPrinter={addOrSelectPrinter}
      unlockOpen={unlockOpen}
      onSetUnlockOpen={setUnlockOpen}
    >
      {toastBanner}

      <main id="main" className="mx-auto max-w-[1160px] px-4 py-6 sm:px-6 lg:px-8">
        {tab === 'overview' && (
          <MissionControlView
            printer={activePrinter}
            onAction={handleAction}
            onRefresh={reloadRest}
            onNotify={notify}
            onOpenControls={() => setTab('controls')}
            onOpenUnlock={() => setUnlockOpen(true)}
          />
        )}
        {tab === 'controls' && (
          <ControlsView printer={activePrinter} onAction={handleAction} onNotify={notify} />
        )}
        {tab === 'queue' && <StudioQueueView printer={activePrinter} onNotify={notify} />}
        {tab === 'media' && <MediaView printer={activePrinter} onNotify={notify} />}
        {tab === 'history' && <HistoryHmsView printer={activePrinter} />}
      </main>
    </SidebarShell>
  )
}

export default App
