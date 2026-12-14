import { useState } from 'react'
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Code2, Flame, Home, ShieldCheck, Wind } from 'lucide-react'
import type { PrinterSnapshot } from '../types'
import { api } from '../api'

interface ControlsViewProps {
  printer: PrinterSnapshot
  onAction: (action: string, params?: Record<string, unknown>, dryRun?: boolean) => Promise<void>
  onNotify: (kind: 'ok' | 'warn' | 'err', msg: string) => void
}

export function ControlsView({ printer, onAction, onNotify }: ControlsViewProps) {
  const readOnly = printer.control_mode === 'read_only_cloud'
  const [dryRunMode, setDryRunMode] = useState(readOnly)
  const [bedTemp, setBedTemp] = useState(70)
  const [nozzleTemp, setNozzleTemp] = useState(250)
  const [chamberTemp, setChamberTemp] = useState(45)
  const [partFan, setPartFan] = useState(printer.fans.part_pct || 0)
  const [auxFan, setAuxFan] = useState(printer.fans.aux_pct || 10)
  const [chamberFan, setChamberFan] = useState(printer.fans.chamber_pct || 0)
  const [dryZone, setDryZone] = useState(1)
  const [dryTemp, setDryTemp] = useState(65)
  const [dryHours, setDryHours] = useState(8)
  const [inspectorJson, setInspectorJson] = useState<string>('')

  const runWithInspect = async (action: string, params: Record<string, unknown>) => {
    try {
      const res = await api.sendCommand(printer.id, action, params, dryRunMode)
      if (res.payloads) {
        setInspectorJson(JSON.stringify(res.payloads, null, 2))
      }
      onNotify(
        dryRunMode ? 'warn' : 'ok',
        dryRunMode ? `Dry-Run generated ${action} payload` : `Sent ${action} to ${printer.name}`,
      )
    } catch (e) {
      const msg = e instanceof Error ? e.message : 'Command failed'
      setInspectorJson(JSON.stringify({ error: msg }, null, 2))
      onNotify('err', msg)
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#262E3B] bg-[#13171D] px-4 py-3">
        <div>
          <div className="text-sm font-semibold text-slate-100">Hardware Controls & Payload Inspector</div>
          <div className="text-xs text-slate-400">
            {readOnly
              ? 'Cloud Read-Only Mode active — toggle Dry-Run to inspect exact ha-bambulab MQTT payloads safely.'
              : 'LAN Developer Mode active — commands execute live over TLS 8883 unless Dry-Run is toggled.'}
          </div>
        </div>
        <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg border border-[#262E3B] bg-[#0B0D10] px-3 py-1.5 text-xs">
          <input
            type="checkbox"
            checked={dryRunMode}
            onChange={(e) => setDryRunMode(e.target.checked)}
            className="accent-emerald-500"
          />
          <span className="font-medium text-slate-200">Dry-Run (Inspect Only)</span>
        </label>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Temperatures & Airduct */}
        <section className="space-y-3 rounded-xl border border-[#262E3B] bg-[#13171D] p-4 lg:col-span-4">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
            <Flame className="h-3.5 w-3.5 text-rose-400" /> Thermal Targets & Airduct
          </div>
          {[
            ['Nozzle (°C)', nozzleTemp, setNozzleTemp, 'nozzle', 0, 350],
            ['Bed (°C)', bedTemp, setBedTemp, 'bed', 0, 120],
            ['Chamber (°C)', chamberTemp, setChamberTemp, 'chamber', 0, 65],
          ].map(([label, val, setter, target, min, max]) => (
            <div key={String(target)} className="flex items-center gap-2 text-xs">
              <span className="w-24 text-slate-300">{label as string}</span>
              <input
                type="number"
                min={min as number}
                max={max as number}
                value={val as number}
                onChange={(e) => (setter as (n: number) => void)(Number(e.target.value))}
                className="mono-num w-20 rounded border border-[#262E3B] bg-[#0B0D10] px-2 py-1 text-slate-100"
              />
              <button
                onClick={() => runWithInspect('set_temperature', { target, temp_c: val })}
                className="rounded border border-[#262E3B] bg-[#1A2029] px-2.5 py-1 text-slate-200 hover:border-emerald-500/50"
              >
                Set
              </button>
            </div>
          ))}

          {printer.capabilities.airduct && (
            <div className="border-t border-[#262E3B] pt-3">
              <div className="mb-1.5 text-xs text-slate-400">H3C Airduct Mode</div>
              <div className="grid grid-cols-2 gap-2">
                <button
                  onClick={() => runWithInspect('set_airduct', { mode_id: 0 })}
                  className={`rounded border px-2.5 py-1.5 text-xs font-medium ${
                    printer.airduct.mode_id === 0
                      ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-300'
                      : 'border-[#262E3B] bg-[#0B0D10] text-slate-300'
                  }`}
                >
                  Cooling (0)
                </button>
                <button
                  onClick={() => runWithInspect('set_airduct', { mode_id: 1 })}
                  className={`rounded border px-2.5 py-1.5 text-xs font-medium ${
                    printer.airduct.mode_id === 1
                      ? 'border-amber-500/50 bg-amber-500/15 text-amber-300'
                      : 'border-[#262E3B] bg-[#0B0D10] text-slate-300'
                  }`}
                >
                  Heating & Filter (1)
                </button>
              </div>
            </div>
          )}
        </section>

        {/* Fans & Axis Jog */}
        <section className="space-y-3 rounded-xl border border-[#262E3B] bg-[#13171D] p-4 lg:col-span-4">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
            <Wind className="h-3.5 w-3.5 text-sky-400" /> Fans & Safe Axis Motion
          </div>
          {[
            ['Part Cooling', partFan, setPartFan, 'part'],
            ['Aux Fan (Right)', auxFan, setAuxFan, 'aux'],
            ['H3C Chamber Fan', chamberFan, setChamberFan, 'chamber'],
          ].map(([label, pct, setter, fanKey]) => (
            <div key={String(fanKey)} className="space-y-1 text-xs">
              <div className="flex justify-between text-slate-300">
                <span>{label as string}</span>
                <span className="mono-num font-semibold">{pct as number}%</span>
              </div>
              <div className="flex items-center gap-2">
                <input
                  type="range"
                  min={0}
                  max={100}
                  step={10}
                  value={pct as number}
                  onChange={(e) => (setter as (n: number) => void)(Number(e.target.value))}
                  className="flex-1 accent-emerald-500"
                />
                <button
                  onClick={() => runWithInspect('set_fan', { fan: fanKey, pct })}
                  className="rounded border border-[#262E3B] bg-[#1A2029] px-2 py-0.5 text-[11px] text-slate-200"
                >
                  Apply
                </button>
              </div>
            </div>
          ))}

          <div className="border-t border-[#262E3B] pt-3">
            <div className="mb-2 flex items-center justify-between text-xs text-slate-400">
              <span>Axis Jog (10 mm step)</span>
              <button
                onClick={() => runWithInspect('home', {})}
                className="inline-flex items-center gap-1 rounded border border-[#262E3B] bg-[#1A2029] px-2 py-1 text-[11px] text-slate-200 hover:border-amber-500/50"
              >
                <Home className="h-3 w-3 text-amber-400" /> G28 Home
              </button>
            </div>
            <div className="grid grid-cols-4 gap-1.5 text-xs">
              <button onClick={() => runWithInspect('move_axis', { axis: 'X', distance_mm: -10 })} className="flex items-center justify-center gap-1 rounded border border-[#262E3B] bg-[#0B0D10] py-1.5 hover:border-slate-500">
                <ArrowLeft className="h-3 w-3" /> X-
              </button>
              <button onClick={() => runWithInspect('move_axis', { axis: 'X', distance_mm: 10 })} className="flex items-center justify-center gap-1 rounded border border-[#262E3B] bg-[#0B0D10] py-1.5 hover:border-slate-500">
                X+ <ArrowRight className="h-3 w-3" />
              </button>
              <button onClick={() => runWithInspect('move_axis', { axis: 'Y', distance_mm: 10 })} className="flex items-center justify-center gap-1 rounded border border-[#262E3B] bg-[#0B0D10] py-1.5 hover:border-slate-500">
                <ArrowUp className="h-3 w-3" /> Y+
              </button>
              <button onClick={() => runWithInspect('move_axis', { axis: 'Y', distance_mm: -10 })} className="flex items-center justify-center gap-1 rounded border border-[#262E3B] bg-[#0B0D10] py-1.5 hover:border-slate-500">
                Y- <ArrowDown className="h-3 w-3" />
              </button>
              <button onClick={() => runWithInspect('move_axis', { axis: 'Z', distance_mm: -10 })} className="col-span-2 flex items-center justify-center gap-1 rounded border border-[#262E3B] bg-[#0B0D10] py-1.5 hover:border-slate-500">
                Bed Up (-Z 10)
              </button>
              <button onClick={() => runWithInspect('move_axis', { axis: 'Z', distance_mm: 10 })} className="col-span-2 flex items-center justify-center gap-1 rounded border border-[#262E3B] bg-[#0B0D10] py-1.5 hover:border-slate-500">
                Bed Down (+Z 10)
              </button>
            </div>
          </div>
        </section>

        {/* AMS 3H Drying + PLA Interlock */}
        <section className="space-y-3 rounded-xl border border-[#262E3B] bg-[#13171D] p-4 lg:col-span-4">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" /> AMS 3H Drying & Safety Guard
          </div>
          <p className="text-[11px] text-slate-400">
            Enforces automatic PLA softening guard: blocks ≥ 55 °C if any PLA spool shares the heated zone.
          </p>
          <div className="grid grid-cols-3 gap-2 text-xs">
            <label className="space-y-1">
              <span className="text-slate-400">Zone</span>
              <select
                value={dryZone}
                onChange={(e) => setDryZone(Number(e.target.value))}
                className="w-full rounded border border-[#262E3B] bg-[#0B0D10] px-2 py-1 text-slate-100"
              >
                <option value={1}>Zone 1 (S1-5,7,9)</option>
                <option value={0}>Zone 0 (S6,S8)</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Temp °C</span>
              <input
                type="number"
                min={35}
                max={85}
                value={dryTemp}
                onChange={(e) => setDryTemp(Number(e.target.value))}
                className="mono-num w-full rounded border border-[#262E3B] bg-[#0B0D10] px-2 py-1 text-slate-100"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Hours</span>
              <input
                type="number"
                min={1}
                max={72}
                value={dryHours}
                onChange={(e) => setDryHours(Number(e.target.value))}
                className="mono-num w-full rounded border border-[#262E3B] bg-[#0B0D10] px-2 py-1 text-slate-100"
              />
            </label>
          </div>
          <div className="flex gap-2 pt-1">
            <button
              onClick={() =>
                runWithInspect('ams_drying', {
                  ams_id: 32,
                  zone_id: dryZone,
                  temp_c: dryTemp,
                  duration_hours: dryHours,
                  mode: 1,
                })
              }
              className="flex-1 rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500"
            >
              Start Dry Cycle
            </button>
            <button
              onClick={() => onAction('ams_drying', { ams_id: 32, mode: 0 }, dryRunMode)}
              className="rounded border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs text-rose-300"
            >
              Stop
            </button>
          </div>

          <div className="border-t border-[#262E3B] pt-2">
            <div className="mb-1 flex items-center gap-1.5 text-[11px] font-medium text-slate-400">
              <Code2 className="h-3.5 w-3.5" /> Last MQTT Payload Preview
            </div>
            <pre className="mono-num max-h-40 overflow-auto rounded border border-[#262E3B] bg-[#0B0D10] p-2 text-[11px] text-emerald-300">
              {inspectorJson || '// Click any control above with Dry-Run checked to inspect exact MQTT JSON.'}
            </pre>
          </div>
        </section>
      </div>
    </div>
  )
}
