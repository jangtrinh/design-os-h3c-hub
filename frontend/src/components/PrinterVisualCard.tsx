import { useEffect, useState } from 'react'
import {
  DoorClosed,
  DoorOpen,
  Droplets,
  Flame,
  Lightbulb,
  Pause,
  Play,
  Square,
  Thermometer,
  Wind,
} from 'lucide-react'
import type { PrinterSnapshot } from '../types'

interface PrinterVisualCardProps {
  printer: PrinterSnapshot
  readOnly: boolean
  onAction: (action: string, params?: Record<string, unknown>, dryRun?: boolean) => Promise<void>
  onRequestStop: () => void
}

function fmtRemaining(min: number) {
  if (!min || min <= 0) return '0m'
  const h = Math.floor(min / 60)
  const m = min % 60
  return h > 0 ? `${h}h ${m}m` : `${m}m`
}

export function PrinterVisualCard({
  printer,
  readOnly,
  onAction,
  onRequestStop,
}: PrinterVisualCardProps) {
  const [coverOk, setCoverOk] = useState(true)
  const { job, thermals, fans, lights, sensors, ams } = printer
  const lightOn = lights.chamber_light === 'on'
  const progress = Math.max(0, Math.min(100, job.progress_pct || 0))
  const z1Hum = ams.units[0]?.zones.find((z) => z.zone_id === 1)?.humidity_pct ?? ams.units[0]?.humidity_pct

  const modelImg = `/printers/${printer.model || 'H3C'}.webp`
  const coverUrl = `/api/printers/${encodeURIComponent(printer.id)}/job-cover?file=${encodeURIComponent(
    job.current_file || '',
  )}`

  useEffect(() => {
    setCoverOk(true)
  }, [job.current_file, job.gcode_file])

  const nozzleHot = (thermals.nozzle_c ?? 0) > 60
  const bedHot = (thermals.bed_c ?? 0) > 45

  const stateBadgeCls =
    job.gcode_state === 'RUNNING'
      ? 'border-emerald-500/50 bg-emerald-500/20 text-emerald-300'
      : job.gcode_state === 'FINISH'
        ? 'border-sky-500/50 bg-sky-500/20 text-sky-300'
        : job.gcode_state === 'FAILED'
          ? 'border-rose-500/50 bg-rose-500/20 text-rose-300'
          : 'border-amber-500/50 bg-amber-500/20 text-amber-300'

  return (
    <section className="flex flex-col justify-between rounded-xl border border-[#262E3B] bg-[#13171D] p-4 lg:col-span-4">
      <div>
        <div className="mb-2.5 flex items-center justify-between">
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Printer Telemetry & Stage
          </span>
          <span className={`mono-num rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${stateBadgeCls}`}>
            {job.gcode_state}
          </span>
        </div>

        {/* Visual Chassis Stage matching ha-bambulab H3CEntityUX proportions */}
        <div className="relative mx-auto w-full max-w-[300px] overflow-hidden rounded-xl border border-[#262E3B] bg-[#0B0D10]">
          <img
            src={modelImg}
            onError={(e) => {
              e.currentTarget.src = '/printers/H3C.webp'
            }}
            alt={printer.name}
            className="block w-full select-none object-contain"
          />

          {/* Top-left LCD Screen Overlay */}
          <div
            className="absolute flex flex-col items-center justify-center rounded bg-black/75 px-1.5 py-0.5 text-center backdrop-blur-sm"
            style={{ left: '13.5%', top: '1.8%', width: '24%', height: '9.5%' }}
          >
            <div className="mono-num text-[11px] font-bold leading-tight text-emerald-300">
              {progress}%
            </div>
            <div className="mono-num text-[9px] leading-tight text-slate-300">
              {job.remaining_min > 0 ? fmtRemaining(job.remaining_min) : job.gcode_state}
            </div>
          </div>

          {/* Chamber Light Pill */}
          <button
            onClick={() => onAction('chamber_light', { on: !lightOn }, readOnly)}
            title={readOnly ? 'Dry-Run toggle chamber light' : 'Toggle chamber light'}
            style={{ left: '14%', top: '20%', transform: 'translate(-50%, -50%)' }}
            className={`absolute flex h-7 w-7 items-center justify-center rounded-full border text-xs backdrop-blur-sm transition ${
              lightOn
                ? 'border-amber-400/70 bg-amber-400/25 text-amber-300 shadow-[0_0_12px_rgba(251,191,36,0.45)]'
                : 'border-[#262E3B] bg-black/65 text-slate-300 hover:border-slate-500'
            }`}
          >
            <Lightbulb className="h-3.5 w-3.5" />
          </button>

          {/* Chamber Fan (top-right inside glass) */}
          <div
            style={{ left: '84%', top: '21%', transform: 'translate(-50%, -50%)' }}
            className="mono-num absolute flex items-center gap-1 rounded-md border border-[#262E3B] bg-black/70 px-1.5 py-0.5 text-[10px] text-slate-200 backdrop-blur-sm"
          >
            <Wind className={`h-3 w-3 text-sky-400 ${fans.chamber_pct > 0 ? 'animate-spin' : ''}`} />
            {fans.chamber_pct}%
          </div>

          {/* Nozzle Temp (center-upper) */}
          <div
            style={{ left: '50%', top: '31%', transform: 'translate(-50%, -50%)' }}
            className={`mono-num absolute flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-semibold backdrop-blur-sm ${
              nozzleHot
                ? 'border-rose-500/60 bg-rose-950/80 text-rose-200'
                : 'border-[#262E3B] bg-black/75 text-slate-100'
            }`}
          >
            <Flame className="h-3 w-3 text-rose-400" />
            {thermals.nozzle_c !== null && thermals.nozzle_c !== undefined ? `${Math.round(thermals.nozzle_c)}°C` : '—'}
          </div>

          {/* Chamber Temp (right stack) */}
          <div
            style={{ left: '84%', top: '31%', transform: 'translate(-50%, -50%)' }}
            className="mono-num absolute flex items-center gap-1 rounded-md border border-[#262E3B] bg-black/70 px-1.5 py-0.5 text-[10px] text-sky-200 backdrop-blur-sm"
          >
            <Thermometer className="h-3 w-3 text-sky-400" />
            {thermals.chamber_c !== null && thermals.chamber_c !== undefined ? `${Math.round(thermals.chamber_c)}°C` : '—'}
          </div>

          {/* Zone Humidity (right stack) */}
          <div
            style={{ left: '84%', top: '41%', transform: 'translate(-50%, -50%)' }}
            className={`mono-num absolute flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[10px] backdrop-blur-sm ${
              (z1Hum ?? 0) > 40
                ? 'border-amber-500/50 bg-amber-950/75 text-amber-200'
                : 'border-[#262E3B] bg-black/70 text-slate-200'
            }`}
          >
            <Droplets className="h-3 w-3 text-sky-400" />
            {z1Hum ?? '—'}%
          </div>

          {/* Door Sensor (right stack) */}
          <div
            style={{ left: '84%', top: '51%', transform: 'translate(-50%, -50%)' }}
            className={`absolute flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[10px] backdrop-blur-sm ${
              sensors.door_open
                ? 'border-rose-500/60 bg-rose-950/80 text-rose-200'
                : 'border-[#262E3B] bg-black/70 text-slate-300'
            }`}
          >
            {sensors.door_open ? <DoorOpen className="h-3 w-3" /> : <DoorClosed className="h-3 w-3" />}
          </div>

          {/* Aux Fan (left wall) */}
          <div
            style={{ left: '16%', top: '60%', transform: 'translate(-50%, -50%)' }}
            className="mono-num absolute flex items-center gap-1 rounded-md border border-[#262E3B] bg-black/70 px-1.5 py-0.5 text-[10px] text-slate-200 backdrop-blur-sm"
          >
            <Wind className={`h-3 w-3 text-emerald-400 ${fans.aux_pct > 0 ? 'animate-spin' : ''}`} />
            {fans.aux_pct}%
          </div>

          {/* Embedded Active Model Plate Cover inside chamber */}
          {coverOk && job.current_file && (
            <img
              src={coverUrl}
              onError={() => setCoverOk(false)}
              alt="Active print cover"
              style={{ left: '50%', top: '60%', transform: 'translate(-50%, -50%)' }}
              className="pointer-events-none absolute h-[32%] w-[44%] rounded-lg object-contain drop-shadow-[0_6px_14px_rgba(0,0,0,0.9)]"
            />
          )}

          {/* Bed Temp (lower glass) */}
          <div
            style={{ left: '50%', top: '87%', transform: 'translate(-50%, -50%)' }}
            className={`mono-num absolute flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-semibold backdrop-blur-sm ${
              bedHot
                ? 'border-amber-500/60 bg-amber-950/80 text-amber-200'
                : 'border-[#262E3B] bg-black/75 text-slate-100'
            }`}
          >
            <Thermometer className="h-3 w-3 text-amber-400" />
            {thermals.bed_c !== null && thermals.bed_c !== undefined ? `${Math.round(thermals.bed_c)}°C` : '—'}
          </div>

          {/* Stage Label */}
          <div
            style={{ left: '50%', top: '95%', transform: 'translate(-50%, -50%)' }}
            className="absolute max-w-[85%] truncate rounded-full border border-[#262E3B] bg-black/80 px-2.5 py-0.5 text-[10px] font-medium text-slate-200"
          >
            {job.stage_label}
          </div>
        </div>
      </div>

      {/* Job Details & Speed / Playback Controls */}
      <div className="mt-3 space-y-2.5 border-t border-[#262E3B] pt-3">
        <div className="min-w-0">
          <div className="truncate text-xs font-semibold text-slate-100" title={job.current_file || ''}>
            {job.current_file || 'Idle — No active print'}
          </div>
          <div className="mono-num mt-0.5 flex flex-wrap gap-2.5 text-[11px] text-slate-400">
            <span>Layer {job.layer_num}/{job.total_layer_num || '—'}</span>
            {job.plate_id && <span>Plate {job.plate_id}</span>}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <button
              onClick={() => onAction(job.gcode_state === 'PAUSE' ? 'resume' : 'pause', {}, readOnly)}
              className="inline-flex items-center gap-1 rounded-md border border-[#262E3B] bg-[#1A2029] px-2.5 py-1 text-xs font-medium text-slate-200 hover:border-emerald-500/50"
            >
              {job.gcode_state === 'PAUSE' ? (
                <>
                  <Play className="h-3 w-3 text-emerald-400" /> {readOnly ? 'Dry Resume' : 'Resume'}
                </>
              ) : (
                <>
                  <Pause className="h-3 w-3 text-amber-400" /> {readOnly ? 'Dry Pause' : 'Pause'}
                </>
              )}
            </button>
            <button
              onClick={onRequestStop}
              className="inline-flex items-center gap-1 rounded-md border border-rose-500/30 bg-rose-500/10 px-2.5 py-1 text-xs font-medium text-rose-300 hover:bg-rose-500/20"
            >
              <Square className="h-3 w-3" /> {readOnly ? 'Dry Stop' : 'Stop'}
            </button>
          </div>

          <div className="flex items-center gap-1">
            {[1, 2, 3, 4].map((lvl) => (
              <button
                key={lvl}
                onClick={() => onAction('speed_profile', { level: lvl }, readOnly)}
                className={`mono-num rounded px-1.5 py-1 text-[10px] font-medium ${
                  job.speed_level === lvl
                    ? 'bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-500/40'
                    : 'bg-[#0B0D10] text-slate-400 hover:text-slate-200'
                }`}
              >
                {lvl === 1 ? '50%' : lvl === 2 ? '100%' : lvl === 3 ? '124%' : '166%'}
              </button>
            ))}
          </div>
        </div>
      </div>
    </section>
  )
}
