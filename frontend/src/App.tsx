import { useCallback, useState } from 'react'
import { Activity, Film, History, Layers, Sliders } from 'lucide-react'
import { api, useHubSocket } from './api'
import { ControlsView } from './components/ControlsView'
import { HistoryHmsView } from './components/HistoryHmsView'
import { MediaView } from './components/MediaView'
import { MissionControlView } from './components/MissionControlView'
import { StudioQueueView } from './components/StudioQueueView'
import { TopBar } from './components/TopBar'

type TabKey = 'mission' | 'controls' | 'studio' | 'media' | 'history'

export function App() {
  const { printers, wsConnected, loading, reloadRest } = useHubSocket()
  const [selectedId, setSelectedId] = useState<string>('h3c-main')
  const [tab, setTab] = useState<TabKey>('mission')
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
            `Dry-Run OK (${action}): ${JSON.stringify(res.payloads?.[0] ?? {}).slice(0, 110)}`,
          )
        } else {
          notify('ok', `Command '${action}' sent to ${activePrinter.name}.`)
        }
      } catch (e) {
        notify('err', e instanceof Error ? e.message : 'Command blocked')
      }
    },
    [activePrinter, notify],
  )

  const navItems: Array<{ key: TabKey; label: string; icon: typeof Activity }> = [
    { key: 'mission', label: 'Mission Control', icon: Activity },
    { key: 'controls', label: 'Controls & Dry-Run', icon: Sliders },
    { key: 'studio', label: 'Studio Queue', icon: Layers },
    { key: 'media', label: 'Media & Timelapses', icon: Film },
    { key: 'history', label: 'History & HMS', icon: History },
  ]

  return (
    <div className="min-h-screen bg-[#0B0D10] text-slate-100">
      <TopBar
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
      />

      <nav className="border-b border-[#262E3B] bg-[#13171D]/80">
        <div className="mx-auto flex max-w-[1440px] gap-1 overflow-x-auto px-4 py-1.5">
          {navItems.map(({ key, label, icon: Icon }) => (
            <button
              key={key}
              onClick={() => setTab(key)}
              className={`inline-flex shrink-0 items-center gap-2 rounded-md px-3 py-1.5 text-xs font-medium transition ${
                tab === key
                  ? 'bg-[#1A2029] text-emerald-300 ring-1 ring-emerald-500/40'
                  : 'text-slate-400 hover:bg-[#1A2029]/60 hover:text-slate-200'
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </div>
      </nav>

      {toast && (
        <div className="mx-auto max-w-[1440px] px-4 pt-3">
          <div
            className={`mono-num rounded-lg border px-3.5 py-2 text-xs ${
              toast.kind === 'ok'
                ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-200'
                : toast.kind === 'warn'
                  ? 'border-amber-500/40 bg-amber-500/10 text-amber-200'
                  : 'border-rose-500/40 bg-rose-500/10 text-rose-200'
            }`}
          >
            {toast.msg}
          </div>
        </div>
      )}

      <main className="mx-auto max-w-[1440px] px-4 py-4">
        {loading && !activePrinter ? (
          <div className="rounded-xl border border-[#262E3B] bg-[#13171D] p-8 text-center text-sm text-slate-400">
            Connecting to local Bambu Hub telemetry...
          </div>
        ) : !activePrinter ? (
          <div className="rounded-xl border border-[#262E3B] bg-[#13171D] p-8 text-center text-sm text-slate-400">
            No printers registered yet. Click + Add Printer above.
          </div>
        ) : (
          <>
            {tab === 'mission' && (
              <MissionControlView
                printer={activePrinter}
                onAction={handleAction}
                onRefresh={reloadRest}
                onNotify={notify}
              />
            )}
            {tab === 'controls' && (
              <ControlsView printer={activePrinter} onAction={handleAction} onNotify={notify} />
            )}
            {tab === 'studio' && <StudioQueueView printer={activePrinter} onNotify={notify} />}
            {tab === 'media' && <MediaView printer={activePrinter} onNotify={notify} />}
            {tab === 'history' && <HistoryHmsView printer={activePrinter} />}
          </>
        )}
      </main>
    </div>
  )
}

export default App
