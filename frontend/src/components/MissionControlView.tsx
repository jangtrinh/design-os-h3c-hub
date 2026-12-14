import { useEffect, useState } from 'react'
import {
  AlertTriangle,
  Camera,
  DoorClosed,
  DoorOpen,
  Flame,
  Lightbulb,
  ShieldAlert,
  Thermometer,
  Wind,
  Wrench,
} from 'lucide-react'
import type { AmsTray, CameraStatus, PrinterSnapshot, TelemetrySample } from '../types'
import { api } from '../api'
import { Ams3hVisualCard } from './Ams3hVisualCard'
import { PrinterVisualCard } from './PrinterVisualCard'

interface MissionControlProps {
  printer: PrinterSnapshot
  onAction: (action: string, params?: Record<string, unknown>, dryRun?: boolean) => Promise<void>
  onRefresh: () => Promise<void>
  onNotify: (kind: 'ok' | 'warn' | 'err', msg: string) => void
}

function fmtTemp(cur: number | null | undefined, tar: number | null | undefined) {
  const c = cur === null || cur === undefined ? '—' : `${Math.round(cur)}°C`
  if (tar && tar > 0) return `${c} / ${Math.round(tar)}°`
  return c
}

function MiniSparkline({ samples }: { samples: TelemetrySample[] }) {
  if (samples.length < 2) {
    return (
      <div className="flex h-16 items-center justify-center rounded border border-[#262E3B]/60 bg-[#0B0D10]/60 text-[11px] text-slate-500">
        Collecting thermal history samples (every 30s)...
      </div>
    )
  }
  const w = 320
  const h = 58
  const beds = samples.map((s) => s.bed_c ?? 0)
  const nozs = samples.map((s) => s.nozzle_c ?? 0)
  const chms = samples.map((s) => s.chamber_c ?? 0)
  const maxV = Math.max(80, ...beds, ...nozs, ...chms)
  const minV = 15
  const toPath = (vals: number[]) =>
    vals
      .map((v, i) => {
        const x = (i / Math.max(1, vals.length - 1)) * w
        const y = h - ((Math.max(minV, v) - minV) / Math.max(1, maxV - minV)) * (h - 8) - 4
        return `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`
      })
      .join(' ')

  return (
    <div className="rounded border border-[#262E3B]/70 bg-[#0B0D10]/70 p-2">
      <div className="mb-1 flex items-center justify-between text-[10px] text-slate-400">
        <span>Thermal History ({samples.length} pts)</span>
        <span className="flex items-center gap-2">
          <span className="text-rose-400">Nozzle</span>
          <span className="text-amber-400">Bed</span>
          <span className="text-sky-400">Chamber</span>
        </span>
      </div>
      <svg viewBox={`0 0 ${w} ${h}`} className="h-14 w-full overflow-visible">
        <path d={toPath(chms)} fill="none" stroke="#38BDF8" strokeWidth="1.5" opacity="0.85" />
        <path d={toPath(beds)} fill="none" stroke="#F59E0B" strokeWidth="1.5" opacity="0.9" />
        <path d={toPath(nozs)} fill="none" stroke="#FB7185" strokeWidth="1.5" opacity="0.95" />
      </svg>
    </div>
  )
}

