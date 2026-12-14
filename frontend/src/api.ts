import { useCallback, useEffect, useState } from 'react'
import type {
  AuditEntry,
  CameraStatus,
  CommandResult,
  MediaFile,
  OnboardingDiscoverResponse,
  PrinterSnapshot,
  PrintLogRow,
  StudioPlatesResponse,
  TelemetrySample,
  TestConnectionResponse,
} from './types'

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    ...init,
  })
  const text = await res.text()
  const data = text ? JSON.parse(text) : {}
  if (!res.ok) {
    const err = new Error(
      data?.message || data?.detail?.message || data?.detail || `HTTP ${res.status}`,
    ) as Error & { status?: number; body?: Record<string, unknown> }
    err.status = res.status
    err.body = data
    throw err
  }
  return data as T
}

export const api = {
  getPrinters: () => requestJson<{ printers: PrinterSnapshot[] }>('/api/printers'),
  discoverPrinters: () =>
    requestJson<OnboardingDiscoverResponse>('/api/onboarding/discover'),
  testConnection: (body: {
    ip: string
    model?: string
    serial?: string
    access_code?: string
    import_id?: string
  }) =>
    requestJson<TestConnectionResponse>('/api/onboarding/test-connection', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  addPrinter: (body: {
    id?: string
    name: string
    model: string
    ip: string
    serial?: string
    cred_source: string
    access_code?: string
    import_id?: string
  }) =>
    requestJson<{ printer: PrinterSnapshot }>('/api/printers', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  refreshPrinter: (id: string) =>
    requestJson<{ printer: PrinterSnapshot }>(`/api/printers/${encodeURIComponent(id)}/refresh`, {
      method: 'POST',
    }),
  getHistory: (id: string, hours = 6) =>
    requestJson<{ samples: TelemetrySample[] }>(
      `/api/printers/${encodeURIComponent(id)}/history?hours=${hours}`,
    ),
  sendCommand: (
    id: string,
    action: string,
    params: Record<string, unknown> = {},
    dryRun = false,
  ) =>
    requestJson<CommandResult>(`/api/printers/${encodeURIComponent(id)}/command`, {
      method: 'POST',
      body: JSON.stringify({ action, params, dry_run: dryRun }),
    }),
  getAudit: (id: string, limit = 50) =>
    requestJson<{ entries: AuditEntry[] }>(
      `/api/printers/${encodeURIComponent(id)}/audit?limit=${limit}`,
    ),
  setManualSpool: (
    id: string,
    body: { ams_id: string; ui_slot: number; remain_g: number; total_g?: number; note?: string },
  ) =>
    requestJson<{ printer: PrinterSnapshot }>(
      `/api/printers/${encodeURIComponent(id)}/spools/manual`,
      { method: 'PUT', body: JSON.stringify(body) },
    ),
  getCameraStatus: (id: string) =>
    requestJson<CameraStatus>(`/api/printers/${encodeURIComponent(id)}/camera/status`),
  getMedia: (id: string, mediaType: 'timelapse' | 'model') =>
    requestJson<{ files: MediaFile[] }>(
      `/api/printers/${encodeURIComponent(id)}/media?media_type=${mediaType}`,
    ),
  getStudioCatalog: () =>
    requestJson<{
      studio_configured?: boolean
      products: Array<{ id: string; sku: string; name: string }>
    }>('/api/studio/catalog'),
  getStudioPlates: (product: string, variant?: string, printerId = 'h3c-main') => {
    const q = new URLSearchParams({ product, printer_id: printerId })
    if (variant) q.set('variant', variant)
    return requestJson<StudioPlatesResponse>(`/api/studio/plates?${q.toString()}`)
  },
  getPrintLog: (limit = 40) =>
    requestJson<{ rows: PrintLogRow[] }>(`/api/studio/print-log?limit=${limit}`),
  printStudioPlate: (
    printerId: string,
    body: {
      product_id: string
      variant_id: string
      plate_index: number
      ams_mapping: number[]
      bed_leveling: boolean
      flow_cali: boolean
      timelapse: boolean
      use_ams: boolean
      bed_clear_confirmed: boolean
      dry_run: boolean
    },
  ) =>
    requestJson<CommandResult>(
      `/api/printers/${encodeURIComponent(printerId)}/print-studio-plate`,
      { method: 'POST', body: JSON.stringify(body) },
    ),
}

export function useHubSocket() {
  const [printers, setPrinters] = useState<PrinterSnapshot[]>([])
  const [wsConnected, setWsConnected] = useState(false)
  const [loading, setLoading] = useState(true)

  const reloadRest = useCallback(async () => {
    try {
      const data = await api.getPrinters()
      setPrinters(data.printers)
    } catch {
      // ignore transient error
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void reloadRest()

    let ws: WebSocket | null = null
    let closed = false
    let retryTimer: number | null = null
    let pingTimer: number | null = null

    const connect = () => {
      if (closed) return
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
      const url = `${proto}//${window.location.host}/ws`
      ws = new WebSocket(url)

      ws.onopen = () => {
        setWsConnected(true)
        pingTimer = window.setInterval(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send('ping')
          }
        }, 15000)
      }

      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data)
          if (msg.type === 'initial_state' && Array.isArray(msg.printers)) {
            setPrinters(msg.printers)
            setLoading(false)
          } else if (msg.type === 'printer_state' && msg.printer) {
            const updated: PrinterSnapshot = msg.printer
            setPrinters((prev) => {
              const idx = prev.findIndex((p) => p.id === updated.id)
              if (idx === -1) return [...prev, updated]
              const next = [...prev]
              next[idx] = updated
              return next
            })
            setLoading(false)
          }
        } catch {
          // ignore malformed frame
        }
      }

      ws.onclose = () => {
        setWsConnected(false)
        if (pingTimer) window.clearInterval(pingTimer)
        if (!closed) {
          retryTimer = window.setTimeout(connect, 2500)
        }
      }
    }

    connect()
    return () => {
      closed = true
      if (retryTimer) window.clearTimeout(retryTimer)
      if (pingTimer) window.clearInterval(pingTimer)
      if (ws) ws.close()
    }
  }, [reloadRest])

  return { printers, wsConnected, loading, reloadRest }
}
