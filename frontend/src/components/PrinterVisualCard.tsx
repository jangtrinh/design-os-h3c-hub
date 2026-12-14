import { useEffect, useState } from 'react'
import { DoorClosed, DoorOpen, Flame, Lightbulb, Pause, Play, Square, Thermometer } from 'lucide-react'
import type { PrinterSnapshot } from '../types'
import { SegmentedControl, StatusDot, type StatusKind } from './ui'

interface PrinterVisualCardProps {
  printer: PrinterSnapshot
  readOnly: boolean
  onAction: (action: string, params?: Record<string, unknown>, dryRun?: boolean) => Promise<void>
  onRequestStop: () => void
}

function fmtRemaining(min: number) {
  if (!min || min <= 0) return ''
  const h = Math.floor(min / 60)
  const m = min % 60
  return h > 0 ? `${h}h ${m}m` : `${m}m`
}

function mapJobStatus(state: string): { kind: StatusKind; label: string } {
  switch (state) {
    case 'RUNNING':
      return { kind: 'ok', label: 'Printing' }
    case 'FINISH':
      return { kind: 'info', label: 'Finish' }
    case 'PAUSE':
      return { kind: 'warn', label: 'Paused' }
    case 'FAILED':
      return { kind: 'err', label: 'Failed' }
    default:
      return { kind: 'idle', label: 'Idle' }
  }
}

