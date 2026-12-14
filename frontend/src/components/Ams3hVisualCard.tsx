import { Edit3, Flame, Link2 } from 'lucide-react'
import type { AmsTray, AmsUnit, RefillGroup } from '../types'
import { SwatchDot } from './ui'

interface Ams3hVisualCardProps {
  unit: AmsUnit
  refillGroups: RefillGroup[]
  activeTrayNow: string | number | null | undefined
  onSelectTray: (unitId: string, tray: AmsTray) => void
  onOpenControls: () => void
}

function SpoolGraphic({
  colorHex,
  loaded,
  fillPct,
  compact,
}: {
  colorHex: string | null
  loaded: boolean
  fillPct: number | null
  compact: boolean
}) {
  const clamped = fillPct !== null ? Math.max(20, Math.min(92, fillPct)) : 72
  const fill = colorHex || '#52525b'
  const bodyH = (44 * clamped) / 100
  const bodyY = (44 - bodyH) / 2

  return (
    <div className={`relative flex w-full items-center justify-center ${compact ? 'h-14' : 'h-16'}`}>
      <svg
        viewBox="0 0 120 44"
        preserveAspectRatio="none"
        aria-hidden="true"
        className="h-full w-full"
      >
        {/* Inner spool bay floor */}
        <rect x="0" y="0" width="120" height="44" rx="6" fill="var(--colors-surface-hover)" />
        {/* Left & Right Spool Flanges */}
        <rect x="4" y="4" width="6" height="36" rx="2" fill="var(--colors-border-strong)" />
        <rect x="110" y="4" width="6" height="36" rx="2" fill="var(--colors-border-strong)" />
        {/* Center axle */}
        <rect x="12" y="18" width="96" height="8" rx="2" fill="var(--colors-surface-active)" />
        {/* Wound filament block */}
        {loaded && (
          <g>
            <rect x="14" y={bodyY} width="92" height={bodyH} rx="3" fill={fill} stroke="#d4d4d8" strokeWidth="1" />
            {[22, 30, 38, 46, 54, 62, 70, 78, 86, 94, 102].map((rx) => (
              <line
                key={rx}
                x1={rx}
                y1={bodyY + 1}
                x2={rx}
                y2={bodyY + bodyH - 1}
                stroke="rgba(24,24,27,0.28)"
                strokeWidth="1.2"
              />
            ))}
          </g>
        )}
      </svg>

      {loaded && (
        <span className="tnum absolute rounded-[var(--radius-radius-sm)] bg-[var(--colors-bg-foreground)] px-2 py-0.5 text-xs font-semibold text-[var(--colors-bg)]">
          {fillPct !== null ? `${fillPct}%` : 'Est'}
        </span>
      )}
    </div>
  )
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

  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex min-h-[44px] w-full flex-col items-center rounded-[var(--radius-radius-md)] border p-3 text-left transition-[border-color,background-color] duration-100 ${
        isActive
          ? 'border-[var(--colors-primary)] bg-[var(--colors-bg)]'
          : tray.loaded
            ? 'border-[var(--colors-border)] bg-[var(--colors-bg)] hover:border-[var(--colors-border-strong)]'
            : 'border-[var(--colors-border-subtle)] bg-[var(--colors-surface)] hover:border-[var(--colors-border)]'
      }`}
    >
      {/* Header Row: Slot Number (+ Manual indicator only when loaded & non-RFID) */}
      <div className="mb-2 flex w-full items-center justify-between gap-1">
        <span className="tnum text-xs font-semibold text-[var(--colors-bg-foreground)]">S{tray.ui_slot}</span>
        {tray.loaded && !tray.rfid_present && (
          <span className="inline-flex items-center gap-1 text-xs font-medium text-[var(--colors-warning)]">
            <Edit3 className="size-3" />
            <span>Manual</span>
          </span>
        )}
      </div>

      <SpoolGraphic colorHex={tray.color_hex} loaded={tray.loaded} fillPct={pct} compact={compact} />

      {/* Material & Grams Footer */}
      {tray.loaded ? (
        <>
          <div className="mt-2 w-full break-words text-center text-xs font-medium text-[var(--colors-bg-foreground)]">
            {tray.sub_brand || tray.filament_type}
          </div>
          <div className="tnum mt-0.5 text-center text-xs text-[var(--colors-muted-foreground)]">
            {grams !== null ? `${grams} g` : 'Set weight'}
          </div>
        </>
      ) : (
        <div className="mt-2 text-center text-xs text-[var(--colors-muted-foreground)]">Empty</div>
      )}
    </button>
  )
}

export function Ams3hVisualCard({
  unit,
  refillGroups,
  activeTrayNow,
  onSelectTray,
  onOpenControls,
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
    <section className="space-y-4 border-t border-[var(--colors-border)] pt-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
          <h2 className="text-[length:var(--typography-font-size-title)] font-semibold text-[var(--colors-bg-foreground)]">
            {unit.model}
          </h2>
          {zone1 && (
            <span className="tnum text-xs text-[var(--colors-muted-foreground)]">
              Zone 1 · {zone1.humidity_pct ?? '—'}% · {zone1.temp_c?.toFixed(1) ?? '—'}°C
            </span>
          )}
        </div>

        <button
          type="button"
          onClick={onOpenControls}
          className="inline-flex min-h-[44px] items-center rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-3.5 text-xs font-medium text-[var(--colors-bg-foreground)] transition-[background-color,border-color] duration-100 hover:border-[var(--colors-border-strong)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[32px]"
        >
          Drying
        </button>
      </div>

      {isAms3h ? (
        <div className="space-y-3">
          {/* Top Row: S2, S4, and Unboxed Dry Box Z0 (S6, S8) */}
          <div className="grid grid-cols-2 items-end gap-3 sm:grid-cols-4">
            {[2, 4].map((slotNum) => {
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

            <div
              className={`col-span-2 border-t-2 pt-3 ${
                dryBoxActive ? 'border-[var(--colors-warning)]' : 'border-[var(--colors-border-strong)]'
              }`}
            >
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--colors-bg-foreground)]">
                  <Flame className="size-3.5 text-[var(--colors-primary)]" />
                  <span>Dry Box{dryBoxActive && zone0 ? ` · ${zone0.dry_time_min}m` : ''}</span>
                </span>
                {zone0 && (
                  <span className="tnum text-[var(--colors-muted-foreground)]">
                    {zone0.temp_c?.toFixed(1) ?? '—'}°C · {zone0.humidity_pct ?? '—'}%
                  </span>
                )}
              </div>
              <div className="grid grid-cols-2 gap-3">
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

          {/* Bottom Row: S1, S3, S5, S7, S9 */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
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
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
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

      {/* Auto-Refill Chains (only rendered when chains exist) */}
      {refillGroups.length > 0 && (
        <div className="flex flex-wrap items-center gap-2.5 pt-1 text-xs text-[var(--colors-muted-foreground)]">
          <span className="inline-flex items-center gap-1.5 font-medium text-[var(--colors-bg-foreground)]">
            <Link2 className="size-3.5 text-[var(--colors-success)]" />
            <span>Auto-refill</span>
          </span>
          {refillGroups.map((grp, idx) => (
            <span
              key={idx}
              className="tnum inline-flex items-center gap-1.5 rounded-[var(--radius-radius-md)] bg-[var(--colors-surface)] px-3 py-1 text-xs text-[var(--colors-bg-foreground)]"
            >
              <SwatchDot color={grp.color_hex} />
              <span>
                {grp.color_name || grp.chain_fila} · {grp.spools.map((s) => `S${s.ui_slot}`).join(', ')}
              </span>
            </span>
          ))}
        </div>
      )}
    </section>
  )
}
