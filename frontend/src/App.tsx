import { useCallback, useState } from 'react'
import { api, useHubSocket } from './api'
import { ControlsView } from './components/ControlsView'
import { HistoryHmsView } from './components/HistoryHmsView'
import { MediaView } from './components/MediaView'
import { MissionControlView } from './components/MissionControlView'
import { SidebarShell, type TabKey } from './components/SidebarShell'
import { StudioQueueView } from './components/StudioQueueView'
import { StatusDot } from './components/ui'

export function App() {
  const { printers, wsConnected, loading, reloadRest } = useHubSocket()
  const [selectedId, setSelectedId] = useState<string>('h3c-main')
  const [tab, setTab] = useState<TabKey>('overview')
  const [unlockOpen, setUnlockOpen] = useState(false)
  const [toast, setToast] = useState<{ kind: 'ok' | 'warn' | 'err'; msg: string } | null>(null)

  const notify = useCallback((kind: 'ok' | 'warn' | 'err', msg: string) => {
    setToast({ kind, msg })
    window.setTimeout(() => {
      setToast((cur) => (cur?.msg === msg ? null : cur))
    }, 5500)
  }, [])

  const activePrinter = printers.find((p) => p.id === selectedId) ?? printers[0]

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

  return (
    <SidebarShell
      tab={tab}
      onSelectTab={setTab}
      printers={printers}
      selectedId={activePrinter?.id || selectedId}
      onSelectPrinter={setSelectedId}
      wsConnected={wsConnected}
      onRefresh={async () => {
        if (activePrinter) {
          await api.refreshPrinter(activePrinter.id)
        }
        await reloadRest()
      }}
      onNotify={notify}
      onPrinterAdded={reloadRest}
      unlockOpen={unlockOpen}
      onSetUnlockOpen={setUnlockOpen}
    >
      {toast && (
        <div
          role={toast.kind === 'err' ? 'alert' : 'status'}
          aria-live={toast.kind === 'err' ? 'assertive' : 'polite'}
          className="mx-auto max-w-[1160px] px-4 pt-4 sm:px-6 lg:px-8"
        >
          <div className="shadow-ring-border rounded-[var(--radius-radius-md)] bg-[var(--colors-popover)] px-4 py-2.5 text-xs">
            <StatusDot kind={toast.kind} label={toast.msg} />
          </div>
        </div>
      )}

      <main id="main" className="mx-auto max-w-[1160px] px-4 py-6 sm:px-6 lg:px-8">
        {loading && !activePrinter ? (
          <div className="rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-bg)] p-8 text-center text-sm text-[var(--colors-muted-foreground)]">
            Connecting to Bambu Hub...
          </div>
        ) : !activePrinter ? (
          <div className="rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-bg)] p-8 text-center text-sm text-[var(--colors-muted-foreground)]">
            No printers registered yet.
          </div>
        ) : (
          <>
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
          </>
        )}
      </main>
    </SidebarShell>
  )
}

export default App
