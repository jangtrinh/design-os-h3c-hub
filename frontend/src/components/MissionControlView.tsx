import { useEffect, useId, useState } from 'react'
import { AlertTriangle, Camera, ExternalLink } from 'lucide-react'
import type { AmsTray, CameraStatus, PrinterSnapshot, TelemetrySample } from '../types'
import { api } from '../api'
import { Ams3hVisualCard } from './Ams3hVisualCard'
import { PrinterVisualCard } from './PrinterVisualCard'
import { DsDialog, SwatchDot } from './ui'

interface MissionControlProps {
  printer: PrinterSnapshot
  onAction: (action: string, params?: Record<string, unknown>, dryRun?: boolean) => Promise<void>
  onRefresh: () => Promise<void>
  onNotify: (kind: 'ok' | 'warn' | 'err', msg: string) => void
  onOpenControls: () => void
  onOpenUnlock: () => void
}

function ThermalChart({ samples }: { samples: TelemetrySample[] }) {
  if (samples.length < 2) {
    return (
      <div className="rounded-[var(--radius-radius-lg)] bg-[var(--colors-surface)] p-4 text-xs text-[var(--colors-muted-foreground)]">
        Waiting for thermal history samples.
      </div>
    )
  }

  const w = 360
  const h = 72
  const beds = samples.map((s) => s.bed_c ?? 0)
  const nozs = samples.map((s) => s.nozzle_c ?? 0)
  const chms = samples.map((s) => s.chamber_c ?? 0)
  const maxV = Math.max(80, ...beds, ...nozs, ...chms)
  const minV = 15

  const toPath = (vals: number[]) =>
    vals
      .map((v, i) => {
        const x = (i / Math.max(1, vals.length - 1)) * w
        const y = h - ((Math.max(minV, v) - minV) / Math.max(1, maxV - minV)) * (h - 10) - 5
        return `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`
      })
      .join(' ')

  const latest = samples[samples.length - 1]

  return (
    <div className="rounded-[var(--radius-radius-lg)] bg-[var(--colors-surface)] p-4">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className="font-medium text-[var(--colors-bg-foreground)]">Thermal history</span>
        <span className="flex items-center gap-3 text-[var(--colors-muted-foreground)]">
          <span className="inline-flex items-center gap-1.5">
            <span className="size-1.5 rounded-full bg-[var(--colors-primary)]" /> Nozzle
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="size-1.5 rounded-full bg-[var(--colors-warning)]" /> Bed
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="size-1.5 rounded-full bg-[var(--colors-info)]" /> Chamber
          </span>
        </span>
      </div>

      <svg
        viewBox={`0 0 ${w} ${h}`}
        role="img"
        aria-label={`Thermal trend over ${samples.length} samples`}
        className="h-16 w-full overflow-visible"
      >
        <path d={toPath(chms)} fill="none" stroke="var(--colors-info)" strokeWidth="1.75" opacity="0.85" />
        <path d={toPath(beds)} fill="none" stroke="var(--colors-warning)" strokeWidth="1.75" opacity="0.9" />
        <path d={toPath(nozs)} fill="none" stroke="var(--colors-primary)" strokeWidth="1.75" opacity="0.95" />
      </svg>

      <table className="sr-only">
        <caption>Thermal History Summary</caption>
        <thead>
          <tr>
            <th>Channel</th>
            <th>Latest °C</th>
            <th>Peak °C</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>Nozzle</td>
            <td>{latest?.nozzle_c ?? 0}</td>
            <td>{Math.max(...nozs)}</td>
          </tr>
          <tr>
            <td>Bed</td>
            <td>{latest?.bed_c ?? 0}</td>
            <td>{Math.max(...beds)}</td>
          </tr>
          <tr>
            <td>Chamber</td>
            <td>{latest?.chamber_c ?? 0}</td>
            <td>{Math.max(...chms)}</td>
          </tr>
        </tbody>
      </table>
    </div>
  )
}

