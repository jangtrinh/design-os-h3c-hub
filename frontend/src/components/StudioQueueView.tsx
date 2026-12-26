import { useEffect, useState } from 'react'
import { Check, Rocket } from 'lucide-react'
import type { PrinterSnapshot, StudioPlate, StudioPlatesResponse } from '../types'
import { api } from '../api'
import { DsDialog, DsSelect, StatusDot, SwatchDot, type StatusKind } from './ui'

interface StudioQueueViewProps {
  printer: PrinterSnapshot
  onNotify: (kind: 'ok' | 'warn' | 'err', msg: string) => void
}

function mapReadiness(plate: StudioPlate): { kind: StatusKind; label: string } {
  if (plate.logged_status && plate.logged_status.includes('\u2705')) {
    return { kind: 'ok', label: 'Printed' }
  }
  switch (plate.readiness.status) {
    case 'ready':
      return { kind: 'ok', label: 'Ready' }
    case 'low_margin':
      return { kind: 'warn', label: 'Low margin' }
    case 'needs_refill':
      return { kind: 'warn', label: 'Needs refill' }
    case 'insufficient':
      return { kind: 'err', label: 'Insufficient' }
    default:
      return { kind: 'idle', label: 'Unknown' }
  }
}

function missingFilament(plate: StudioPlate): string {
  const missing = plate.readiness.matches.filter((m) => m.best_slot === null).map((m) => m.color_name)
  return missing.length ? `No PETG ${missing.join(', ')} loaded` : 'AMS slots unknown'
}

