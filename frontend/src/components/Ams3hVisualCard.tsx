import { Droplets, Edit3, Flame, Link2, Thermometer } from 'lucide-react'
import type { AmsTray, AmsUnit, RefillGroup } from '../types'

interface Ams3hVisualCardProps {
  unit: AmsUnit
  refillGroups: RefillGroup[]
  activeTrayNow: string | number | null | undefined
  readOnly: boolean
  onSelectTray: (unitId: string, tray: AmsTray) => void
  onDryAction: (params: Record<string, unknown>) => Promise<void>
}

function getRollColors(hex: string | null) {
  const c = hex || '#475569'
  // Create dark/light stripe accent for realistic filament ribbing without losing dark-color contrast
  return {
    base: c,
    ribBg: `repeating-linear-gradient(to right, ${c} 0px, ${c} 3px, rgba(0,0,0,0.38) 3px, rgba(0,0,0,0.38) 5px)`,
  }
}

function VectorSpoolTile({
  tray,
  isActive,
  compact = false,
  onClick,
}: {
  tray: AmsTray
  isActive: boolean
  compact?: boolean
  onClick: () => void
}) {
  const grams = tray.effective_remain_g
  const pct =
    tray.remain_pct ??
    (grams !== null && tray.weight_g ? Math.round((grams / tray.weight_g) * 100) : null)
  const clampedPct = pct !== null ? Math.max(18, Math.min(92, pct)) : 0
  const { ribBg } = getRollColors(tray.color_hex)

  return (
    <button
      type="button"
      onClick={onClick}
      className={`group flex flex-col items-center rounded-xl border p-2 text-left transition ${
        isActive
          ? 'border-sky-400 bg-sky-500/10 shadow-[0_0_0_1px_rgba(56,189,248,0.4)]'
          : tray.loaded
            ? 'border-[#262E3B] bg-[#0B0D10] hover:border-slate-500'
            : 'border-[#262E3B]/50 bg-[#0B0D10]/45 opacity-65 hover:border-slate-600'
      }`}
    >
      {/* Top Row: Slot number + RFID/Manual pill */}
      <div className="mb-1.5 flex w-full items-center justify-between gap-1">
        <span className="mono-num text-[11px] font-bold text-slate-300">S{tray.ui_slot}</span>
        <span
          className={`rounded px-1 py-0.5 text-[9px] font-medium ${
            tray.rfid_present
              ? 'bg-emerald-500/15 text-emerald-300'
              : tray.loaded
                ? 'bg-amber-500/15 text-amber-300'
                : 'bg-slate-800 text-slate-500'
          }`}
        >
          {tray.rfid_present ? 'RFID' : tray.loaded ? 'Manual' : 'Empty'}
        </span>
      </div>

      {/* Physical Ribbed Spool Graphic matching ha-bambulab-cards */}
      <div
        className={`relative flex w-full items-center justify-center overflow-hidden rounded-lg border border-slate-700/70 bg-gradient-to-b from-slate-800 via-slate-900 to-slate-800 ${
          compact ? 'h-16' : 'h-20'
        }`}
      >
        {/* Left & Right Spool Flanges */}
        <div className="absolute inset-y-1 left-1.5 w-2 rounded-sm bg-gradient-to-b from-zinc-600 via-zinc-400 to-zinc-700 shadow" />
        <div className="absolute inset-y-1 right-1.5 w-2 rounded-sm bg-gradient-to-b from-zinc-600 via-zinc-400 to-zinc-700 shadow" />

        {/* Empty center axle */}
        <div className="h-2.5 w-[72%] rounded-sm bg-zinc-700/80" />

        {/* Ribbed Filament Roll scaled proportionally to remaining % */}
        {tray.loaded && (
          <div
            style={{
              height: `${pct !== null ? clampedPct : 72}%`,
              backgroundImage: ribBg,
              boxShadow: 'inset 0 4px 8px rgba(255,255,255,0.16), inset 0 -4px 8px rgba(0,0,0,0.45)',
            }}
            className="absolute inset-x-4 rounded-[3px] border border-white/15 transition-all duration-300"
          />
        )}

        {/* Center Percentage Pill */}
        <span className="mono-num relative z-10 rounded bg-black/75 px-1.5 py-0.5 text-[11px] font-bold text-white shadow">
          {tray.loaded ? (pct !== null ? `${pct}%` : 'Est') : '—'}
        </span>
      </div>

      {/* Footer Material & Remaining Grams */}
      <div className="mt-1.5 w-full truncate text-center text-[11px] font-medium text-slate-200">
        {tray.loaded ? tray.sub_brand || tray.filament_type : 'Empty'}
      </div>
      <div className="mono-num mt-0.5 flex items-center justify-center gap-1 text-[11px] text-slate-400">
        <span>{grams !== null ? `${grams} g` : tray.loaded ? 'Edit g' : '—'}</span>
        {!tray.rfid_present && tray.loaded && <Edit3 className="h-2.5 w-2.5 text-amber-400" />}
      </div>
    </button>
  )
}