export function MissionControlView({
  printer,
  onAction,
  onRefresh,
  onNotify,
  onOpenControls,
  onOpenUnlock,
}: MissionControlProps) {
  const [history, setHistory] = useState<TelemetrySample[]>([])
  const [camStatus, setCamStatus] = useState<CameraStatus | null>(null)
  const [camImgUrl, setCamImgUrl] = useState<string | null>(null)
  const [camLoading, setCamLoading] = useState(false)
  const [confirmStop, setConfirmStop] = useState(false)
  const [editSpool, setEditSpool] = useState<{ amsId: string; tray: AmsTray } | null>(null)
  const [manualGrams, setManualGrams] = useState('')
  const [manualNote, setManualNote] = useState('')

  const gramsId = useId()
  const noteId = useId()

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
      onNotify('ok', `Updated Slot ${editSpool.tray.ui_slot} weight to ${manualGrams} g`)
    } catch (e) {
      onNotify('err', e instanceof Error ? e.message : 'Failed updating weight')
    }
  }

  const { thermals, fans, airduct, ams, swaptek } = printer
  const unit = ams.units[0]
  const nozzleSpec = thermals.nozzle_type?.includes('0.')
    ? thermals.nozzle_type
    : `${thermals.nozzle_type || 'HS01'} ${thermals.nozzle_diameter_mm || 0.4}mm`

  return (
    <div className="space-y-6">
      {printer.hms.length > 0 && (
        <div
          role="alert"
          className="rounded-[var(--radius-radius-lg)] bg-[var(--colors-accent)] p-4 text-[var(--colors-accent-foreground)]"
        >
          <div className="flex items-center gap-2 text-xs font-semibold">
            <AlertTriangle className="size-4 shrink-0 text-[var(--colors-destructive)]" />
            <span>HMS Alerts ({printer.hms.length})</span>
          </div>
          <div className="mt-2 space-y-1.5 text-xs">
            {printer.hms.map((h) => (
              <div key={h.code} className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="tnum font-semibold">{h.code}</span> <span>{h.message}</span>
                </div>
                {h.wiki_url && (
                  <a
                    href={h.wiki_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex min-h-[44px] items-center gap-1 font-medium underline lg:min-h-[24px]"
                  >
                    <span>Wiki</span>
                    <ExternalLink className="size-3" />
                  </a>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Top Two-Column Operational Stage */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <PrinterVisualCard
          printer={printer}
          readOnly={readOnly}
          onAction={onAction}
          onRequestStop={() => setConfirmStop(true)}
        />

        {/* Chamber Video + Fans / Hardware Strip / Thermal Curve */}
        <section className="flex flex-col justify-between space-y-5 lg:col-span-7">
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-3">
              <h2 className="text-[length:var(--typography-font-size-title)] font-semibold text-[var(--colors-bg-foreground)]">
                Chamber
              </h2>
              {camImgUrl ? (
                <button
                  type="button"
                  disabled={camLoading}
                  onClick={() => loadSnapshot('timelapse_frame')}
                  className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-3.5 text-xs font-medium text-[var(--colors-bg-foreground)] hover:bg-[var(--colors-surface-hover)] disabled:opacity-45 lg:min-h-[32px]"
                >
                  <Camera className="size-3.5" />
                  <span>{camLoading ? 'Loading...' : 'Refresh'}</span>
                </button>
              ) : camStatus?.mode === 'cloud_locked' ? (
                <button
                  type="button"
                  onClick={onOpenUnlock}
                  className="inline-flex min-h-[44px] items-center rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-3.5 text-xs font-medium text-[var(--colors-bg-foreground)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[32px]"
                >
                  Enable RTSP
                </button>
              ) : null}
            </div>

            {camStatus?.mode === 'rtsp' && camStatus.live_available ? (
              <img
                src={`/api/printers/${encodeURIComponent(printer.id)}/camera/stream`}
                alt="Live chamber camera"
                className="aspect-video w-full rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-surface)] object-cover"
              />
            ) : camImgUrl ? (
              <img
                src={camImgUrl}
                alt="Latest timelapse frame"
                className="aspect-video w-full rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-surface)] object-cover"
              />
            ) : (
              <div className="flex aspect-video flex-col items-center justify-center gap-3 rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-surface)] p-6 text-center">
                <div className="text-xs font-medium text-[var(--colors-muted-foreground)]">
                  {camStatus?.mode === 'cloud_locked' ? 'RTSP disabled' : 'Stream idle'}
                </div>
                <button
                  type="button"
                  onClick={() => loadSnapshot('timelapse_frame')}
                  disabled={camLoading}
                  className="inline-flex min-h-[44px] items-center gap-2 rounded-[var(--radius-radius-md)] bg-[var(--colors-primary)] px-4 text-xs font-medium text-[var(--colors-primary-foreground)] transition-[background-color] duration-100 hover:bg-[var(--colors-primary-hover)] disabled:opacity-45 lg:min-h-[34px]"
                >
                  <Camera className="size-3.5" />
                  <span>{camLoading ? 'Loading frame...' : 'Load timelapse frame'}</span>
                </button>
              </div>
            )}
          </div>

          {/* Hardware Spec & Fan Speeds */}
          <dl className="grid grid-cols-3 gap-x-4 gap-y-3 border-t border-[var(--colors-border)] pt-4 sm:grid-cols-6">
            <div>
              <dt className="text-xs text-[var(--colors-muted-foreground)]">Nozzle</dt>
              <dd className="tnum mt-0.5 text-sm font-semibold text-[var(--colors-bg-foreground)]">{nozzleSpec}</dd>
            </div>
            <div>
              <dt className="text-xs text-[var(--colors-muted-foreground)]">Airduct</dt>
              <dd className="mt-0.5 text-sm font-semibold text-[var(--colors-bg-foreground)]">
                {airduct.mode_label || 'Cooling'}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-[var(--colors-muted-foreground)]">Part fan</dt>
              <dd className="tnum mt-0.5 text-sm font-semibold text-[var(--colors-bg-foreground)]">{fans.part_pct}%</dd>
            </div>
            <div>
              <dt className="text-xs text-[var(--colors-muted-foreground)]">Aux fan</dt>
              <dd className="tnum mt-0.5 text-sm font-semibold text-[var(--colors-bg-foreground)]">{fans.aux_pct}%</dd>
            </div>
            <div>
              <dt className="text-xs text-[var(--colors-muted-foreground)]">Chamber fan</dt>
              <dd className="tnum mt-0.5 text-sm font-semibold text-[var(--colors-bg-foreground)]">{fans.chamber_pct}%</dd>
            </div>
            <div>
              <dt className="text-xs text-[var(--colors-muted-foreground)]">Heatbreak</dt>
              <dd className="tnum mt-0.5 text-sm font-semibold text-[var(--colors-bg-foreground)]">{fans.heatbreak_pct}%</dd>
            </div>
          </dl>

          <ThermalChart samples={history} />
        </section>
      </div>

      {/* Physical AMS 3H Dual-Row Rack */}
      {unit && (
        <Ams3hVisualCard
          unit={unit}
          refillGroups={ams.refill_groups}
          activeTrayNow={ams.tray_now}
          onSelectTray={(amsId, tray) => {
            setEditSpool({ amsId, tray })
            setManualGrams(String(tray.effective_remain_g ?? 1000))
            setManualNote(tray.manual_note || '')
          }}
          onOpenControls={onOpenControls}
        />
      )}

      {/* SwapTek 9-Tool Hotend Rack */}
      {swaptek.length > 0 && (
        <section className="space-y-4 border-t border-[var(--colors-border)] pt-5">
          <h2 className="text-[length:var(--typography-font-size-title)] font-semibold text-[var(--colors-bg-foreground)]">
            SwapTek
          </h2>
          <div className="grid grid-cols-3 gap-3 rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-bg)] p-4 sm:grid-cols-5 lg:grid-cols-9">
            {swaptek.map((nz) => (
              <div
                key={nz.tool}
                className={`space-y-1.5 rounded-[var(--radius-radius-sm)] p-2.5 text-xs ${
                  nz.active ? 'bg-[var(--colors-accent)]' : 'bg-[var(--colors-surface)]'
                }`}
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="tnum font-semibold text-[var(--colors-bg-foreground)]">{nz.tool}</span>
                  <span
                    className={`tnum text-xs font-medium ${
                      nz.type === 'HT01' ? 'text-[var(--colors-warning)]' : 'text-[var(--colors-muted-foreground)]'
                    }`}
                  >
                    {nz.type || 'HS01'}
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  <SwatchDot color={nz.color_hex} />
                  <span className="tnum text-xs text-[var(--colors-bg-foreground)]">
                    {nz.filament_id || 'Empty'}
                  </span>
                </div>
                <div className="tnum text-xs text-[var(--colors-muted-foreground)]">
                  {nz.print_hours}h · {nz.swap_count} swaps
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Confirm Stop Modal */}
      <DsDialog
        open={confirmStop}
        title={readOnly ? 'Inspect Stop Payload' : 'Stop Print'}
        onClose={() => setConfirmStop(false)}
        maxWidthClass="max-w-sm"
      >
        <p className="text-xs text-[var(--colors-muted-foreground)]">
          {readOnly
            ? 'Generates the stop command payload in Dry-Run without transmitting.'
            : 'Stopping a print cannot be resumed.'}
        </p>
        <div className="mt-4 flex justify-end gap-2">
          <button
            type="button"
            onClick={() => setConfirmStop(false)}
            className="min-h-[44px] rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-4 text-xs font-medium text-[var(--colors-bg-foreground)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[34px]"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={async () => {
              setConfirmStop(false)
              await onAction('stop', {}, readOnly)
            }}
            className="min-h-[44px] rounded-[var(--radius-radius-md)] bg-[var(--colors-primary)] px-4 text-xs font-medium text-[var(--colors-primary-foreground)] hover:bg-[var(--colors-primary-hover)] lg:min-h-[34px]"
          >
            {readOnly ? 'Inspect Payload' : 'Stop Print'}
          </button>
        </div>
      </DsDialog>

      {/* Manual Spool Override Modal */}
      <DsDialog
        open={Boolean(editSpool)}
        title={editSpool ? `Slot ${editSpool.tray.ui_slot} Weight` : 'Spool Weight'}
        onClose={() => setEditSpool(null)}
        maxWidthClass="max-w-sm"
      >
        <form onSubmit={saveManualSpool} className="space-y-3">
          <div>
            <label htmlFor={gramsId} className="mb-1 block text-xs font-medium text-[var(--colors-muted-foreground)]">
              Remaining grams
            </label>
            <input
              id={gramsId}
              type="text"
              inputMode="numeric"
              autoComplete="off"
              value={manualGrams}
              onChange={(e) => setManualGrams(e.target.value.replace(/[^0-9]/g, ''))}
              className="tnum min-h-[44px] w-full rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-3 text-base text-[var(--colors-bg-foreground)] lg:min-h-[36px] lg:text-sm"
            />
          </div>
          <div>
            <label htmlFor={noteId} className="mb-1 block text-xs font-medium text-[var(--colors-muted-foreground)]">
              Note
            </label>
            <input
              id={noteId}
              autoComplete="off"
              value={manualNote}
              onChange={(e) => setManualNote(e.target.value)}
              className="min-h-[44px] w-full rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-3 text-base text-[var(--colors-bg-foreground)] lg:min-h-[36px] lg:text-sm"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setEditSpool(null)}
              className="min-h-[44px] rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-4 text-xs font-medium text-[var(--colors-bg-foreground)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[34px]"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="min-h-[44px] rounded-[var(--radius-radius-md)] bg-[var(--colors-primary)] px-4 text-xs font-medium text-[var(--colors-primary-foreground)] hover:bg-[var(--colors-primary-hover)] lg:min-h-[34px]"
            >
              Save
            </button>
          </div>
        </form>
      </DsDialog>
    </div>
  )
}
