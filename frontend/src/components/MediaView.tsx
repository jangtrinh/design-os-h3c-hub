import { useCallback, useEffect, useState } from 'react'
import { Download, Play, RefreshCw } from 'lucide-react'
import type { MediaFile, PrinterSnapshot } from '../types'
import { api } from '../api'
import { SegmentedControl } from './ui'

interface MediaViewProps {
  printer: PrinterSnapshot
  onNotify: (kind: 'ok' | 'warn' | 'err', msg: string) => void
}

function fmtSize(bytes: number) {
  if (!bytes) return '—'
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  return `${Math.round(bytes / 1024)} KB`
}

export function MediaView({ printer, onNotify }: MediaViewProps) {
  const [mediaType, setMediaType] = useState<'timelapse' | 'model'>('timelapse')
  const [files, setFiles] = useState<MediaFile[]>([])
  const [loading, setLoading] = useState(false)
  const [activeVideo, setActiveVideo] = useState<MediaFile | null>(null)

  const loadFiles = useCallback(async () => {
    setLoading(true)
    try {
      const res = await api.getMedia(printer.id, mediaType)
      setFiles(res.files || [])
      if (mediaType === 'timelapse' && res.files?.length) {
        setActiveVideo((cur) => cur ?? res.files[0])
      }
    } catch (e) {
      onNotify('err', e instanceof Error ? e.message : 'Unable to list files')
    } finally {
      setLoading(false)
    }
  }, [printer.id, mediaType, onNotify])

  useEffect(() => {
    void loadFiles()
  }, [loadFiles])

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
          <h1 className="text-[length:var(--typography-font-size-heading)] font-semibold tracking-tight text-[var(--colors-bg-foreground)]">
            Media
          </h1>
          <span className="tnum text-xs text-[var(--colors-muted-foreground)]">
            {printer.camera.tl_internal_free_mb ?? '—'} / {printer.camera.tl_internal_total_mb ?? '—'} MB free
          </span>
        </div>

        <div className="flex items-center gap-2">
          <SegmentedControl<'timelapse' | 'model'>
            ariaLabel="Media category"
            value={mediaType}
            onChange={(next) => {
              setMediaType(next)
              setActiveVideo(null)
            }}
            options={[
              { value: 'timelapse', label: 'Timelapses' },
              { value: 'model', label: 'Models' },
            ]}
          />
          <button
            type="button"
            aria-label="Refresh media files"
            disabled={loading}
            onClick={loadFiles}
            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] text-[var(--colors-bg-foreground)] hover:bg-[var(--colors-surface-hover)] disabled:opacity-45 lg:min-h-[32px] lg:min-w-[32px]"
          >
            <RefreshCw className={`size-3.5 ${loading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {mediaType === 'timelapse' && (
          <section className="space-y-2.5 lg:col-span-5">
            {activeVideo?.stream_url ? (
              <video
                key={activeVideo.path}
                src={activeVideo.stream_url}
                controls
                preload="none"
                className="aspect-video w-full rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-bg-foreground)]"
              />
            ) : (
              <div className="flex aspect-video items-center justify-center rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-surface)] p-6 text-center text-xs text-[var(--colors-muted-foreground)]">
                Select a timelapse to play.
              </div>
            )}
            {activeVideo && (
              <div className="break-all text-xs font-medium text-[var(--colors-bg-foreground)]">
                {activeVideo.name}
              </div>
            )}
          </section>
        )}

        <section className={mediaType === 'timelapse' ? 'lg:col-span-7' : 'lg:col-span-12'}>
          <div className="rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-bg)] p-4">
            {files.length === 0 ? (
              <div className="py-6 text-center text-xs text-[var(--colors-muted-foreground)]">
                {loading ? 'Loading files...' : 'No files found.'}
              </div>
            ) : (
              <div className="divide-y divide-[var(--colors-border-subtle)]">
                {files.map((f) => {
                  const selected = activeVideo?.path === f.path
                  return (
                    <div
                      key={f.path}
                      className={`flex flex-wrap items-center justify-between gap-3 px-2 py-3 text-xs ${
                        selected ? 'bg-[var(--colors-surface)]' : ''
                      }`}
                    >
                      <div className="min-w-0 flex-1">
                        <div className="break-all font-medium text-[var(--colors-bg-foreground)]">{f.name}</div>
                        <div className="tnum mt-0.5 text-xs text-[var(--colors-muted-foreground)]">
                          {fmtSize(f.size)}
                        </div>
                      </div>

                      <div className="flex items-center gap-2">
                        {f.media_type === 'timelapse' && (
                          <button
                            type="button"
                            onClick={() => setActiveVideo(f)}
                            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-3.5 text-xs font-medium text-[var(--colors-bg-foreground)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[32px]"
                          >
                            <Play className="size-3 text-[var(--colors-primary)]" />
                            <span>Play</span>
                          </button>
                        )}
                        {f.stream_url && (
                          <a
                            href={`${f.stream_url}&download=true`}
                            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-3.5 text-xs font-medium text-[var(--colors-bg-foreground)] hover:bg-[var(--colors-surface-hover)] lg:min-h-[32px]"
                          >
                            <Download className="size-3" />
                            <span>Save</span>
                          </a>
                        )}
                      </div>
                    </div>
                  )
                })}
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  )
}