export function MissionControlView({ printer, onAction, onRefresh, onNotify }: MissionControlProps) {
  const [history, setHistory] = useState<TelemetrySample[]>([])
  const [camStatus, setCamStatus] = useState<CameraStatus | null>(null)
  const [camImgUrl, setCamImgUrl] = useState<string | null>(null)
  const [camLoading, setCamLoading] = useState(false)
  const [confirmStop, setConfirmStop] = useState(false)
  const [editSpool, setEditSpool] = useState<{ amsId: string; tray: AmsTray } | null>(null)
  const [manualGrams, setManualGrams] = useState('')
  const [manualNote, setManualNote] = useState('')

  const readOnly = printer.control_mode === 'read_only_cloud'

  useEffect(() => {
    let active = true
    api.getHistory(printer.id, 6).then((r) => active && setHistory(r.samples)).catch(() => {})
    api.getCameraStatus(printer.id).then((r) => active && setCamStatus(r)).catch(() => {})
    return () => {
      active = false
    }
  }, [printer.id, printer.last_seen])

  const loadSnapshot = async (source: string) => {
    setCamLoading(true)
    try {
      const res = await fetch(
        `/api/printers/${encodeURIComponent(printer.id)}/camera/snapshot?source=${source}&t=${Date.now()}`,
      )
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error(err.detail || `Camera unavailable (${res.status})`)
      }
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      setCamImgUrl(url)
      onNotify('ok', `Loaded frame (${res.headers.get('X-Camera-Source') || source})`)
    } catch (e) {
      onNotify('warn', e instanceof Error ? e.message : 'Unable to capture frame')
    } finally {
      setCamLoading(false)
    }
  }

  const saveManualSpool = async (ev: React.FormEvent) => {
    ev.preventDefault()
    if (!editSpool || !editSpool.tray.ui_slot) return
    try {
      await api.setManualSpool(printer.id, {
        ams_id: editSpool.amsId,
        ui_slot: editSpool.tray.ui_slot,
        remain_g: Math.max(0, Math.min(5000, Number(manualGrams) || 0)),
        note: manualNote || undefined,
      })
      await onRefresh()
      setEditSpool(null)
      onNotify('ok', `Updated Slot ${editSpool.tray.ui_slot} manual weight to ${manualGrams} g`)
    } catch (e) {
      onNotify('err', e instanceof Error ? e.message : 'Failed updating manual weight')
    }
  }

  const { thermals, fans, lights, airduct, sensors, ams, swaptek } = printer
  const lightOn = lights.chamber_light === 'on'
  const unit = ams.units[0]
  const nozzleLabel = thermals.nozzle_type?.includes('0.')
    ? thermals.nozzle_type
    : `${thermals.nozzle_type || 'HS01'} ${thermals.nozzle_diameter_mm || 0.4}mm`

  return (
    <div className="space-y-4">
      {printer.hms.length > 0 && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-rose-300">
            <AlertTriangle className="h-4 w-4" /> Active HMS Alerts ({printer.hms.length})
          </div>
          <div className="mt-2 space-y-1.5">
            {printer.hms.map((h) => (
              <div key={h.code} className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <div>
                  <span className="mono-num font-semibold text-rose-200">{h.code}</span>{' '}
                  <span className="text-rose-100">
                    [{h.module}/{h.severity}] {h.message}
                  </span>
                </div>
                {h.wiki_url && (
                  <a href={h.wiki_url} target="_blank" rel="noreferrer" className="text-amber-300 underline">
                    Bambu Wiki →
                  </a>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Top 3-column Mission Grid */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <PrinterVisualCard
          printer={printer}
          readOnly={readOnly}
          onAction={onAction}
          onRequestStop={() => setConfirmStop(true)}
        />

        {/* Camera & Light Card */}
        <section className="flex flex-col justify-between rounded-xl border border-[#262E3B] bg-[#13171D] p-4 lg:col-span-4">
          <div>
            <div className="mb-2.5 flex items-center justify-between">
              <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                <Camera className="h-3.5 w-3.5 text-emerald-400" /> Chamber Vision
              </div>
              <button
                onClick={() => onAction('chamber_light', { on: !lightOn }, readOnly)}
                className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] font-medium ${
                  lightOn
                    ? 'border-amber-400/50 bg-amber-400/15 text-amber-300'
                    : 'border-[#262E3B] bg-[#1A2029] text-slate-300'
                }`}
              >
                <Lightbulb className="h-3 w-3" /> {lightOn ? 'Light On' : 'Light Off'}
              </button>
            </div>

            <div className="relative flex aspect-video items-center justify-center overflow-hidden rounded-lg border border-[#262E3B] bg-[#0B0D10]">
              {camStatus?.mode === 'rtsp' && camStatus.live_available ? (
                <img
                  src={`/api/printers/${encodeURIComponent(printer.id)}/camera/stream`}
                  alt="Live Printer Camera"
                  className="h-full w-full object-cover"
                />
              ) : camImgUrl ? (
                <img src={camImgUrl} alt="Printer Timelapse Frame" className="h-full w-full object-cover" />
              ) : (
                <div className="space-y-2 p-4 text-center">
                  <div className="text-xs font-medium text-slate-300">
                    {camStatus?.mode === 'cloud_locked' ? 'RTSP Liveview Disabled' : 'Camera Idle / Ready'}
                  </div>
                  <p className="text-[11px] leading-relaxed text-slate-400">
                    Enable <strong className="text-emerald-300">LAN Only Liveview</strong> on H3C to unlock live RTSP while keeping Bambu Handy Cloud — or fetch the latest timelapse frame now:
                  </p>
                  <button
                    onClick={() => loadSnapshot('timelapse_frame')}
                    disabled={camLoading}
                    className="inline-flex items-center gap-1.5 rounded-md border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:bg-emerald-500/20 disabled:opacity-50"
                  >
                    <Camera className="h-3.5 w-3.5" />
                    {camLoading ? 'Downloading Frame...' : 'Load Latest Timelapse Frame'}
                  </button>
                </div>
              )}
            </div>
          </div>

          <div className="mt-3 flex items-center justify-between border-t border-[#262E3B] pt-2.5 text-[11px] text-slate-400">
            <span>
              {camImgUrl
                ? 'Source: TCP 6000 latest timelapse frame'
                : 'Stream URL: rtsps://<ip>:322/streaming/live/1'}
            </span>
            {camImgUrl && (
              <button onClick={() => loadSnapshot('timelapse_frame')} className="text-emerald-400 hover:underline">
                Refresh Frame
              </button>
            )}
          </div>
        </section>

        {/* Thermals, Fans & Airduct Card */}
        <section className="space-y-3 rounded-xl border border-[#262E3B] bg-[#13171D] p-4 lg:col-span-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Thermals, Fans & Airduct
            </span>
            <span
              className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-medium ${
                sensors.door_open ? 'bg-rose-500/15 text-rose-300' : 'bg-[#1A2029] text-slate-300'
              }`}
            >
              {sensors.door_open ? <DoorOpen className="h-3 w-3" /> : <DoorClosed className="h-3 w-3" />}
              Door {sensors.door_open ? 'OPEN' : 'Closed'}
            </span>
          </div>

          <div className="grid grid-cols-3 gap-2">
            <div className="rounded-lg border border-[#262E3B] bg-[#0B0D10] p-2.5">
              <div className="flex items-center gap-1 text-[11px] text-slate-400">
                <Flame className="h-3 w-3 text-rose-400" /> Nozzle
              </div>
              <div className="mono-num mt-1 text-base font-bold text-slate-100">
                {fmtTemp(thermals.nozzle_c, thermals.nozzle_target_c)}
              </div>
              <div className="mono-num truncate text-[10px] text-slate-500">{nozzleLabel}</div>
            </div>
            <div className="rounded-lg border border-[#262E3B] bg-[#0B0D10] p-2.5">
              <div className="flex items-center gap-1 text-[11px] text-slate-400">
                <Thermometer className="h-3 w-3 text-amber-400" /> Bed
              </div>
              <div className="mono-num mt-1 text-base font-bold text-slate-100">
                {fmtTemp(thermals.bed_c, thermals.bed_target_c)}
              </div>
              <div className="text-[10px] text-slate-500">Textured PEI</div>
            </div>
            <div className="rounded-lg border border-[#262E3B] bg-[#0B0D10] p-2.5">
              <div className="flex items-center gap-1 text-[11px] text-slate-400">
                <Thermometer className="h-3 w-3 text-sky-400" /> Chamber
              </div>
              <div className="mono-num mt-1 text-base font-bold text-slate-100">
                {fmtTemp(thermals.chamber_c, thermals.chamber_target_c)}
              </div>
              <div className="truncate text-[10px] text-slate-500">{airduct.mode_label || 'Cooling'}</div>
            </div>
          </div>

          <div className="grid grid-cols-4 gap-1.5 text-center text-[11px]">
            {[
              ['Part', fans.part_pct],
              ['Aux', fans.aux_pct],
              ['Chamber', fans.chamber_pct],
              ['Heatbrk', fans.heatbreak_pct],
            ].map(([lbl, pct]) => (
              <div key={String(lbl)} className="rounded border border-[#262E3B] bg-[#0B0D10] py-1.5">
                <div className="text-[10px] text-slate-500">{lbl}</div>
                <div className="mono-num flex items-center justify-center gap-1 font-semibold text-slate-200">
                  <Wind className="h-2.5 w-2.5 text-sky-400" /> {pct}%
                </div>
              </div>
            ))}
          </div>

          <MiniSparkline samples={history} />
        </section>
      </div>

      {/* Physical 2-Row AMS 3H Card */}
      {unit && (
        <Ams3hVisualCard
          unit={unit}
          refillGroups={ams.refill_groups}
          activeTrayNow={ams.tray_now}
          readOnly={readOnly}
          onSelectTray={(amsId, tray) => {
            setEditSpool({ amsId, tray })
            setManualGrams(String(tray.effective_remain_g ?? 1000))
            setManualNote(tray.manual_note || '')
          }}
          onDryAction={(params) => onAction('ams_drying', params, readOnly)}
        />
      )}

      {/* SwapTek 9-Tool Hotend Rack */}
      {swaptek.length > 0 && (
        <section className="rounded-xl border border-[#262E3B] bg-[#13171D] p-4">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
              <Wrench className="h-4 w-4 text-emerald-400" /> SwapTek 9-Hotend Rack (T0–T8)
            </div>
            <span className="text-xs text-slate-400">Lifetime hours & swap telemetry from H3C</span>
          </div>
          <div className="grid grid-cols-3 gap-2 sm:grid-cols-5 lg:grid-cols-9">
            {swaptek.map((nz) => (
              <div
                key={nz.tool}
                className={`rounded-lg border p-2.5 text-xs ${
                  nz.active ? 'border-emerald-500/60 bg-emerald-500/10' : 'border-[#262E3B] bg-[#0B0D10]'
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="mono-num font-bold text-slate-100">{nz.tool}</span>
                  <span
                    className={`mono-num rounded px-1 py-0.5 text-[10px] font-medium ${
                      nz.type === 'HT01' ? 'bg-amber-500/20 text-amber-300' : 'bg-[#1A2029] text-slate-300'
                    }`}
                  >
                    {nz.type || 'HS01'}
                  </span>
                </div>
                <div className="mt-2 flex items-center gap-1.5">
                  <span
                    className="h-2.5 w-2.5 rounded-full border border-white/20"
                    style={{ backgroundColor: nz.color_hex || '#1E293B' }}
                  />
                  <span className="mono-num text-[11px] text-slate-300">{nz.filament_id || 'Empty'}</span>
                </div>
                <div className="mono-num mt-1.5 flex flex-wrap justify-between gap-x-2 text-[10px] text-slate-400">
                  <span>{nz.print_hours}h</span>
                  <span>{nz.swap_count} swaps</span>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Confirm Stop Modal */}
      {confirmStop && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
          <div className="w-full max-w-sm rounded-xl border border-rose-500/40 bg-[#13171D] p-5">
            <div className="flex items-center gap-2 text-base font-semibold text-rose-300">
              <ShieldAlert className="h-5 w-5" />
              {readOnly ? 'Preview Stop Payload (Dry Run)' : 'Confirm Emergency Print Stop'}
            </div>
            <p className="mt-2 text-xs text-slate-300">
              {readOnly
                ? 'H3C is in Cloud Read-Only mode. Running Dry-Run inspects the exact stop JSON payload without sending.'
                : 'Stopping an active print cannot be resumed. Confirm you want to cancel immediately.'}
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <button
                onClick={() => setConfirmStop(false)}
                className="rounded border border-[#262E3B] px-3 py-1.5 text-xs text-slate-300"
              >
                Cancel
              </button>
              <button
                onClick={async () => {
                  setConfirmStop(false)
                  await onAction('stop', {}, readOnly)
                }}
                className="rounded bg-rose-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-500"
              >
                {readOnly ? 'Inspect Stop Payload' : 'Confirm Stop'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Manual Spool Override Modal */}
      {editSpool && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
          <form
            onSubmit={saveManualSpool}
            className="w-full max-w-sm space-y-3 rounded-xl border border-[#262E3B] bg-[#13171D] p-5"
          >
            <h3 className="text-sm font-semibold text-slate-100">
              Update Manual Filament Estimate — Slot {editSpool.tray.ui_slot}
            </h3>
            <label className="block space-y-1 text-xs">
              <span className="text-slate-400">Remaining Grams (g)</span>
              <input
                type="number"
                min={0}
                max={5000}
                value={manualGrams}
                onChange={(e) => setManualGrams(e.target.value)}
                className="mono-num w-full rounded border border-[#262E3B] bg-[#0B0D10] px-2.5 py-1.5 text-slate-100"
              />
            </label>
            <label className="block space-y-1 text-xs">
              <span className="text-slate-400">Note</span>
              <input
                value={manualNote}
                onChange={(e) => setManualNote(e.target.value)}
                className="w-full rounded border border-[#262E3B] bg-[#0B0D10] px-2.5 py-1.5 text-slate-100"
              />
            </label>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setEditSpool(null)}
                className="rounded border border-[#262E3B] px-3 py-1.5 text-xs text-slate-300"
              >
                Cancel
              </button>
              <button type="submit" className="rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white">
                Save Grams
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
