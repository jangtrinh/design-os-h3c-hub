import { useCallback, useEffect, useId, useState, type FormEvent } from 'react'
import { RefreshCw } from 'lucide-react'
import type { DiscoveredPrinter, PrinterSnapshot, TestConnectionResponse } from '../types'
import { api } from '../api'
import { DsSelect, StatusDot, type StatusKind } from './ui'

export interface OnboardingViewProps {
  variant: 'page' | 'dialog'
  hasExistingPrinter?: boolean
  onConnected: (printer: PrinterSnapshot) => void
  onCancel?: () => void
  onNotify: (kind: 'ok' | 'warn' | 'err', message: string) => void
}

const MODEL_OPTIONS: Array<{ value: string; label: string }> = [
  { value: 'H3C', label: 'H2D / H3C' },
  { value: 'X1C', label: 'X1C' },
  { value: 'P1S', label: 'P1S' },
  { value: 'P1P', label: 'P1P' },
  { value: 'A1', label: 'A1' },
  { value: 'A1M', label: 'A1 Mini' },
]

function normalizeModel(rawModel: string): string {
  const upper = rawModel.trim().toUpperCase()
  if (upper === 'H2D' || upper === 'H2DPRO' || upper === 'H3C') return 'H3C'
  if (upper === 'A1MINI' || upper === 'A1M') return 'A1M'
  if (MODEL_OPTIONS.some((opt) => opt.value === upper)) return upper
  return 'H3C'
}

function mapTestStatus(status: TestConnectionResponse['status']): StatusKind {
  if (status === 'connected') return 'ok'
  if (status === 'missing_credentials' || status === 'serial_mismatch') return 'warn'
  return 'err'
}