export function PrinterVisualCard({
  printer,
  readOnly,
  onAction,
  onRequestStop,
}: PrinterVisualCardProps) {
  const [coverOk, setCoverOk] = useState(true)
  const { job, thermals, lights, sensors } = printer
  const lightOn = lights.chamber_light === 'on'
  const progress = Math.max(0, Math.min(100, job.progress_pct || 0))
  const statusMeta = mapJobStatus(job.gcode_state)
  const remainingLabel = fmtRemaining(job.remaining_min)

  const modelImg = `/printers/${printer.model || 'H3C'}.webp`
  const coverUrl = `/api/printers/${encodeURIComponent(printer.id)}/job-cover?file=${encodeURIComponent(
    job.current_file || '',
  )}`

  useEffect(() => {
    setCoverOk(true)
  }, [job.current_file, job.gcode_file])

  const showSubStage =
    Boolean(job.stage_label) &&
    job.stage_label.toLowerCase() !== 'idle' &&
    job.stage_label.toUpperCase() !== job.gcode_state.toUpperCase()

  return (
    <section className="space-y-4 lg:col-span-5">
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-[length:var(--typography-font-size-heading)] font-semibold tracking-tight text-[var(--colors-bg-foreground)]">
          {printer.name}
        </h1>
        <StatusDot kind={statusMeta.kind} label={statusMeta.label} />
      </div>

      {/* Warm Paper Hardware Stage */}
      <div className="rounded-[var(--radius-radius-xl)] bg-[var(--colors-surface)] p-6">
        <div className="relative mx-auto w-full max-w-[300px] overflow-hidden rounded-[var(--radius-radius-lg)]">
          <img
            src={modelImg}
            onError={(e) => {
              e.currentTarget.src = '/printers/H3C.webp'
            }}
            alt={`${printer.name} chassis`}
            className="block w-full select-none rounded-[inherit] object-contain"
          />

          {/* Top-left LCD Progress Badge */}
          <div
            className="absolute flex flex-col items-center justify-center rounded-[var(--radius-radius-sm)] bg-[var(--colors-bg-foreground)] px-2.5 py-1 text-center text-[var(--colors-bg)]"
            style={{ left: '14%', top: '3.5%' }}
          >
            <span className="tnum text-xs font-semibold leading-tight">{progress}%</span>
            {remainingLabel && (
              <span className="tnum text-xs leading-tight text-[var(--colors-secondary-active)]">
                {remainingLabel}
              </span>
            )}
          </div>

          {/* Chamber Light Toggle — Single Source on Overview */}
          <button
            type="button"
            aria-label="Toggle chamber light"
            aria-pressed={lightOn}
            onClick={() => onAction('chamber_light', { on: !lightOn }, readOnly)}
            style={{ left: '8%', top: '16%' }}
            className={`absolute flex min-h-[44px] min-w-[44px] items-center justify-center rounded-[var(--radius-radius-md)] transition-[background-color,color] duration-100 lg:min-h-[32px] lg:min-w-[32px] ${
              lightOn
                ? 'bg-[var(--colors-warning)] text-[var(--colors-warning-foreground)]'
                : 'bg-[var(--colors-bg-foreground)] text-[var(--colors-bg)] hover:bg-[var(--colors-primary)]'
            }`}
          >
            <Lightbulb className="size-4 lg:size-3.5" />
          </button>

          {/* Nozzle Temperature — Single Source */}
          <div
            style={{ left: '50%', top: '30%', transform: 'translate(-50%, -50%)' }}
            className="tnum absolute flex items-center gap-1.5 rounded-[var(--radius-radius-sm)] bg-[var(--colors-bg-foreground)] px-2.5 py-1 text-xs font-semibold text-[var(--colors-bg)]"
          >
            <Flame className="size-3.5 shrink-0 text-[var(--colors-accent)]" />
            <span>
              {thermals.nozzle_c !== null && thermals.nozzle_c !== undefined
                ? `${Math.round(thermals.nozzle_c)}°C`
                : '—'}
            </span>
          </div>

          {/* Chamber Temperature — Single Source */}
          <div
            style={{ right: '6%', top: '30%', transform: 'translateY(-50%)' }}
            className="tnum absolute flex items-center gap-1.5 rounded-[var(--radius-radius-sm)] bg-[var(--colors-bg-foreground)] px-2.5 py-1 text-xs font-medium text-[var(--colors-bg)]"
          >
            <Thermometer className="size-3.5 shrink-0 text-[var(--colors-bg)]" />
            <span>
              {thermals.chamber_c !== null && thermals.chamber_c !== undefined
                ? `${Math.round(thermals.chamber_c)}°C`
                : '—'}
            </span>
          </div>

          {/* Door Sensor — Single Source */}
          <div
            aria-label={sensors.door_open ? 'Chamber door open' : 'Chamber door closed'}
            style={{ right: '6%', top: '43%', transform: 'translateY(-50%)' }}
            className={`absolute flex items-center gap-1.5 rounded-[var(--radius-radius-sm)] px-2.5 py-1 text-xs font-medium ${
              sensors.door_open
                ? 'bg-[var(--colors-primary)] text-[var(--colors-primary-foreground)]'
                : 'bg-[var(--colors-bg-foreground)] text-[var(--colors-bg)]'
            }`}
          >
            {sensors.door_open ? <DoorOpen className="size-3.5 shrink-0" /> : <DoorClosed className="size-3.5 shrink-0" />}
            <span>{sensors.door_open ? 'Open' : 'Closed'}</span>
          </div>

          {/* Embedded Active Plate Cover */}
          {coverOk && job.current_file && (
            <img
              src={coverUrl}
              onError={() => setCoverOk(false)}
              alt="Active build plate"
              style={{ left: '50%', top: '60%', transform: 'translate(-50%, -50%)' }}
              className="pointer-events-none absolute h-[32%] w-[44%] rounded-[var(--radius-radius-sm)] object-contain"
            />
          )}

          {/* Bed Temperature — Single Source */}
          <div
            style={{ left: '50%', top: '87%', transform: 'translate(-50%, -50%)' }}
            className="tnum absolute flex items-center gap-1.5 rounded-[var(--radius-radius-sm)] bg-[var(--colors-bg-foreground)] px-2.5 py-1 text-xs font-semibold text-[var(--colors-bg)]"
          >
            <Thermometer className="size-3.5 shrink-0 text-[var(--colors-accent)]" />
            <span>
              {thermals.bed_c !== null && thermals.bed_c !== undefined
                ? `${Math.round(thermals.bed_c)}°C`
                : '—'}
            </span>
          </div>

          {/* Sub-Stage Pill (only when actively printing a non-idle stage) */}
          {showSubStage && (
            <div
              style={{ left: '50%', top: '95%', transform: 'translate(-50%, -50%)' }}
              className="absolute rounded-[var(--radius-radius-sm)] bg-[var(--colors-bg-foreground)] px-2.5 py-1 text-xs font-medium text-[var(--colors-bg)]"
            >
              {job.stage_label}
            </div>
          )}
        </div>
      </div>

      {/* Job & Playback Footer */}
      <div className="space-y-3 border-t border-[var(--colors-border)] pt-4">
        <div>
          <div className="break-all text-sm font-medium text-[var(--colors-bg-foreground)]">
            {job.current_file || 'No active print'}
          </div>
          <div className="tnum mt-1 text-xs text-[var(--colors-muted-foreground)]">
            Layer {job.layer_num}/{job.total_layer_num || '—'}
            {job.plate_id ? ` · Plate ${job.plate_id}` : ''}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => onAction(job.gcode_state === 'PAUSE' ? 'resume' : 'pause', {}, readOnly)}
              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-3.5 text-xs font-medium text-[var(--colors-bg-foreground)] transition-[background-color,border-color] duration-100 hover:border-[var(--colors-border-strong)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[32px]"
            >
              {job.gcode_state === 'PAUSE' ? (
                <>
                  <Play className="size-3.5 text-[var(--colors-success)]" />
                  <span>{readOnly ? 'Dry Resume' : 'Resume'}</span>
                </>
              ) : (
                <>
                  <Pause className="size-3.5 text-[var(--colors-warning)]" />
                  <span>{readOnly ? 'Dry Pause' : 'Pause'}</span>
                </>
              )}
            </button>
            <button
              type="button"
              onClick={onRequestStop}
              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-accent)] px-3.5 text-xs font-medium text-[var(--colors-accent-foreground)] transition-[background-color] duration-100 hover:bg-[var(--colors-surface-hover)] lg:min-h-[32px]"
            >
              <Square className="size-3" />
              <span>{readOnly ? 'Dry Stop' : 'Stop'}</span>
            </button>
          </div>

          <SegmentedControl
            ariaLabel="Print speed profile"
            value={job.speed_level || 2}
            onChange={(lvl) => onAction('speed_profile', { level: lvl }, readOnly)}
            options={[
              { value: 1, label: '50%' },
              { value: 2, label: '100%' },
              { value: 3, label: '124%' },
              { value: 4, label: '166%' },
            ]}
          />
        </div>
      </div>
    </section>
  )
}
