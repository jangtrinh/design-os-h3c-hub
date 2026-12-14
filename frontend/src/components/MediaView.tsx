import { useCallback, useEffect, useState } from 'react'
import { Download, Film, FolderArchive, Play, RefreshCw } from 'lucide-react'
import type { MediaFile, PrinterSnapshot } from '../types'
import { api } from '../api'

interface MediaViewProps {
  printer: PrinterSnapshot
  onNotify: (kind: 'ok' | 'warn' | 'err', msg: string) => void
}

function fmtSize(bytes: number) {
  if (!bytes) return '—'
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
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
      if (mediaType === 'timelapse' && res.files?.length && !activeVideo) {
        setActiveVideo(res.files[0])
      }
    } catch (e) {
      onNotify('err', e instanceof Error ? e.message : 'TCP 6000 listing failed')
    } finally {
      setLoading(false)
    }
  }, [printer.id, mediaType, onNotify, activeVideo])

  useEffect(() => {
    void loadFiles()
  }, [printer.id, mediaType])

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#262E3B] bg-[#13171D] p-4">
        <div>
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <Film className="h-4 w-4 text-emerald-400" /> Internal Storage & Timelapse Explorer (TCP 6000)
          </div>
          <p className="mono-num text-xs text-slate-400">
            Internal free: {printer.camera.tl_internal_free_mb ?? '—'} MB /{' '}
            {printer.camera.tl_internal_total_mb ?? '—'} MB · Works in both Cloud & LAN mode
          </p>
        </div>

        <div className="flex items-center gap-2 text-xs">
          <button
            onClick={() => {
              setMediaType('timelapse')
              setActiveVideo(null)
            }}
            className={`inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 font-medium ${
              mediaType === 'timelapse'
                ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-300'
                : 'border-[#262E3B] bg-[#0B0D10] text-slate-300'
            }`}
          >
            <Film className="h-3.5 w-3.5" /> Timelapses (.mp4)
          </button>
          <button
            onClick={() => {
              setMediaType('model')
              setActiveVideo(null)
            }}
            className={`inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 font-medium ${
              mediaType === 'model'
                ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-300'
                : 'border-[#262E3B] bg-[#0B0D10] text-slate-300'
            }`}
          >
            <FolderArchive className="h-3.5 w-3.5" /> Cached 3MF Models
          </button>
          <button
            onClick={loadFiles}
            disabled={loading}
            className="inline-flex items-center gap-1 rounded-md border border-[#262E3B] bg-[#1A2029] px-2.5 py-1.5 text-slate-200"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {mediaType === 'timelapse' && (
          <section className="rounded-xl border border-[#262E3B] bg-[#13171D] p-4 lg:col-span-5">
            <div className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
              Inline Player {activeVideo ? `— ${activeVideo.name}` : ''}
            </div>
            {activeVideo?.stream_url ? (
              <video
                key={activeVideo.path}
                src={activeVideo.stream_url}
                controls
                className="aspect-video w-full rounded-lg border border-[#262E3B] bg-black"
              />
            ) : (
              <div className="flex aspect-video items-center justify-center rounded-lg border border-[#262E3B] bg-[#0B0D10] text-xs text-slate-500">
                Select a timelapse .mp4 on the right to download via TCP 6000 & play.
              </div>
            )}
          </section>
        )}

        <section
          className={`rounded-xl border border-[#262E3B] bg-[#13171D] p-4 ${
            mediaType === 'timelapse' ? 'lg:col-span-7' : 'lg:col-span-12'
          }`}
        >
          <div className="mb-2 flex items-center justify-between text-xs text-slate-400">
            <span>
              {loading ? 'Querying printer over TCP 6000...' : `${files.length} files found`}
            </span>
          </div>
          <div className="max-h-[460px] divide-y divide-[#262E3B]/70 overflow-auto rounded-lg border border-[#262E3B] bg-[#0B0D10]">
            {files.map((f) => (
              <div
                key={f.path}
                className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs hover:bg-[#13171D]"
              >
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium text-slate-200">{f.name}</div>
                  <div className="mono-num text-[10px] text-slate-500">
                    {fmtSize(f.size)} · {f.storage} · {f.path}
                  </div>
                </div>
                <div className="flex items-center gap-1.5">
                  {f.media_type === 'timelapse' && (
                    <button
                      onClick={() => setActiveVideo(f)}
                      className="inline-flex items-center gap-1 rounded border border-emerald-500/40 bg-emerald-500/10 px-2 py-1 text-[11px] text-emerald-300 hover:bg-emerald-500/20"
                    >
                      <Play className="h-3 w-3" /> Play
                    </button>
                  )}
                  {f.stream_url && (
                    <a
                      href={`${f.stream_url}&download=true`}
                      className="inline-flex items-center gap-1 rounded border border-[#262E3B] bg-[#1A2029] px-2 py-1 text-[11px] text-slate-300 hover:text-white"
                    >
                      <Download className="h-3 w-3" /> Save
                    </a>
                  )}
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  )
}