export function OnboardingView({
  variant,
  hasExistingPrinter = false,
  onConnected,
  onCancel,
  onNotify,
}: OnboardingViewProps) {
  const [scanning, setScanning] = useState(false)
  const [candidates, setCandidates] = useState<DiscoveredPrinter[]>([])
  const [activeIps, setActiveIps] = useState<string[]>([])
  const [importId, setImportId] = useState<string | null>(null)
  const [overrideCredentials, setOverrideCredentials] = useState(false)

  const [model, setModel] = useState('H3C')
  const [name, setName] = useState('')
  const [ip, setIp] = useState('')
  const [serial, setSerial] = useState('')
  const [accessCode, setAccessCode] = useState('')
  const [showCode, setShowCode] = useState(false)

  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState<TestConnectionResponse | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const nameId = useId()
  const ipId = useId()
  const serialId = useId()
  const codeId = useId()

  const runScan = useCallback(async (notifyOnError = false) => {
    setScanning(true)
    try {
      const res = await api.discoverPrinters()
      setCandidates(res.candidates || [])
      setActiveIps(res.active_studio_ips || [])
    } catch (e) {
      if (notifyOnError) {
        onNotify('err', e instanceof Error ? e.message : 'Network discovery failed')
      }
    } finally {
      setScanning(false)
    }
  }, [onNotify])

  useEffect(() => {
    void runScan(false)
  }, [runScan])

  const useImportedCreds = Boolean(importId && !overrideCredentials)

  const handleSelectCandidate = (c: DiscoveredPrinter) => {
    setModel(normalizeModel(c.model))
    setName(c.name)
    setIp(c.ip)
    setImportId(c.import_id || null)
    if (c.has_access_code) {
      setOverrideCredentials(false)
    }
    setTestResult(null)
  }

  const handleTestConnection = async () => {
    const cleanIp = ip.trim()
    if (!cleanIp) {
      setTestResult({
        ok: false,
        status: 'invalid_ip',
        message: 'Enter a valid IPv4 address (e.g. 192.168.1.50).',
      })
      return
    }
    setTesting(true)
    try {
      const res = await api.testConnection({
        ip: cleanIp,
        model,
        ...(useImportedCreds && importId
          ? { import_id: importId }
          : { serial: serial.trim(), access_code: accessCode.trim() }),
      })
      setTestResult(res)
    } catch (e) {
      setTestResult({
        ok: false,
        status: 'unreachable',
        message: e instanceof Error ? e.message : 'Connection probe failed.',
      })
    } finally {
      setTesting(false)
    }
  }

  const handleSubmit = async (ev: FormEvent) => {
    ev.preventDefault()
    const cleanName = name.trim()
    const cleanIp = ip.trim()
    if (!cleanName || !cleanIp) return

    setSubmitting(true)
    try {
      const res = await api.addPrinter({
        name: cleanName,
        model,
        ip: cleanIp,
        cred_source: useImportedCreds ? 'bambu_studio_conf' : 'custom',
        ...(useImportedCreds && importId
          ? { import_id: importId }
          : { serial: serial.trim(), access_code: accessCode.trim() }),
      })
      onNotify('ok', `Connected ${res.printer.name}.`)
      onConnected(res.printer)
    } catch (e) {
      onNotify('err', e instanceof Error ? e.message : 'Failed to connect printer')
    } finally {
      setSubmitting(false)
    }
  }

  const telemetryParts: string[] = []
  if (testResult) {
    if (testResult.control_mode) {
      telemetryParts.push(
        testResult.control_mode === 'unlocked_lan_dev'
          ? 'LAN Dev'
          : testResult.control_mode === 'read_only_cloud'
            ? 'Cloud Read-Only'
            : testResult.control_mode,
      )
    }
    if (testResult.gcode_state) telemetryParts.push(testResult.gcode_state)
    if (testResult.nozzle_c !== null && testResult.nozzle_c !== undefined) {
      telemetryParts.push(`Nozzle ${testResult.nozzle_c}°C`)
    }
    if (testResult.bed_c !== null && testResult.bed_c !== undefined) {
      telemetryParts.push(`Bed ${testResult.bed_c}°C`)
    }
  }

  const extraActiveIps = activeIps.filter(
    (detectedIp) => !candidates.some((c) => c.ip === detectedIp),
  )

  const body = (
    <>
      {variant === 'page' && (
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-[length:var(--typography-font-size-heading)] font-semibold tracking-tight text-[var(--colors-bg-foreground)]">
              Connect your Bambu printer
            </h1>
            <p className="mt-1 text-xs text-[var(--colors-muted-foreground)]">
              {hasExistingPrinter
                ? 'Add another printer on your local network.'
                : 'Pair a printer via LAN discovery or manual credentials.'}
            </p>
          </div>
          {onCancel && (
            <button
              type="button"
              onClick={onCancel}
              className="min-h-[44px] rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-surface)] px-4 text-xs font-medium text-[var(--colors-bg-foreground)] transition-[background-color] duration-100 hover:bg-[var(--colors-surface-hover)] lg:min-h-[38px]"
            >
              Back to Hub
            </button>
          )}
        </div>
      )}

      {/* Discovered Printers */}
      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-xs font-semibold text-[var(--colors-bg-foreground)]">
            Discovered Printers
          </h2>
          <button
            type="button"
            disabled={scanning}
            onClick={() => void runScan(true)}
            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-surface)] px-3.5 text-xs font-medium text-[var(--colors-bg-foreground)] transition-[background-color] duration-100 hover:bg-[var(--colors-surface-hover)] disabled:cursor-not-allowed disabled:opacity-45 lg:min-h-[38px]"
          >
            <RefreshCw className={`size-3.5 ${scanning ? 'animate-spin' : ''}`} />
            <span>{scanning ? 'Scanning...' : 'Scan LAN & Slicer'}</span>
          </button>
        </div>

        {candidates.length > 0 ? (
          <div
            className={
              variant === 'page'
                ? 'rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-bg)] p-4 sm:p-5'
                : 'border-y border-[var(--colors-border-subtle)]'
            }
          >
            <div
              className={
                variant === 'page'
                  ? 'divide-y divide-[var(--colors-border)]'
                  : 'divide-y divide-[var(--colors-border-subtle)]'
              }
            >
              {candidates.map((c, idx) => {
                const isSelected = Boolean(c.import_id && importId === c.import_id)
                return (
                  <div
                    key={`${c.import_id || c.ip || c.source}-${idx}`}
                    className={
                      variant === 'page'
                        ? 'flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0'
                        : 'flex flex-wrap items-center justify-between gap-3 py-3'
                    }
                  >
                    <div className="min-w-0 flex-1 space-y-0.5">
                      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                        <span className="break-words text-sm font-semibold text-[var(--colors-bg-foreground)]">
                          {c.name}
                        </span>
                        <span className="text-xs text-[var(--colors-muted-foreground)]">
                          {c.model} · {c.source}
                        </span>
                      </div>
                      <div className="tnum break-all text-xs text-[var(--colors-muted-foreground)]">
                        {c.ip || 'IP pending'} · {c.serial_masked}
                      </div>
                    </div>
                    <button
                      type="button"
                      aria-pressed={isSelected}
                      onClick={() => handleSelectCandidate(c)}
                      className={`min-h-[44px] shrink-0 rounded-[var(--radius-radius-md)] border px-3.5 text-xs font-medium transition-[background-color,color,border-color] duration-100 lg:min-h-[38px] ${
                        isSelected
                          ? 'border-[var(--colors-primary)] bg-[var(--colors-primary)] text-[var(--colors-primary-foreground)]'
                          : 'border-[var(--colors-border)] bg-[var(--colors-bg)] text-[var(--colors-bg-foreground)] hover:bg-[var(--colors-surface-hover)]'
                      }`}
                    >
                      Select
                    </button>
                  </div>
                )
              })}
            </div>
          </div>
        ) : (
          <div
            className={
              variant === 'page'
                ? 'rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-5 py-4 text-xs text-[var(--colors-muted-foreground)]'
                : 'border-y border-[var(--colors-border-subtle)] py-3 text-xs text-[var(--colors-muted-foreground)]'
            }
          >
            {scanning
              ? 'Scanning local slicer configs and LAN announcements...'
              : 'No printers detected automatically. Enter your printer details below.'}
          </div>
        )}

        {extraActiveIps.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            {extraActiveIps.map((detectedIp) => (
              <button
                key={detectedIp}
                type="button"
                onClick={() => {
                  setIp(detectedIp)
                  setTestResult(null)
                }}
                className="tnum min-h-[44px] rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-surface)] px-3.5 text-xs font-medium text-[var(--colors-bg-foreground)] transition-[background-color] duration-100 hover:bg-[var(--colors-surface-hover)] lg:min-h-[38px]"
              >
                Use {detectedIp}
              </button>
            ))}
          </div>
        )}
      </section>

      {/* Touchscreen Cheat Strip */}
      <div
        className={
          variant === 'page'
            ? 'grid grid-cols-1 gap-3 rounded-[var(--radius-radius-lg)] bg-[var(--colors-surface)] p-5 sm:grid-cols-3'
            : 'grid grid-cols-1 gap-3 border-y border-[var(--colors-border-subtle)] py-3 sm:grid-cols-3'
        }
      >
        <div>
          <div className="text-xs font-semibold text-[var(--colors-bg-foreground)]">LAN IP</div>
          <div className="mt-0.5 text-xs text-[var(--colors-muted-foreground)]">
            Settings → Network → Wi-Fi
          </div>
        </div>
        <div>
          <div className="text-xs font-semibold text-[var(--colors-bg-foreground)]">Access Code</div>
          <div className="mt-0.5 text-xs text-[var(--colors-muted-foreground)]">
            Settings → Network → Access Code
          </div>
        </div>
        <div>
          <div className="text-xs font-semibold text-[var(--colors-bg-foreground)]">Serial</div>
          <div className="mt-0.5 text-xs text-[var(--colors-muted-foreground)]">
            Settings → Device → Device Info
          </div>
        </div>
      </div>

      {/* Connection Form */}
      <form
        onSubmit={handleSubmit}
        className={
          variant === 'page'
            ? 'space-y-4 rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-bg)] p-5 sm:p-6'
            : 'space-y-4'
        }
      >
        <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
          <DsSelect
            label="Model"
            value={model}
            options={MODEL_OPTIONS}
            onChange={(nextModel) => {
              setModel(nextModel)
              setTestResult(null)
            }}
          />

          <div>
            <label
              htmlFor={nameId}
              className="mb-1 block text-xs font-medium text-[var(--colors-muted-foreground)]"
            >
              Display Name
            </label>
            <input
              id={nameId}
              required
              autoComplete="off"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Workshop H3C"
              className="min-h-[44px] w-full rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-3.5 text-base text-[var(--colors-bg-foreground)] lg:min-h-[38px] lg:text-sm"
            />
          </div>

          <div className="sm:col-span-2">
            <label
              htmlFor={ipId}
              className="mb-1 block text-xs font-medium text-[var(--colors-muted-foreground)]"
            >
              LAN IP
            </label>
            <input
              id={ipId}
              required
              inputMode="decimal"
              autoComplete="off"
              value={ip}
              onChange={(e) => {
                setIp(e.target.value)
                setTestResult(null)
              }}
              placeholder="192.168.1.50"
              className="tnum min-h-[44px] w-full rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-3.5 text-base text-[var(--colors-bg-foreground)] lg:min-h-[38px] lg:text-sm"
            />
          </div>

          {useImportedCreds ? (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--colors-border-subtle)] pt-3 sm:col-span-2">
              <span className="text-xs text-[var(--colors-bg-foreground)]">
                Credentials imported from Bambu Studio / OrcaSlicer.
              </span>
              <button
                type="button"
                onClick={() => {
                  setOverrideCredentials(true)
                  setTestResult(null)
                }}
                className="min-h-[44px] rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-surface)] px-3.5 text-xs font-medium text-[var(--colors-bg-foreground)] transition-[background-color] duration-100 hover:bg-[var(--colors-surface-hover)] lg:min-h-[38px]"
              >
                Enter manually
              </button>
            </div>
          ) : (
            <>
              <div>
                <label
                  htmlFor={serialId}
                  className="mb-1 block text-xs font-medium text-[var(--colors-muted-foreground)]"
                >
                  Serial
                </label>
                <input
                  id={serialId}
                  autoComplete="off"
                  value={serial}
                  onChange={(e) => {
                    setSerial(e.target.value)
                    setTestResult(null)
                  }}
                  placeholder="Optional if on same subnet"
                  className="tnum min-h-[44px] w-full rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-3.5 text-base text-[var(--colors-bg-foreground)] lg:min-h-[38px] lg:text-sm"
                />
              </div>

              <div>
                <label
                  htmlFor={codeId}
                  className="mb-1 block text-xs font-medium text-[var(--colors-muted-foreground)]"
                >
                  LAN Access Code
                </label>
                <div className="flex items-center gap-2">
                  <input
                    id={codeId}
                    type={showCode ? 'text' : 'password'}
                    autoComplete="off"
                    value={accessCode}
                    onChange={(e) => {
                      setAccessCode(e.target.value)
                      setTestResult(null)
                    }}
                    placeholder="8-character code"
                    className="tnum min-h-[44px] min-w-0 flex-1 rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-3.5 text-base text-[var(--colors-bg-foreground)] lg:min-h-[38px] lg:text-sm"
                  />
                  <button
                    type="button"
                    aria-label={showCode ? 'Hide access code' : 'Show access code'}
                    onClick={() => setShowCode((v) => !v)}
                    className="inline-flex min-h-[44px] min-w-[44px] shrink-0 items-center justify-center rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-surface)] px-3.5 text-xs font-medium text-[var(--colors-bg-foreground)] transition-[background-color] duration-100 hover:bg-[var(--colors-surface-hover)] lg:min-h-[38px] lg:min-w-[38px]"
                  >
                    {showCode ? 'Hide' : 'Show'}
                  </button>
                </div>
              </div>
            </>
          )}
        </div>

        {testResult && (
          <div className="space-y-1 border-t border-[var(--colors-border-subtle)] pt-3">
            <StatusDot kind={mapTestStatus(testResult.status)} label={testResult.message} />
            {telemetryParts.length > 0 && (
              <div className="tnum pl-3 text-xs text-[var(--colors-muted-foreground)]">
                {telemetryParts.join(' · ')}
              </div>
            )}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
          {variant === 'dialog' && onCancel && (
            <button
              type="button"
              onClick={onCancel}
              className="min-h-[44px] rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-bg)] px-4 text-xs font-medium text-[var(--colors-bg-foreground)] transition-[background-color] duration-100 hover:bg-[var(--colors-surface-hover)] lg:min-h-[38px]"
            >
              Cancel
            </button>
          )}
          <button
            type="button"
            disabled={testing}
            onClick={() => void handleTestConnection()}
            className="min-h-[44px] rounded-[var(--radius-radius-md)] border border-[var(--colors-border)] bg-[var(--colors-surface)] px-4 text-xs font-medium text-[var(--colors-bg-foreground)] transition-[background-color] duration-100 hover:bg-[var(--colors-surface-hover)] disabled:cursor-not-allowed disabled:opacity-45 lg:min-h-[38px]"
          >
            {testing ? 'Testing...' : 'Test Connection'}
          </button>
          <button
            type="submit"
            disabled={submitting}
            className="min-h-[44px] rounded-[var(--radius-radius-md)] bg-[var(--colors-primary)] px-4 text-xs font-medium text-[var(--colors-primary-foreground)] transition-[background-color] duration-100 hover:bg-[var(--colors-primary-hover)] disabled:cursor-not-allowed disabled:opacity-45 lg:min-h-[38px]"
          >
            {submitting ? 'Connecting...' : 'Connect Printer'}
          </button>
        </div>
      </form>

      {variant === 'page' && (
        <footer className="space-y-2.5 pt-2">
          <h2 className="text-xs font-semibold text-[var(--colors-bg-foreground)]">Modes</h2>
          <div className="divide-y divide-[var(--colors-border-subtle)] border-y border-[var(--colors-border-subtle)]">
            <div className="flex flex-wrap items-baseline justify-between gap-2 py-3 text-xs">
              <StatusDot kind="warn" label="Cloud" />
              <span className="text-[var(--colors-muted-foreground)]">
                Live telemetry, AMS inventory, and media; controls remain read-only.
              </span>
            </div>
            <div className="flex flex-wrap items-baseline justify-between gap-2 py-3 text-xs">
              <StatusDot kind="info" label="LAN Liveview" />
              <span className="text-[var(--colors-muted-foreground)]">
                Adds local RTSP camera stream while keeping Cloud access active.
              </span>
            </div>
            <div className="flex flex-wrap items-baseline justify-between gap-2 py-3 text-xs">
              <StatusDot kind="ok" label="LAN Dev" />
              <span className="text-[var(--colors-muted-foreground)]">
                Full local control: pause/stop, temps, fans, drying, and FTPS print launch.
              </span>
            </div>
          </div>
        </footer>
      )}
    </>
  )

  if (variant === 'page') {
    return <div className="mx-auto max-w-[760px] space-y-6">{body}</div>
  }

  return <div className="space-y-5">{body}</div>
}
