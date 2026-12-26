import { useState } from 'react'
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Home } from 'lucide-react'
import type { PrinterSnapshot } from '../types'
import { api } from '../api'
import { DsStepper, SegmentedControl } from './ui'

interface ControlsViewProps {
  printer: PrinterSnapshot
  onAction: (action: string, params?: Record<string, unknown>, dryRun?: boolean) => Promise<void>
  onNotify: (kind: 'ok' | 'warn' | 'err', msg: string) => void
}

const FAN_PRESETS = [0, 25, 50, 75, 100] as const

export function ControlsView({ printer, onAction, onNotify }: ControlsViewProps) {
  const readOnly = printer.control_mode === 'read_only_cloud'
  const [dryRunMode, setDryRunMode] = useState(true)
  const [bedTemp, setBedTemp] = useState(70)
  const [nozzleTemp, setNozzleTemp] = useState(250)
  const [chamberTemp, setChamberTemp] = useState(45)
  const [partFan, setPartFan] = useState(printer.fans.part_pct || 0)
  const [auxFan, setAuxFan] = useState(printer.fans.aux_pct || 0)
  const [chamberFan, setChamberFan] = useState(printer.fans.chamber_pct || 0)
  const [dryTemp, setDryTemp] = useState(65)
  const [dryHours, setDryHours] = useState(8)
  const [inspectorJson, setInspectorJson] = useState<string>('')

  const effectiveDryRun = readOnly ? true : dryRunMode
  // The drying command has no zone field: the AMS 3H always heats its two-slot bay.
  const dryBox = printer.ams.units.find((u) => u.unit_id_int === 32)?.zones.find((z) => z.ui_slots.length === 2)

  const runWithInspect = async (action: string, params: Record<string, unknown>) => {
    try {
      const res = await api.sendCommand(printer.id, action, params, effectiveDryRun)
      if (res.payloads) {
        setInspectorJson(JSON.stringify(res.payloads, null, 2))
      }
      onNotify(
        effectiveDryRun ? 'warn' : 'ok',
        effectiveDryRun ? `Dry-Run generated ${action}` : `Sent ${action} to ${printer.name}`,
      )
    } catch (e) {
      const msg = e instanceof Error ? e.message : 'Command failed'
      setInspectorJson(JSON.stringify({ error: msg }, null, 2))
      onNotify('err', msg)
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-[length:var(--typography-font-size-heading)] font-semibold tracking-tight text-[var(--colors-bg-foreground)]">
          Controls
        </h1>

        <SegmentedControl<'dry' | 'live'>
          ariaLabel="Execution mode"
          value={effectiveDryRun ? 'dry' : 'live'}
          onChange={(mode) => setDryRunMode(mode === 'dry')}
          options={[
            { value: 'dry', label: 'Dry-Run' },
            { value: 'live', label: 'Live', disabled: readOnly },
          ]}
        />
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        {/* Temperatures & Airduct */}
        <section className="space-y-4 rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-bg)] p-5">
          <h2 className="text-sm font-semibold text-[var(--colors-bg-foreground)]">Temperatures</h2>

          <div className="space-y-3">
            {[
              { label: 'Nozzle', val: nozzleTemp, set: setNozzleTemp, target: 'nozzle', min: 0, max: 350 },
              { label: 'Bed', val: bedTemp, set: setBedTemp, target: 'bed', min: 0, max: 120 },
              { label: 'Chamber', val: chamberTemp, set: setChamberTemp, target: 'chamber', min: 0, max: 65 },
            ].map((row) => (
              <div key={row.target} className="flex items-end justify-between gap-3">
                <DsStepper
                  label={row.label}
                  value={row.val}
                  min={row.min}
                  max={row.max}
                  step={5}
                  unit="°C"
                  onChange={row.set}
                />
                <button
                  type="button"
                  onClick={() => runWithInspect('set_temperature', { target: row.target, temp_c: row.val })}
                  className="min-h-[44px] min-w-[60px] rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-surface)] px-3.5 text-xs font-medium text-[var(--colors-bg-foreground)] transition-[background-color,border-color] duration-100 hover:bg-[var(--colors-surface-hover)] lg:min-h-[36px]"
                >
                  Set
                </button>
              </div>
            ))}
          </div>

          {printer.capabilities.airduct && (
            <div className="space-y-2 border-t border-[var(--colors-border-subtle)] pt-4">
              <div className="text-xs font-medium text-[var(--colors-muted-foreground)]">Airduct</div>
              <SegmentedControl<number>
                ariaLabel="Airduct mode"
                value={printer.airduct.mode_id ?? 0}
                onChange={(mode_id) => runWithInspect('set_airduct', { mode_id })}
                options={[
                  { value: 0, label: 'Cooling' },
                  { value: 1, label: 'Heating' },
                ]}
              />
            </div>
          )}
        </section>

        {/* Fans & Motion */}
        <section className="space-y-4 rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-bg)] p-5">
          <h2 className="text-sm font-semibold text-[var(--colors-bg-foreground)]">Fans & Motion</h2>

          <div className="space-y-3">
            {[
              { label: 'Part', val: partFan, set: setPartFan, fan: 'part' },
              { label: 'Aux', val: auxFan, set: setAuxFan, fan: 'aux' },
              { label: 'Chamber', val: chamberFan, set: setChamberFan, fan: 'chamber' },
            ].map((item) => (
              <div key={item.fan} className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-medium text-[var(--colors-muted-foreground)]">{item.label}</span>
                  <span className="tnum font-semibold text-[var(--colors-bg-foreground)]">{item.val}%</span>
                </div>
                <SegmentedControl<number>
                  ariaLabel={`${item.label} fan speed`}
                  value={item.val}
                  onChange={(pct) => {
                    item.set(pct)
                    void runWithInspect('set_fan', { fan: item.fan, pct })
                  }}
                  options={FAN_PRESETS.map((p) => ({ value: p, label: `${p}%` }))}
                  className="w-full justify-between"
                />
              </div>
            ))}
          </div>

          <div className="space-y-2 border-t border-[var(--colors-border-subtle)] pt-4">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-[var(--colors-muted-foreground)]">Axis 10 mm</span>
              <button
                type="button"
                onClick={() => runWithInspect('home', {})}
                className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-surface)] px-3.5 text-xs font-medium text-[var(--colors-bg-foreground)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[32px]"
              >
                <Home className="size-3.5" />
                <span>Home</span>
              </button>
            </div>
            <div className="grid grid-cols-4 gap-1.5 text-xs">
              <button
                type="button"
                onClick={() => runWithInspect('move_axis', { axis: 'X', distance_mm: -10 })}
                className="flex min-h-[44px] items-center justify-center gap-1 rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[34px]"
              >
                <ArrowLeft className="size-3.5" /> X-
              </button>
              <button
                type="button"
                onClick={() => runWithInspect('move_axis', { axis: 'X', distance_mm: 10 })}
                className="flex min-h-[44px] items-center justify-center gap-1 rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[34px]"
              >
                X+ <ArrowRight className="size-3.5" />
              </button>
              <button
                type="button"
                onClick={() => runWithInspect('move_axis', { axis: 'Y', distance_mm: 10 })}
                className="flex min-h-[44px] items-center justify-center gap-1 rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[34px]"
              >
                <ArrowUp className="size-3.5" /> Y+
              </button>
              <button
                type="button"
                onClick={() => runWithInspect('move_axis', { axis: 'Y', distance_mm: -10 })}
                className="flex min-h-[44px] items-center justify-center gap-1 rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[34px]"
              >
                Y- <ArrowDown className="size-3.5" />
              </button>
              <button
                type="button"
                onClick={() => runWithInspect('move_axis', { axis: 'Z', distance_mm: -10 })}
                className="col-span-2 flex min-h-[44px] items-center justify-center rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[34px]"
              >
                Bed Up
              </button>
              <button
                type="button"
                onClick={() => runWithInspect('move_axis', { axis: 'Z', distance_mm: 10 })}
                className="col-span-2 flex min-h-[44px] items-center justify-center rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[34px]"
              >
                Bed Down
              </button>
            </div>
          </div>
        </section>

        {/* AMS 3H Drying & PLA Guard */}
        <section className="space-y-4 rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-bg)] p-5">
          <h2 className="text-sm font-semibold text-[var(--colors-bg-foreground)]">AMS 3H Drying</h2>

          <div className="flex items-center justify-between gap-3 text-xs">
            <span className="font-medium text-[var(--colors-muted-foreground)]">Heats</span>
            <span className="tnum text-[var(--colors-bg-foreground)]">
              {dryBox ? `Dry Box · ${dryBox.ui_slots.map((s) => `S${s}`).join(', ')}` : 'Unknown slots'}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <DsStepper label="Target" value={dryTemp} min={35} max={85} step={5} unit="°C" onChange={setDryTemp} />
            <DsStepper label="Duration" value={dryHours} min={1} max={72} step={1} unit="h" onChange={setDryHours} />
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => {
                setDryTemp(65)
                setDryHours(8)
              }}
              className="tnum min-h-[44px] rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-surface)] px-3.5 text-xs font-medium text-[var(--colors-bg-foreground)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[32px]"
            >
              PETG 65°C · 8h
            </button>
            <button
              type="button"
              onClick={() => {
                setDryTemp(75)
                setDryHours(18)
              }}
              className="tnum min-h-[44px] rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-surface)] px-3.5 text-xs font-medium text-[var(--colors-bg-foreground)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[32px]"
            >
              TPU 75°C · 18h
            </button>
          </div>

          <div className="flex gap-2">
            <button
              type="button"
              onClick={() =>
                runWithInspect('ams_drying', {
                  ams_id: 32,
                  ...(dryBox && { zone_id: dryBox.zone_id }),
                  temp_c: dryTemp,
                  duration_hours: dryHours,
                  mode: 1,
                })
              }
              className="min-h-[44px] flex-1 rounded-[var(--radius-radius-md)] bg-[var(--colors-primary)] px-4 text-xs font-medium text-[var(--colors-primary-foreground)] transition-[background-color] duration-100 hover:bg-[var(--colors-primary-hover)] lg:min-h-[36px]"
            >
              Start Dry
            </button>
            <button
              type="button"
              onClick={() => onAction('ams_drying', { ams_id: 32, mode: 0 }, effectiveDryRun)}
              className="min-h-[44px] rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-accent)] px-4 text-xs font-medium text-[var(--colors-accent-foreground)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[36px]"
            >
              Stop
            </button>
          </div>

          <p className="text-xs text-[var(--colors-muted-foreground)]">
            PLA thermal guard blocks drying at or above 55°C.
          </p>
        </section>
      </div>

      {/* MQTT Payload Preview */}
      <section className="space-y-2">
        <h2 className="text-sm font-semibold text-[var(--colors-bg-foreground)]">Payload</h2>
        <pre className="tnum max-h-48 overflow-auto rounded-[var(--radius-radius-lg)] bg-[var(--colors-surface)] p-4 text-xs text-[var(--colors-bg-foreground)]">
          {inspectorJson || '// Trigger any control in Dry-Run to inspect its JSON payload.'}
        </pre>
      </section>
    </div>
  )
}
