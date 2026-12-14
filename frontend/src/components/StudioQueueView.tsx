import { useEffect, useState } from 'react'
import { CheckCircle2, Layers, Rocket, ShieldAlert } from 'lucide-react'
import type { PrinterSnapshot, StudioPlate, StudioPlatesResponse } from '../types'
import { api } from '../api'

interface StudioQueueViewProps {
  printer: PrinterSnapshot
  onNotify: (kind: 'ok' | 'warn' | 'err', msg: string) => void
}

export function StudioQueueView({ printer, onNotify }: StudioQueueViewProps) {
  const [products, setProducts] = useState<Array<{ id: string; sku: string; name: string }>>([])
  const [selectedProduct, setSelectedProduct] = useState('nodestack-service-pack-v19')
  const [selectedVariant, setSelectedVariant] = useState<string | undefined>(undefined)
  const [data, setData] = useState<StudioPlatesResponse | null>(null)
  const [launchPlate, setLaunchPlate] = useState<StudioPlate | null>(null)
  const [bedConfirmed, setBedConfirmed] = useState(false)
  const [payloadPreview, setPayloadPreview] = useState<string>('')

  useEffect(() => {
    api.getStudioCatalog().then((c) => setProducts(c.products || [])).catch(() => {})
  }, [])

  useEffect(() => {
    api
      .getStudioPlates(selectedProduct, selectedVariant, printer.id)
      .then((res) => setData(res))
      .catch((e) => onNotify('warn', e instanceof Error ? e.message : 'Unable to load product plates'))
  }, [selectedProduct, selectedVariant, printer.id, printer.last_seen, onNotify])

  const readinessBadge = (st: StudioPlate['readiness']['status']) => {
    if (st === 'ready') return 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
    if (st === 'low_margin' || st === 'needs_refill') return 'border-amber-500/40 bg-amber-500/10 text-amber-300'
    if (st === 'insufficient') return 'border-rose-500/40 bg-rose-500/10 text-rose-300'
    return 'border-slate-700 bg-slate-800 text-slate-300'
  }

  const handleLaunch = async (dryRun: boolean) => {
    if (!launchPlate || !data?.selected_variant) return
    const mapping = launchPlate.readiness.matches.map((m) =>
      m.best_slot !== null ? m.best_slot - 1 : 0,
    )
    try {
      const res = await api.printStudioPlate(printer.id, {
        product_id: data.product_id,
        variant_id: data.selected_variant.id,
        plate_index: launchPlate.plate_index,
        ams_mapping: mapping,
        bed_leveling: true,
        flow_cali: true,
        timelapse: true,
        use_ams: true,
        bed_clear_confirmed: bedConfirmed,
        dry_run: dryRun,
      })
      setPayloadPreview(JSON.stringify(res, null, 2))
      onNotify(
        dryRun ? 'warn' : 'ok',
        dryRun
          ? `Dry-Run generated FTPS + project_file payload for Plate ${launchPlate.plate_index}`
          : `Launched Plate ${launchPlate.plate_index} on ${printer.name}`,
      )
    } catch (e) {
      onNotify('err', e instanceof Error ? e.message : 'Launch blocked')
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#262E3B] bg-[#13171D] p-4">
        <div>
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <Layers className="h-4 w-4 text-emerald-400" /> H3C Print Studio Bridge & Live AMS Readiness
          </div>
          <p className="text-xs text-slate-400">
            Cross-checks every .3mf plate against live AMS 3H stock (RFID + manual overrides) & print-log.md.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <select
            value={selectedProduct}
            onChange={(e) => {
              setSelectedProduct(e.target.value)
              setSelectedVariant(undefined)
            }}
            className="rounded-md border border-[#262E3B] bg-[#0B0D10] px-2.5 py-1.5 text-slate-100"
          >
            {products.map((p) => (
              <option key={p.id} value={p.id}>
                {p.sku} — {p.id}
              </option>
            ))}
          </select>

          {data && data.variants.length > 0 && (
            <select
              value={data.selected_variant?.id || ''}
              onChange={(e) => setSelectedVariant(e.target.value)}
              className="rounded-md border border-[#262E3B] bg-[#0B0D10] px-2.5 py-1.5 text-slate-100"
            >
              {data.variants.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.filename} ({v.size_mb} MB)
                </option>
              ))}
            </select>
          )}
        </div>
      </div>

      {data && (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
          {data.plates.map((plate) => {
            const printed = Boolean(plate.logged_status && plate.logged_status.includes('✅'))
            return (
              <article
                key={plate.plate_index}
                className="flex flex-col justify-between rounded-xl border border-[#262E3B] bg-[#13171D] p-3.5"
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-100">
                        <span className="mono-num rounded bg-[#1A2029] px-1.5 py-0.5 text-[11px] text-emerald-300">
                          P{plate.plate_index}
                        </span>
                        <span>{plate.name}</span>
                      </div>
                      <div className="mono-num mt-1 flex flex-wrap gap-2 text-[11px] text-slate-400">
                        <span>{plate.weight_grams.toFixed(1)} g</span>
                        <span>{plate.prediction_human}</span>
                        <span>{plate.brim}</span>
                      </div>
                    </div>
                    {printed && (
                      <span className="inline-flex shrink-0 items-center gap-1 rounded bg-emerald-500/15 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                        <CheckCircle2 className="h-3 w-3" /> Printed
                      </span>
                    )}
                  </div>

                  <div className="mt-3 flex gap-3">
                    <img
                      src={plate.thumb_url}
                      alt={plate.name}
                      className="h-20 w-20 shrink-0 rounded-lg border border-[#262E3B] bg-[#0B0D10] object-contain"
                    />
                    <div className="min-w-0 flex-1 space-y-1.5 text-[11px]">
                      <span
                        className={`inline-block rounded border px-2 py-0.5 font-medium uppercase ${readinessBadge(
                          plate.readiness.status,
                        )}`}
                      >
                        {plate.readiness.status.replace('_', ' ')}
                      </span>
                      {plate.readiness.matches.map((m, idx) => (
                        <div key={idx} className="flex items-center justify-between gap-1 text-slate-300">
                          <span className="flex items-center gap-1.5 truncate">
                            <span
                              className="h-2.5 w-2.5 shrink-0 rounded-full border border-white/25"
                              style={{ backgroundColor: m.color }}
                            />
                            <span className="mono-num">{m.need_g}g</span>
                          </span>
                          <span className="mono-num text-[10px] text-slate-400">
                            {m.best_slot ? `S${m.best_slot} (${m.best_slot_avail_g ?? '?'}g)` : 'No match'}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>

                <div className="mt-3 flex justify-end border-t border-[#262E3B] pt-2.5">
                  <button
                    onClick={() => {
                      setLaunchPlate(plate)
                      setBedConfirmed(false)
                      setPayloadPreview('')
                    }}
                    className="inline-flex items-center gap-1.5 rounded-md border border-[#262E3B] bg-[#1A2029] px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-emerald-500/50"
                  >
                    <Rocket className="h-3.5 w-3.5 text-emerald-400" />
                    {printer.control_mode === 'read_only_cloud' ? 'Stage / Inspect FTPS Job' : 'Send to Printer'}
                  </button>
                </div>
              </article>
            )
          })}
        </div>
      )}

      {launchPlate && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
          <div className="w-full max-w-lg space-y-3 rounded-xl border border-[#262E3B] bg-[#13171D] p-5">
            <div className="flex items-center gap-2 text-base font-semibold text-slate-100">
              <ShieldAlert className="h-5 w-5 text-amber-400" />
              Stage Plate {launchPlate.plate_index}: {launchPlate.name}
            </div>
            <div className="rounded-lg border border-[#262E3B] bg-[#0B0D10] p-3 text-xs text-slate-300">
              <div>
                3MF: <span className="mono-num text-emerald-300">{data?.selected_variant?.filename}</span>
              </div>
              <div className="mt-1">
                Matched Slots:{' '}
                <span className="mono-num">
                  {launchPlate.readiness.matches
                    .map((m) => `S${m.best_slot ?? '?'} (${m.need_g}g)`)
                    .join(', ')}
                </span>
              </div>
            </div>

            <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/5 p-3 text-xs text-amber-200">
              <input
                type="checkbox"
                checked={bedConfirmed}
                onChange={(e) => setBedConfirmed(e.target.checked)}
                className="accent-emerald-500"
              />
              <span>I confirm the Textured PEI build plate is cleared and washed/clean.</span>
            </label>

            {payloadPreview && (
              <pre className="mono-num max-h-44 overflow-auto rounded border border-[#262E3B] bg-[#0B0D10] p-2 text-[11px] text-emerald-300">
                {payloadPreview}
              </pre>
            )}

            <div className="flex justify-end gap-2 pt-1">
              <button
                onClick={() => setLaunchPlate(null)}
                className="rounded border border-[#262E3B] px-3 py-1.5 text-xs text-slate-300"
              >
                Close
              </button>
              <button
                onClick={() => handleLaunch(true)}
                className="rounded border border-[#262E3B] bg-[#1A2029] px-3 py-1.5 text-xs font-medium text-slate-200"
              >
                Dry-Run Payload
              </button>
              <button
                disabled={!bedConfirmed || printer.control_mode === 'read_only_cloud'}
                onClick={() => handleLaunch(false)}
                className="rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-40"
              >
                Upload FTPS & Start Print
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