export function StudioQueueView({ printer, onNotify }: StudioQueueViewProps) {
  const [products, setProducts] = useState<Array<{ id: string; sku: string; name: string }>>([])
  const [catalogLoaded, setCatalogLoaded] = useState(false)
  const [studioConfigured, setStudioConfigured] = useState<boolean | undefined>(undefined)
  const [selectedProduct, setSelectedProduct] = useState('nodestack-service-pack-v19')
  const [selectedVariant, setSelectedVariant] = useState<string | undefined>(undefined)
  const [data, setData] = useState<StudioPlatesResponse | null>(null)
  const [launchIndex, setLaunchIndex] = useState<number | null>(null)
  const [bedConfirmed, setBedConfirmed] = useState(false)
  const [payloadPreview, setPayloadPreview] = useState<string>('')

  useEffect(() => {
    let active = true
    api
      .getStudioCatalog()
      .then((c) => {
        if (!active) return
        const list = c.products || []
        setProducts(list)
        setStudioConfigured(c.studio_configured)
        if (list.length > 0) {
          setSelectedProduct((cur) => (list.some((p) => p.id === cur) ? cur : list[0].id))
        }
        setCatalogLoaded(true)
      })
      .catch(() => {
        if (!active) return
        setStudioConfigured(false)
        setCatalogLoaded(true)
      })
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    if (!catalogLoaded) return
    let active = true
    api
      .getStudioPlates(selectedProduct, selectedVariant, printer.id)
      .then((res) => {
        if (!active) return
        setData(res)
      })
      .catch((e) => {
        if (!active) return
        if (studioConfigured === false || products.length === 0) {
          setData({
            studio_configured: false,
            product_id: selectedProduct,
            sku: '',
            version: '',
            variants: [],
            selected_variant: null,
            plates: [],
          })
          return
        }
        onNotify('warn', e instanceof Error ? e.message : 'Unable to load product plates')
      })
    return () => {
      active = false
    }
  }, [
    catalogLoaded,
    studioConfigured,
    products.length,
    selectedProduct,
    selectedVariant,
    printer.id,
    printer.last_seen,
    onNotify,
  ])

  const isStudioEmpty = Boolean(
    (data && data.studio_configured === false) ||
      (products.length === 0 && data && data.plates.length === 0),
  )

  const launchPlate = data?.plates.find((p) => p.plate_index === launchIndex) ?? null

  const handleLaunch = async (dryRun: boolean) => {
    if (!launchPlate?.ams_mapping || !data?.selected_variant) return
    try {
      const res = await api.printStudioPlate(printer.id, {
        product_id: data.product_id,
        variant_id: data.selected_variant.id,
        plate_index: launchPlate.plate_index,
        ams_mapping: launchPlate.ams_mapping,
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
          ? `Dry-Run generated payload for Plate ${launchPlate.plate_index}`
          : `Launched Plate ${launchPlate.plate_index} on ${printer.name}`,
      )
    } catch (e) {
      onNotify('err', e instanceof Error ? e.message : 'Launch blocked')
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <h1 className="text-[length:var(--typography-font-size-heading)] font-semibold tracking-tight text-[var(--colors-bg-foreground)]">
          Queue
        </h1>

        {!isStudioEmpty && (products.length > 0 || (data && data.plates.length > 0)) && (
          <div className="grid w-full grid-cols-1 gap-2.5 sm:w-auto sm:grid-cols-2">
            <DsSelect
              label="Product"
              value={selectedProduct}
              options={
                products.length
                  ? products.map((p) => ({ value: p.id, label: `${p.sku} — ${p.id}` }))
                  : [{ value: selectedProduct, label: selectedProduct }]
              }
              onChange={(val) => {
                setSelectedProduct(val)
                setSelectedVariant(undefined)
              }}
              className="sm:w-56"
            />

            {data && data.variants.length > 0 && (
              <DsSelect
                label="3MF Variant"
                value={data.selected_variant?.id || data.variants[0].id}
                options={data.variants.map((v) => ({
                  value: v.id,
                  label: `${v.filename} (${v.size_mb} MB)`,
                }))}
                onChange={(val) => setSelectedVariant(val)}
                className="sm:w-64"
              />
            )}
          </div>
        )}
      </div>

      {isStudioEmpty ? (
        <div className="rounded-[var(--radius-radius-lg)] bg-[var(--colors-surface)] p-6 text-sm text-[var(--colors-muted-foreground)]">
          No local 3MF studio library attached. Set BAMBU_STUDIO_REPO to a folder containing CATALOG.json to stage multi-plate projects here — telemetry, controls, and media work normally without it.
        </div>
      ) : (
        data && (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
            {data.plates.map((plate) => {
              const st = mapReadiness(plate)
              return (
                <article
                  key={plate.plate_index}
                  className="flex flex-col justify-between rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-bg)] p-4"
                >
                  <div className="space-y-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <h2 className="tnum break-words text-sm font-semibold text-[var(--colors-bg-foreground)]">
                          P{plate.plate_index} · {plate.name}
                        </h2>
                        <div className="tnum mt-0.5 text-xs text-[var(--colors-muted-foreground)]">
                          {plate.weight_grams.toFixed(1)} g · {plate.prediction_human} · {plate.brim}
                        </div>
                      </div>
                      <StatusDot kind={st.kind} label={st.label} className="shrink-0" />
                    </div>

                    <div className="flex items-start gap-3">
                      <img
                        src={plate.thumb_url}
                        alt={plate.name}
                        className="size-20 shrink-0 rounded-[var(--radius-radius-md)] bg-[var(--colors-surface)] object-contain"
                      />
                      <div className="min-w-0 flex-1 space-y-1.5 text-xs">
                        {plate.readiness.matches.map((m, idx) => (
                          <div key={idx} className="flex items-center justify-between gap-2">
                            <span className="flex items-center gap-1.5 text-[var(--colors-bg-foreground)]">
                              <SwatchDot color={m.color} />
                              <span className="tnum">{m.need_g}g</span>
                            </span>
                            <span className="tnum text-[var(--colors-muted-foreground)]">
                              {m.best_slot ? `S${m.best_slot} · ${m.best_slot_avail_g ?? '?'}g` : 'No match'}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>

                  <div className="mt-4 flex justify-end border-t border-[var(--colors-border-subtle)] pt-3">
                    <button
                      type="button"
                      onClick={() => {
                        setLaunchIndex(plate.plate_index)
                        setBedConfirmed(false)
                        setPayloadPreview('')
                      }}
                      className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-surface)] px-3.5 text-xs font-medium text-[var(--colors-bg-foreground)] transition-[background-color] duration-100 hover:bg-[var(--colors-surface-hover)] lg:min-h-[32px]"
                    >
                      <Rocket className="size-3.5 text-[var(--colors-primary)]" />
                      <span>{printer.control_mode === 'read_only_cloud' ? 'Stage' : 'Print'}</span>
                    </button>
                  </div>
                </article>
              )
            })}
          </div>
        )
      )}

      <DsDialog
        open={Boolean(launchPlate)}
        title={launchPlate ? `Stage P${launchPlate.plate_index}: ${launchPlate.name}` : 'Stage Plate'}
        onClose={() => setLaunchIndex(null)}
      >
        {launchPlate && (
          <div className="space-y-4">
            <div className="space-y-1 rounded-[var(--radius-radius-lg)] bg-[var(--colors-surface)] p-4 text-xs text-[var(--colors-bg-foreground)]">
              <div className="break-all font-medium">{data?.selected_variant?.filename}</div>
              <div className="tnum text-[var(--colors-muted-foreground)]">
                Slots:{' '}
                {launchPlate.readiness.matches
                  .map((m) => `S${m.best_slot ?? '?'} (${m.need_g}g)`)
                  .join(', ')}
              </div>
              {!launchPlate.ams_mapping && (
                <div role="status" className="pt-1">
                  <StatusDot kind="err" label={missingFilament(launchPlate)} />
                </div>
              )}
            </div>

            <button
              type="button"
              role="checkbox"
              aria-checked={bedConfirmed}
              onClick={() => setBedConfirmed((v) => !v)}
              className="flex min-h-[44px] w-full items-center gap-3 rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-4 py-2.5 text-left text-xs text-[var(--colors-bg-foreground)] hover:bg-[var(--colors-surface-hover)]"
            >
              <span
                className={`flex size-5 shrink-0 items-center justify-center rounded-[var(--radius-radius-sm)] border ${
                  bedConfirmed
                    ? 'border-[var(--colors-primary)] bg-[var(--colors-primary)] text-[var(--colors-primary-foreground)]'
                    : 'border-[var(--colors-border-strong)] bg-[var(--colors-bg)]'
                }`}
              >
                {bedConfirmed && <Check className="size-3.5" />}
              </span>
              <span>Build plate is cleared and washed.</span>
            </button>

            {payloadPreview && (
              <pre className="tnum max-h-44 overflow-auto rounded-[var(--radius-radius-lg)] bg-[var(--colors-surface)] p-4 text-xs text-[var(--colors-bg-foreground)]">
                {payloadPreview}
              </pre>
            )}

            <div className="flex flex-wrap justify-end gap-2">
              <button
                type="button"
                onClick={() => setLaunchIndex(null)}
                className="min-h-[44px] rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-4 text-xs font-medium text-[var(--colors-bg-foreground)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[34px]"
              >
                Close
              </button>
              <button
                type="button"
                disabled={!launchPlate.ams_mapping}
                onClick={() => handleLaunch(true)}
                className="min-h-[44px] rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-surface)] px-4 text-xs font-medium text-[var(--colors-bg-foreground)] hover:bg-[var(--colors-surface-hover)] disabled:cursor-not-allowed disabled:opacity-45 lg:min-h-[34px]"
              >
                Dry-Run
              </button>
              <button
                type="button"
                disabled={!launchPlate.ams_mapping || !bedConfirmed || printer.control_mode === 'read_only_cloud'}
                onClick={() => handleLaunch(false)}
                className="min-h-[44px] rounded-[var(--radius-radius-md)] bg-[var(--colors-primary)] px-4 text-xs font-medium text-[var(--colors-primary-foreground)] hover:bg-[var(--colors-primary-hover)] disabled:cursor-not-allowed disabled:opacity-45 lg:min-h-[34px]"
              >
                Start Print
              </button>
            </div>
          </div>
        )}
      </DsDialog>
    </div>
  )
}
