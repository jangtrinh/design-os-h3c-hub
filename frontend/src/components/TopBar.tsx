import { useState } from 'react'
import {
  Activity,
  Lock,
  Plus,
  RefreshCw,
  ShieldCheck,
  Unlock,
  Wifi,
  WifiOff,
  X,
} from 'lucide-react'
import type { PrinterSnapshot } from '../types'
import { api } from '../api'

interface TopBarProps {
  printers: PrinterSnapshot[]
  selectedId: string
  onSelectPrinter: (id: string) => void
  wsConnected: boolean
  onRefresh: () => Promise<void>
  onNotify: (kind: 'ok' | 'warn' | 'err', msg: string) => void
  onPrinterAdded: () => Promise<void>
}

export function TopBar({
  printers,
  selectedId,
  onSelectPrinter,
  wsConnected,
  onRefresh,
  onNotify,
  onPrinterAdded,
}: TopBarProps) {
  const active = printers.find((p) => p.id === selectedId) ?? printers[0]
  const [showUnlockModal, setShowUnlockModal] = useState(false)
  const [showAddModal, setShowAddModal] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [form, setForm] = useState({
    id: '',
    name: '',
    model: 'A2L',
    ip: '',
    serial: '',
    access_code: '',
  })

  const handleRefresh = async () => {
    setRefreshing(true)
    try {
      await onRefresh()
      onNotify('ok', 'Requested fresh MQTT pushall telemetry.')
    } catch (e) {
      onNotify('err', e instanceof Error ? e.message : 'Refresh failed')
    } finally {
      setRefreshing(false)
    }
  }

  const handleAdd = async (ev: React.FormEvent) => {
    ev.preventDefault()
    try {
      await api.addPrinter({
        ...form,
        cred_source: form.access_code ? 'custom' : 'bambu_studio_conf',
      })
      await onPrinterAdded()
      setShowAddModal(false)
      setForm({ id: '', name: '', model: 'A2L', ip: '', serial: '', access_code: '' })
      onNotify('ok', 'Printer added to Bambu Hub.')
    } catch (e) {
      onNotify('err', e instanceof Error ? e.message : 'Failed to add printer')
    }
  }

  const modeBadge = (() => {
    if (!active) return null
    if (active.control_mode === 'unlocked_lan_dev') {
      return (
        <button
          onClick={() => setShowUnlockModal(true)}
          className="inline-flex items-center gap-1.5 rounded-md border border-emerald-500/40 bg-emerald-500/10 px-2.5 py-1 text-xs font-medium text-emerald-400 hover:bg-emerald-500/20"
        >
          <Unlock className="h-3.5 w-3.5" />
          LAN Dev Unlocked
        </button>
      )
    }
    if (active.control_mode === 'read_only_cloud') {
      return (
        <button
          onClick={() => setShowUnlockModal(true)}
          className="inline-flex items-center gap-1.5 rounded-md border border-amber-500/40 bg-amber-500/10 px-2.5 py-1 text-xs font-medium text-amber-300 hover:bg-amber-500/20"
        >
          <Lock className="h-3.5 w-3.5" />
          Cloud Read-Only — Unlock Guide
        </button>
      )
    }
    return (
      <span className="inline-flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-800/70 px-2.5 py-1 text-xs text-slate-400">
        Offline
      </span>
    )
  })()

  return (
    <>
      <header className="sticky top-0 z-30 border-b border-[#262E3B] bg-[#0B0D10]/95 backdrop-blur">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-2.5">
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex items-center gap-2">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-emerald-500/40 bg-emerald-500/10 text-emerald-400">
                <Activity className="h-4 w-4" />
              </div>
              <div>
                <div className="flex items-center gap-2 text-sm font-semibold tracking-tight text-slate-100">
                  BAMBU HUB
                  <span className="mono-num rounded bg-[#1A2029] px-1.5 py-0.5 text-[10px] font-medium text-slate-400">
                    :4109
                  </span>
                </div>
                <div className="text-[11px] text-slate-400">ha-bambulab Protocol Control Room</div>
              </div>
            </div>

            <div className="flex items-center gap-1.5 border-l border-[#262E3B] pl-3">
              {printers.map((p) => {
                const isSel = p.id === active?.id
                return (
                  <button
                    key={p.id}
                    onClick={() => onSelectPrinter(p.id)}
                    className={`inline-flex items-center gap-2 rounded-md border px-2.5 py-1 text-xs font-medium transition ${
                      isSel
                        ? 'border-emerald-500/50 bg-[#1A2029] text-slate-100'
                        : 'border-[#262E3B] bg-[#13171D] text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    <span
                      className={`h-2 w-2 rounded-full ${
                        p.online ? 'bg-emerald-400' : 'bg-rose-500'
                      }`}
                    />
                    <span>{p.name}</span>
                    <span className="mono-num text-[10px] text-slate-500">{p.model}</span>
                  </button>
                )
              })}
              <button
                onClick={() => setShowAddModal(true)}
                className="inline-flex items-center gap-1 rounded-md border border-dashed border-[#262E3B] px-2 py-1 text-xs text-slate-400 hover:border-slate-500 hover:text-slate-200"
              >
                <Plus className="h-3.5 w-3.5" />
                Add Printer
              </button>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            {modeBadge}
            {active?.wifi_signal && (
              <span className="mono-num hidden items-center gap-1 rounded-md border border-[#262E3B] bg-[#13171D] px-2 py-1 text-xs text-slate-300 sm:inline-flex">
                <Wifi className="h-3 w-3 text-emerald-400" />
                {active.wifi_signal}
              </span>
            )}
            <span
              className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs ${
                wsConnected
                  ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-400'
                  : 'border-rose-500/30 bg-rose-500/10 text-rose-400'
              }`}
            >
              {wsConnected ? <Wifi className="h-3 w-3" /> : <WifiOff className="h-3 w-3" />}
              <span className="hidden sm:inline">{wsConnected ? 'Live WS' : 'Reconnecting'}</span>
            </span>
            <button
              onClick={handleRefresh}
              disabled={refreshing}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#262E3B] bg-[#1A2029] px-2.5 py-1 text-xs font-medium text-slate-200 hover:border-slate-500 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? 'animate-spin' : ''}`} />
              Refresh
            </button>
          </div>
        </div>
      </header>

      {showUnlockModal && active && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
          <div className="w-full max-w-lg rounded-xl border border-[#262E3B] bg-[#13171D] p-5 shadow-2xl">
            <div className="flex items-start justify-between">
              <div className="flex items-center gap-2 text-base font-semibold text-slate-100">
                <ShieldCheck className="h-5 w-5 text-emerald-400" />
                2-Way Control & Live RTSP Unlock Guide
              </div>
              <button
                onClick={() => setShowUnlockModal(false)}
                className="text-slate-400 hover:text-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="mt-3 space-y-3 text-sm text-slate-300">
              <div className="rounded-lg border border-[#262E3B] bg-[#0B0D10] p-3">
                <div className="text-xs font-medium uppercase tracking-wider text-slate-400">
                  Current Printer Bit State
                </div>
                <div className="mt-1 flex flex-wrap gap-3 text-xs">
                  <span>
                    Mode:{' '}
                    <strong className="mono-num text-amber-300">{active.control_mode}</strong>
                  </span>
                  <span>
                    MQTT Sig Required:{' '}
                    <strong className="mono-num">
                      {String(active.mqtt_signature_required)}
                    </strong>
                  </span>
                  <span>
                    RTSP Stream:{' '}
                    <strong className="mono-num">
                      {active.camera.rtsp_enabled ? 'Enabled' : 'Disabled'}
                    </strong>
                  </span>
                </div>
              </div>
              <p className="text-xs leading-relaxed text-slate-300">
                Bambu firmware <span className="mono-num">01.01.03.00</span> requires cryptographically
                signed commands while bound to Bambu Cloud. Telemetry, AMS 3H monitoring, Studio Queue,
                and TCP 6000 timelapses work immediately right now.
              </p>
              <div className="space-y-1.5 rounded-lg border border-sky-500/25 bg-sky-500/5 p-3 text-xs">
                <div className="font-semibold text-sky-300">
                  Option A — Live RTSP Camera only (keeps Bambu Handy Cloud):
                </div>
                <p className="text-slate-300">
                  On H3C touchscreen: <strong>Settings → Network → Enable LAN Only Liveview</strong>.
                  Live RTSP streaming (:322) opens immediately while keeping full Cloud / Handy access.
                </p>
              </div>
              <div className="space-y-1.5 rounded-lg border border-emerald-500/25 bg-emerald-500/5 p-3 text-xs">
                <div className="font-semibold text-emerald-300">
                  Option B — Full 2-Way Control (Pause/Stop/Lights/Fans/Drying/FTPS):
                </div>
                <ol className="list-inside list-decimal space-y-1 text-slate-300">
                  <li>
                    On H3C touchscreen: <strong>Settings → Network → Enable LAN Only Mode</strong>.
                  </li>
                  <li>
                    On the same screen: enable <strong>Developer Mode</strong> (disables unsigned
                    local MQTT rejection).
                  </li>
                  <li>
                    Access this Hub remotely from work/phone safely over Tailscale pointing to your
                    Mac at <span className="mono-num">127.0.0.1:4109</span>.
                  </li>
                </ol>
              </div>
            </div>
          </div>
        </div>
      )}

      {showAddModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
          <form
            onSubmit={handleAdd}
            className="w-full max-w-md space-y-3 rounded-xl border border-[#262E3B] bg-[#13171D] p-5 shadow-2xl"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-slate-100">Add Bambu Lab Printer</h3>
              <button
                type="button"
                onClick={() => setShowAddModal(false)}
                className="text-slate-400 hover:text-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="grid grid-cols-2 gap-2.5 text-xs">
              <label className="space-y-1">
                <span className="text-slate-400">ID (slug)</span>
                <input
                  required
                  value={form.id}
                  onChange={(e) => setForm({ ...form, id: e.target.value })}
                  placeholder="a2l-desk"
                  className="w-full rounded border border-[#262E3B] bg-[#0B0D10] px-2.5 py-1.5 text-slate-100"
                />
              </label>
              <label className="space-y-1">
                <span className="text-slate-400">Model</span>
                <select
                  value={form.model}
                  onChange={(e) => setForm({ ...form, model: e.target.value })}
                  className="w-full rounded border border-[#262E3B] bg-[#0B0D10] px-2.5 py-1.5 text-slate-100"
                >
                  <option value="H3C">H3C</option>
                  <option value="A2L">A2L</option>
                  <option value="H2D">H2D</option>
                  <option value="H2DPRO">H2D Pro</option>
                  <option value="X2D">X2D</option>
                  <option value="P2S">P2S</option>
                  <option value="P1S">P1S</option>
                  <option value="X1C">X1C</option>
                  <option value="A1">A1</option>
                </select>
              </label>
              <label className="col-span-2 space-y-1">
                <span className="text-slate-400">Display Name</span>
                <input
                  required
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  placeholder="Bambu Lab A2L"
                  className="w-full rounded border border-[#262E3B] bg-[#0B0D10] px-2.5 py-1.5 text-slate-100"
                />
              </label>
              <label className="space-y-1">
                <span className="text-slate-400">LAN IP</span>
                <input
                  required
                  value={form.ip}
                  onChange={(e) => setForm({ ...form, ip: e.target.value })}
                  placeholder="192.168.68.xx"
                  className="mono-num w-full rounded border border-[#262E3B] bg-[#0B0D10] px-2.5 py-1.5 text-slate-100"
                />
              </label>
              <label className="space-y-1">
                <span className="text-slate-400">Serial (optional if in Studio)</span>
                <input
                  value={form.serial}
                  onChange={(e) => setForm({ ...form, serial: e.target.value })}
                  placeholder="01P00A..."
                  className="mono-num w-full rounded border border-[#262E3B] bg-[#0B0D10] px-2.5 py-1.5 text-slate-100"
                />
              </label>
              <label className="col-span-2 space-y-1">
                <span className="text-slate-400">LAN Access Code (stored only in local DB)</span>
                <input
                  type="password"
                  value={form.access_code}
                  onChange={(e) => setForm({ ...form, access_code: e.target.value })}
                  placeholder="8-char access code"
                  className="mono-num w-full rounded border border-[#262E3B] bg-[#0B0D10] px-2.5 py-1.5 text-slate-100"
                />
              </label>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowAddModal(false)}
                className="rounded border border-[#262E3B] px-3 py-1.5 text-xs text-slate-300"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500"
              >
                Save Printer
              </button>
            </div>
          </form>
        </div>
      )}
    </>
  )
}