export function Ams3hVisualCard({
  unit,
  refillGroups,
  activeTrayNow,
  onSelectTray,
  onDryAction,
}: Ams3hVisualCardProps) {
  const isAms3h = unit.model === 'AMS 3H' && unit.trays.length === 9
  const trayBySlot = new Map(unit.trays.map((t) => [t.ui_slot ?? 0, t]))
  const zone0 = unit.zones.find((z) => z.zone_id === 0)
  const zone1 = unit.zones.find((z) => z.zone_id === 1)
  const dryBoxActive = (zone0?.dry_time_min ?? 0) > 0

  const isSlotActive = (t: AmsTray | undefined) => {
    if (!t || activeTrayNow === null || activeTrayNow === undefined) return false
    const val = String(activeTrayNow)
    return val === String(t.slot_id) || val === String(8192 + (t.slot_id ?? -999))
  }

  return (
    <section className="rounded-xl border border-[#262E3B] bg-[#13171D] p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-100">
            {unit.model} — Physical Dual-Row Layout & Drying Zones
          </h2>
          <p className="text-xs text-slate-400">
            Top row: back feeder bays + Z0 Dry Box (S6, S8). Bottom row: front bays (S1, S3, S5, S7, S9). Click any spool to edit manual grams.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {zone1 && (
            <div
              className={`flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs ${
                (zone1.humidity_pct ?? 0) > 40
                  ? 'border-amber-500/40 bg-amber-500/10 text-amber-200'
                  : 'border-[#262E3B] bg-[#0B0D10] text-slate-200'
              }`}
            >
              <Droplets className="h-3.5 w-3.5 text-sky-400" />
              <span className="font-semibold">Zone 1</span>
              <span className="mono-num font-bold">{zone1.humidity_pct ?? '—'}% RH</span>
              <span className="mono-num text-slate-400">{zone1.temp_c?.toFixed(1) ?? '—'}°C</span>
            </div>
          )}
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              onClick={() =>
                onDryAction({ ams_id: unit.unit_id_int, zone_id: 1, temp_c: 65, duration_hours: 8, mode: 1, filament: 'PETG' })
              }
              className="rounded border border-[#262E3B] bg-[#1A2029] px-2.5 py-1.5 text-[11px] font-medium text-slate-200 hover:border-emerald-500/50"
            >
              Dry PETG 65°C×8h
            </button>
            <button
              onClick={() =>
                onDryAction({ ams_id: unit.unit_id_int, zone_id: 0, temp_c: 75, duration_hours: 18, mode: 1, filament: 'TPU' })
              }
              className="rounded border border-[#262E3B] bg-[#1A2029] px-2.5 py-1.5 text-[11px] font-medium text-slate-200 hover:border-emerald-500/50"
            >
              Dry TPU 75A 75°C×18h
            </button>
            <button
              onClick={() => onDryAction({ ams_id: unit.unit_id_int, temp_c: 0, duration_hours: 0, mode: 0 })}
              className="rounded border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-[11px] font-medium text-rose-300"
            >
              Stop Dry
            </button>
          </div>
        </div>
      </div>

      {isAms3h ? (
        <div className="mt-4 space-y-3 rounded-xl border border-[#262E3B] bg-[#0B0D10]/65 p-3">
          {/* Top Row (4 bays centered, with S6+S8 inside Dry Box Z0 matching ha-bambulab AMS 3H card) */}
          <div className="mx-auto grid max-w-4xl grid-cols-2 gap-2.5 sm:grid-cols-4">
            {[2, 4].map((slotNum) => {
              const t = trayBySlot.get(slotNum)
              return t ? (
                <div key={slotNum} className="flex flex-col justify-end">
                  <VectorSpoolTile
                    tray={t}
                    isActive={isSlotActive(t)}
                    compact
                    onClick={() => onSelectTray(unit.unit_id, t)}
                  />
                </div>
              ) : null
            })}

            {/* Zone 0 Dry Box Container wrapping S6 & S8 */}
            <div
              className={`col-span-2 rounded-xl border p-2 transition ${
                dryBoxActive
                  ? 'border-amber-400 bg-amber-500/10 shadow-[0_0_20px_rgba(245,158,11,0.12)]'
                  : 'border-amber-500/40 bg-amber-500/5'
              }`}
            >
              <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 px-1 text-[11px]">
                <span className="flex items-center gap-1 font-semibold text-amber-300">
                  <Flame className="h-3.5 w-3.5" />
                  Dry Box (Zone 0)
                  {dryBoxActive && zone0 ? ` · ${zone0.dry_time_min} min left` : ''}
                </span>
                {zone0 && (
                  <span className="mono-num flex items-center gap-2 text-slate-300">
                    <span className="flex items-center gap-0.5">
                      <Thermometer className="h-3 w-3 text-amber-400" />
                      {zone0.temp_c?.toFixed(1) ?? '—'}°C
                    </span>
                    <span className="flex items-center gap-0.5">
                      <Droplets className="h-3 w-3 text-sky-400" />
                      {zone0.humidity_pct ?? '—'}%
                    </span>
                  </span>
                )}
              </div>
              <div className="grid grid-cols-2 gap-2">
                {[6, 8].map((slotNum) => {
                  const t = trayBySlot.get(slotNum)
                  return t ? (
                    <VectorSpoolTile
                      key={slotNum}
                      tray={t}
                      isActive={isSlotActive(t)}
                      compact
                      onClick={() => onSelectTray(unit.unit_id, t)}
                    />
                  ) : null
                })}
              </div>
            </div>
          </div>

          {/* Bottom Row (5 bays: S1, S3, S5, S7, S9) */}
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-5">
            {[1, 3, 5, 7, 9].map((slotNum) => {
              const t = trayBySlot.get(slotNum)
              return t ? (
                <VectorSpoolTile
                  key={slotNum}
                  tray={t}
                  isActive={isSlotActive(t)}
                  onClick={() => onSelectTray(unit.unit_id, t)}
                />
              ) : null
            })}
          </div>
        </div>
      ) : (
        <div className="mt-3 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          {unit.trays.map((t) => (
            <VectorSpoolTile
              key={t.ui_slot}
              tray={t}
              isActive={isSlotActive(t)}
              onClick={() => onSelectTray(unit.unit_id, t)}
            />
          ))}
        </div>
      )}

      {/* Auto-Refill Chains Footer */}
      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-[#262E3B] pt-3 text-xs">
        <span className="flex items-center gap-1 text-slate-400">
          <Link2 className="h-3.5 w-3.5 text-emerald-400" /> Auto-Refill Chains:
        </span>
        {refillGroups.length === 0 ? (
          <span className="text-slate-500">None detected</span>
        ) : (
          refillGroups.map((grp, idx) => (
            <span
              key={idx}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#262E3B] bg-[#0B0D10] px-2.5 py-1 text-[11px] text-slate-200"
            >
              <span
                className="h-2.5 w-2.5 rounded-full border border-white/25"
                style={{ backgroundColor: grp.color_hex || '#888' }}
              />
              <span>{grp.color_name || grp.chain_fila}</span>
              <span className="mono-num font-semibold text-emerald-300">
                Slots {grp.spools.map((s) => s.ui_slot).join(' ↔ ')}
              </span>
            </span>
          ))
        )}
      </div>
    </section>
  )
}
