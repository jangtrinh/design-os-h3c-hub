import { useEffect, useState } from 'react'
import { AlertTriangle, CheckCircle2, ClipboardList, History } from 'lucide-react'
import type { AuditEntry, PrinterSnapshot, PrintLogRow } from '../types'
import { api } from '../api'

interface HistoryHmsViewProps {
  printer: PrinterSnapshot
}

export function HistoryHmsView({ printer }: HistoryHmsViewProps) {
  const [logRows, setLogRows] = useState<PrintLogRow[]>([])
  const [audit, setAudit] = useState<AuditEntry[]>([])

  useEffect(() => {
    api.getPrintLog(40).then((r) => setLogRows(r.rows || [])).catch(() => {})
    api.getAudit(printer.id, 40).then((r) => setAudit(r.entries || [])).catch(() => {})
  }, [printer.id, printer.last_seen])

  return (
    <div className="space-y-4">
      <section className="rounded-xl border border-[#262E3B] bg-[#13171D] p-4">
        <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
          {printer.hms.length > 0 ? (
            <AlertTriangle className="h-4 w-4 text-rose-400" />
          ) : (
            <CheckCircle2 className="h-4 w-4 text-emerald-400" />
          )}
          Active HMS Health Status ({printer.hms.length} alerts)
        </div>
        {printer.hms.length === 0 ? (
          <p className="mt-1.5 text-xs text-slate-400">
            No active hardware faults reported by {printer.name}. Offline HMS decoder ready with 6,404 Bambu Lab fault entries.
          </p>
        ) : (
          <div className="mt-2 space-y-2">
            {printer.hms.map((h) => (
              <div
                key={h.code}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-rose-500/30 bg-[#0B0D10] p-2.5 text-xs"
              >
                <div>
                  <span className="mono-num font-semibold text-rose-300">{h.code}</span>{' '}
                  <span className="text-slate-200">{h.message}</span>
                </div>
                {h.wiki_url && (
                  <a href={h.wiki_url} target="_blank" rel="noreferrer" className="text-amber-300 underline">
                    Wiki Guide →
                  </a>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="rounded-xl border border-[#262E3B] bg-[#13171D] p-4">
        <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-100">
          <ClipboardList className="h-4 w-4 text-emerald-400" /> H3C Print Studio Physical Print Log
        </div>
        <div className="max-h-80 overflow-auto rounded-lg border border-[#262E3B] bg-[#0B0D10]">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 bg-[#1A2029] text-[11px] text-slate-400">
              <tr>
                <th className="px-3 py-2">Date</th>
                <th className="px-3 py-2">Sample / Job</th>
                <th className="px-3 py-2">Filament</th>
                <th className="px-3 py-2">Outcome</th>
                <th className="px-3 py-2">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#262E3B]/70">
              {logRows.map((row, i) => (
                <tr key={i} className="hover:bg-[#13171D]">
                  <td className="mono-num whitespace-nowrap px-3 py-2 text-slate-400">{row.date}</td>
                  <td className="px-3 py-2 font-medium text-slate-200">{row.product}</td>
                  <td className="px-3 py-2 text-slate-400">{row.machine_filament}</td>
                  <td className="max-w-md px-3 py-2 text-slate-300">{row.result}</td>
                  <td className="whitespace-nowrap px-3 py-2 text-slate-200">{row.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="rounded-xl border border-[#262E3B] bg-[#13171D] p-4">
        <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-100">
          <History className="h-4 w-4 text-sky-400" /> Hub Command Audit Log ({audit.length})
        </div>
        {audit.length === 0 ? (
          <p className="text-xs text-slate-500">No commands or dry-runs logged yet.</p>
        ) : (
          <div className="max-h-60 divide-y divide-[#262E3B]/70 overflow-auto rounded-lg border border-[#262E3B] bg-[#0B0D10] text-xs">
            {audit.map((a) => (
              <div key={a.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                <div>
                  <span className="mono-num font-semibold text-slate-200">{a.action}</span>{' '}
                  <span className="rounded bg-[#1A2029] px-1.5 py-0.5 text-[10px] text-amber-300">
                    {a.status}
                  </span>
                  <div className="text-[11px] text-slate-400">{a.detail}</div>
                </div>
                <span className="mono-num text-[10px] text-slate-500">{a.ts}</span>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}
