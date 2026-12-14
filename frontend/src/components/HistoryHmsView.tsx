import { useEffect, useState } from 'react'
import { AlertTriangle, ExternalLink } from 'lucide-react'
import type { AuditEntry, PrinterSnapshot, PrintLogRow } from '../types'
import { api } from '../api'
import { cleanPrintText, SegmentedControl, StatusDot, stripStatusEmoji } from './ui'

interface HistoryHmsViewProps {
  printer: PrinterSnapshot
}

export function HistoryHmsView({ printer }: HistoryHmsViewProps) {
  const [view, setView] = useState<'log' | 'audit'>('log')
  const [logRows, setLogRows] = useState<PrintLogRow[]>([])
  const [audit, setAudit] = useState<AuditEntry[]>([])

  useEffect(() => {
    api.getPrintLog(40).then((r) => setLogRows(r.rows || [])).catch(() => {})
    api.getAudit(printer.id, 40).then((r) => setAudit(r.entries || [])).catch(() => {})
  }, [printer.id, printer.last_seen])

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
          <h1 className="text-[length:var(--typography-font-size-heading)] font-semibold tracking-tight text-[var(--colors-bg-foreground)]">
            History
          </h1>
          <StatusDot
            kind={printer.hms.length > 0 ? 'err' : 'ok'}
            label={`${printer.hms.length} HMS faults`}
          />
        </div>

        <SegmentedControl<'log' | 'audit'>
          ariaLabel="History view"
          value={view}
          onChange={setView}
          options={[
            { value: 'log', label: 'Print Log' },
            { value: 'audit', label: `Audit (${audit.length})` },
          ]}
        />
      </div>

      {printer.hms.length > 0 && (
        <section className="space-y-2 rounded-[var(--radius-radius-lg)] bg-[var(--colors-accent)] p-4 text-xs text-[var(--colors-accent-foreground)]">
          <div className="flex items-center gap-1.5 font-semibold">
            <AlertTriangle className="size-4 text-[var(--colors-destructive)]" />
            <span>Active Faults</span>
          </div>
          {printer.hms.map((h) => (
            <div key={h.code} className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <span className="tnum font-semibold">{h.code}</span> <span>{h.message}</span>
              </div>
              {h.wiki_url && (
                <a
                  href={h.wiki_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex min-h-[44px] items-center gap-1 underline lg:min-h-[24px]"
                >
                  <span>Wiki</span>
                  <ExternalLink className="size-3" />
                </a>
              )}
            </div>
          ))}
        </section>
      )}

      {view === 'log' ? (
        <section className="rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-bg)] p-4">
          {logRows.length === 0 ? (
            <div className="py-6 text-center text-xs text-[var(--colors-muted-foreground)]">
              No print records found.
            </div>
          ) : (
            <>
              {/* Desktop / Tablet Table */}
              <table className="hidden w-full text-left text-xs md:table">
                <thead className="border-b border-[var(--colors-border)] text-xs font-medium text-[var(--colors-muted-foreground)]">
                  <tr>
                    <th className="py-2.5 pr-4">Date</th>
                    <th className="py-2.5 pr-4">Job</th>
                    <th className="min-w-[150px] py-2.5 pr-4">Filament</th>
                    <th className="py-2.5 pr-4">Outcome</th>
                    <th className="min-w-[130px] py-2.5">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--colors-border-subtle)]">
                  {logRows.map((row, i) => {
                    const st = stripStatusEmoji(row.status)
                    return (
                      <tr key={i} className="hover:bg-[var(--colors-surface-hover)]">
                        <td className="tnum whitespace-nowrap py-3 pr-4 text-[var(--colors-muted-foreground)]">
                          {cleanPrintText(row.date)}
                        </td>
                        <td className="py-3 pr-4 font-medium text-[var(--colors-bg-foreground)]">
                          {cleanPrintText(row.product)}
                        </td>
                        <td className="py-3 pr-4 text-[var(--colors-muted-foreground)]">
                          {cleanPrintText(row.machine_filament)}
                        </td>
                        <td className="py-3 pr-4 text-[var(--colors-bg-foreground)]">
                          {cleanPrintText(row.result)}
                        </td>
                        <td className="max-w-[200px] whitespace-normal py-3">
                          <StatusDot kind={st.kind} label={st.label} />
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>

              {/* Mobile Stacked List (< 768px — zero horizontal scroll) */}
              <div className="divide-y divide-[var(--colors-border-subtle)] md:hidden">
                {logRows.map((row, i) => {
                  const st = stripStatusEmoji(row.status)
                  return (
                    <div key={i} className="space-y-1.5 py-3 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-[var(--colors-bg-foreground)]">
                          {cleanPrintText(row.product)}
                        </span>
                        <StatusDot kind={st.kind} label={st.label} />
                      </div>
                      <div className="tnum text-xs text-[var(--colors-muted-foreground)]">
                        {cleanPrintText(row.date)} · {cleanPrintText(row.machine_filament)}
                      </div>
                      <p className="text-[var(--colors-bg-foreground)]">{cleanPrintText(row.result)}</p>
                    </div>
                  )
                })}
              </div>
            </>
          )}
        </section>
      ) : (
        <section className="rounded-[var(--radius-radius-lg)] border border-[var(--colors-border)] bg-[var(--colors-bg)] p-4">
          {audit.length === 0 ? (
            <div className="py-6 text-center text-xs text-[var(--colors-muted-foreground)]">
              No commands recorded.
            </div>
          ) : (
            <div className="divide-y divide-[var(--colors-border-subtle)]">
              {audit.map((a) => (
                <div key={a.id} className="flex flex-wrap items-center justify-between gap-2 py-3 text-xs">
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-2">
                      <span className="font-mono font-semibold text-[var(--colors-bg-foreground)]">{a.action}</span>
                      <StatusDot
                        kind={a.status === 'ok' ? 'ok' : a.status === 'dry_run' ? 'warn' : 'err'}
                        label={a.status}
                      />
                    </div>
                    <div className="text-[var(--colors-muted-foreground)]">{a.detail}</div>
                  </div>
                  <span className="tnum text-xs text-[var(--colors-muted-foreground)]">{a.ts}</span>
                </div>
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  )
}
