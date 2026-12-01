import React, { useState } from 'react';
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Check,
  Clock,
  Cpu,
  MessageCircle,
  Mic,
  ShieldCheck,
  Square,
  UserCheck,
  X,
  Zap,
} from 'lucide-react';
import { LanguageCode, LiveMetrics, LiveToolStep, PendingApproval, SignatureRequest } from '../types';
import { LiveTranscriptItem, LiveWhatsAppAction } from '../hooks/useGeminiLive';
import { formatINR } from '../utils/whatsapp';
import { api } from '../services/api';

interface Props {
  transcripts: LiveTranscriptItem[];
  steps: LiveToolStep[];
  pendingApprovals: PendingApproval[];
  signatureRequest: SignatureRequest | null;
  whatsappAction: LiveWhatsAppAction | null;
  lastLatencyMs: number | null;
  avgSessionLatencyMs: number | null;
  metrics: LiveMetrics | null;
  language: LanguageCode;
  onResolveApproval: (id: string, approved: boolean) => void;
  onDismissWhatsapp: () => void;
  onSignatureDone: () => void;
  onSkipSignature: () => void;
  recorder: {
    isSupported: boolean;
    isRecording: boolean;
    elapsedMs: number;
    level: number;
    record: (opts?: any) => Promise<{ blob: Blob; durationMs: number }>;
    stop: () => void;
  };
  onRefreshMetrics: (costPerTxnUsd?: number) => void;
}

const STATUS_STYLE: Record<string, string> = {
  running: 'bg-indigo-100 text-indigo-700',
  pending_confirmation: 'bg-amber-100 text-amber-800',
  executed: 'bg-emerald-100 text-emerald-800',
  needs_owner_approval: 'bg-rose-100 text-rose-800',
  awaiting_owner_approval: 'bg-rose-100 text-rose-800',
  clarify: 'bg-amber-100 text-amber-800',
  ambiguous_customer: 'bg-amber-100 text-amber-800',
  customer_not_found: 'bg-amber-100 text-amber-800',
  undone: 'bg-slate-200 text-slate-700',
  cancelled_pending: 'bg-slate-200 text-slate-700',
  ready: 'bg-emerald-100 text-emerald-800',
  ok: 'bg-sky-100 text-sky-800',
  error: 'bg-rose-100 text-rose-700',
};

export const WorkflowPanel: React.FC<Props> = ({
  transcripts,
  steps,
  pendingApprovals,
  signatureRequest,
  whatsappAction,
  lastLatencyMs,
  avgSessionLatencyMs,
  metrics,
  language,
  onResolveApproval,
  onDismissWhatsapp,
  onSignatureDone,
  onSkipSignature,
  recorder,
  onRefreshMetrics,
}) => {
  const [tab, setTab] = useState<'trace' | 'metrics'>('trace');
  const [sigStatus, setSigStatus] = useState<'ask' | 'recording' | 'saving' | 'done' | 'error'>('ask');
  const [sigError, setSigError] = useState<string | null>(null);
  const [customCost, setCustomCost] = useState<string>('0.008');

  const handleRecordSignature = async () => {
    if (!signatureRequest) return;
    setSigError(null);
    setSigStatus('recording');
    try {
      const rec = await recorder.record({ maxMs: 10000, silenceMs: 1500, minMs: 1200 });
      if (rec.blob.size < 800 || rec.durationMs < 700) {
        throw new Error('Recording too short, please try again.');
      }
      setSigStatus('saving');
      await api.uploadSignature(
        signatureRequest.entry_id,
        rec.blob,
        rec.durationMs,
        signatureRequest.phrase,
        language,
      );
      setSigStatus('done');
      setTimeout(() => {
        setSigStatus('ask');
        onSignatureDone();
      }, 900);
    } catch (e: any) {
      setSigStatus('error');
      setSigError(e?.message || 'Could not save voice proof');
    }
  };

  return (
    <div className="space-y-3">
      {/* Latency & status bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl bg-slate-900 text-white px-3.5 py-2.5 text-xs">
        <div className="flex items-center gap-2">
          <Zap className="w-4 h-4 text-amber-400" />
          <span className="font-bold">Response Latency:</span>
          <span className="font-mono font-black text-emerald-400">
            {lastLatencyMs !== null ? `${Math.round(lastLatencyMs)} ms` : '—'}
          </span>
          {avgSessionLatencyMs !== null && (
            <span className="text-slate-400 font-mono">(avg {avgSessionLatencyMs} ms)</span>
          )}
        </div>
        <div className="flex rounded-xl bg-white/10 p-0.5">
          <button
            onClick={() => setTab('trace')}
            className={`px-2.5 py-1 rounded-lg font-bold flex items-center gap-1 cursor-pointer ${
              tab === 'trace' ? 'bg-white text-slate-900' : 'text-slate-300'
            }`}
          >
            <Activity className="w-3.5 h-3.5" /> Trace ({steps.length})
          </button>
          <button
            onClick={() => {
              setTab('metrics');
              onRefreshMetrics();
            }}
            className={`px-2.5 py-1 rounded-lg font-bold flex items-center gap-1 cursor-pointer ${
              tab === 'metrics' ? 'bg-white text-slate-900' : 'text-slate-300'
            }`}
          >
            <BarChart3 className="w-3.5 h-3.5" /> Metrics
          </button>
        </div>
      </div>

      {/* Human-in-the-loop: Flagged Approvals */}
      {pendingApprovals.map((apr) => (
        <div key={apr.id} className="rounded-2xl border-2 border-rose-300 bg-rose-50 p-3.5 shadow-xs space-y-2">
          <div className="flex items-start justify-between gap-2">
            <div className="flex items-center gap-2 text-rose-900 font-black text-xs uppercase">
              <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
              Needs Owner Approval (Human-in-the-Loop)
            </div>
            <span className="text-xs font-black text-rose-700">{formatINR(apr.amount)}</span>
          </div>
          <p className="text-sm font-bold text-slate-900">
            {apr.customer_name} · {apr.action_type.toUpperCase()}
          </p>
          <p className="text-xs text-rose-800">{apr.reason}</p>
          <div className="grid grid-cols-2 gap-2 pt-1">
            <button
              onClick={() => onResolveApproval(apr.id, false)}
              className="h-10 rounded-xl border border-rose-300 bg-white text-rose-700 text-xs font-bold flex items-center justify-center gap-1 cursor-pointer"
            >
              <X className="w-4 h-4" /> Reject
            </button>
            <button
              onClick={() => onResolveApproval(apr.id, true)}
              className="h-10 rounded-xl bg-emerald-600 text-white text-xs font-bold flex items-center justify-center gap-1 cursor-pointer"
            >
              <Check className="w-4 h-4" /> Approve & Save
            </button>
          </div>
        </div>
      ))}

      {/* Human-in-the-loop: Customer Voice Proof */}
      {signatureRequest && recorder.isSupported && (
        <div className="rounded-2xl border-2 border-emerald-300 bg-emerald-50 p-3.5 shadow-xs space-y-2">
          <div className="flex items-center gap-2 text-emerald-900 font-black text-xs uppercase">
            <ShieldCheck className="w-4 h-4 text-emerald-600" />
            Customer Voice Proof Required ({formatINR(signatureRequest.amount)})
          </div>
          <p className="text-xs text-slate-600">Ask {signatureRequest.first_name} to say:</p>
          <p className="text-sm font-bold text-slate-900">“{signatureRequest.phrase}”</p>
          {sigStatus === 'recording' ? (
            <button
              onClick={recorder.stop}
              className="w-full h-10 rounded-xl bg-rose-600 text-white text-xs font-bold flex items-center justify-center gap-1.5 cursor-pointer"
            >
              <Square className="w-3.5 h-3.5" /> Stop ({(recorder.elapsedMs / 1000).toFixed(1)}s)
            </button>
          ) : sigStatus === 'saving' ? (
            <p className="text-xs font-bold text-emerald-800">Sealing SHA-256 voice proof…</p>
          ) : sigStatus === 'done' ? (
            <p className="text-xs font-bold text-emerald-700">✓ Voice proof sealed to khata!</p>
          ) : (
            <div className="grid grid-cols-[1fr_auto] gap-2">
              <button
                onClick={handleRecordSignature}
                className="h-10 rounded-xl bg-emerald-600 text-white text-xs font-bold flex items-center justify-center gap-1.5 cursor-pointer"
              >
                <Mic className="w-4 h-4" /> Record Customer Proof
              </button>
              <button
                onClick={() => {
                  setSigStatus('ask');
                  onSkipSignature();
                }}
                className="h-10 px-3 rounded-xl border border-slate-300 bg-white text-slate-600 text-xs font-bold cursor-pointer"
              >
                Skip
              </button>
            </div>
          )}
          {sigError && <p className="text-xs text-rose-600">{sigError}</p>}
        </div>
      )}

      {/* WhatsApp 1-tap reminder card */}
      {whatsappAction && (
        <div className="rounded-2xl border border-emerald-200 bg-white p-3.5 shadow-xs space-y-2">
          <div className="flex items-center justify-between">
            <p className="text-xs font-black text-slate-900">
              WhatsApp Reminder · {whatsappAction.customer_name} ({formatINR(whatsappAction.balance)})
            </p>
            <button onClick={onDismissWhatsapp} className="text-slate-400 cursor-pointer" aria-label="Dismiss">
              <X className="w-4 h-4" />
            </button>
          </div>
          {whatsappAction.message_preview && (
            <p className="text-xs text-slate-600 bg-slate-50 rounded-xl p-2 whitespace-pre-line">
              {whatsappAction.message_preview}
            </p>
          )}
          <a
            href={whatsappAction.url}
            target="_blank"
            rel="noreferrer"
            className="w-full h-10 rounded-xl bg-emerald-600 text-white text-xs font-bold flex items-center justify-center gap-1.5"
          >
            <MessageCircle className="w-4 h-4" /> Send on WhatsApp (1 tap)
          </a>
        </div>
      )}

      {tab === 'trace' ? (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {/* Live Transcript */}
          <div className="rounded-2xl border border-slate-200 bg-white p-3.5 shadow-xs flex flex-col max-h-72">
            <p className="text-[11px] font-black uppercase text-slate-500 mb-2">Live Transcript</p>
            <div className="flex-1 overflow-y-auto space-y-2 text-xs">
              {transcripts.length === 0 ? (
                <p className="text-slate-400 italic">Speak in Gujarati, Hindi, Hinglish, or English…</p>
              ) : (
                transcripts.map((t) => (
                  <div
                    key={t.id}
                    className={`rounded-xl px-2.5 py-1.5 ${
                      t.role === 'user'
                        ? 'bg-indigo-50 text-indigo-950 ml-4'
                        : t.role === 'system'
                          ? 'bg-amber-50 text-amber-800 text-center text-[11px] font-semibold'
                          : 'bg-slate-100 text-slate-800 mr-4'
                    }`}
                  >
                    {t.role !== 'system' && (
                      <span className="font-black mr-1">{t.role === 'user' ? 'You:' : 'Vaani:'}</span>
                    )}
                    <span>{t.text}</span>
                  </div>
                ))
              )}
            </div>
          </div>

          {/* Agent Actions / Tool Calls */}
          <div className="rounded-2xl border border-slate-200 bg-white p-3.5 shadow-xs flex flex-col max-h-72">
            <p className="text-[11px] font-black uppercase text-slate-500 mb-2 flex items-center gap-1">
              <Cpu className="w-3.5 h-3.5 text-indigo-600" /> Agent Tool Trace
            </p>
            <div className="flex-1 overflow-y-auto space-y-2 text-xs">
              {steps.length === 0 ? (
                <p className="text-slate-400 italic">Backend tool calls and safety checks appear here in real time.</p>
              ) : (
                [...steps].reverse().map((s) => (
                  <div key={s.id} className="rounded-xl border border-slate-100 bg-slate-50 p-2 space-y-1">
                    <div className="flex items-center justify-between gap-1.5">
                      <span className="font-mono font-bold text-slate-900">{s.name}</span>
                      <div className="flex items-center gap-1">
                        {s.human_involved && (
                          <span className="px-1.5 py-0.5 rounded-full bg-amber-100 text-amber-800 font-bold text-[10px] flex items-center gap-0.5">
                            <UserCheck className="w-3 h-3" /> Human
                          </span>
                        )}
                        <span
                          className={`px-2 py-0.5 rounded-full font-bold text-[10px] ${
                            STATUS_STYLE[s.status] || 'bg-slate-200 text-slate-700'
                          }`}
                        >
                          {s.status}
                        </span>
                      </div>
                    </div>
                    <p className="font-mono text-[10px] text-slate-500 truncate">{JSON.stringify(s.args)}</p>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      ) : (
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
          {metrics ? (
            <>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                <div className="rounded-xl bg-slate-50 p-2.5">
                  <p className="text-[10px] font-bold text-slate-500 uppercase">Avg Latency</p>
                  <p className="text-lg font-black text-slate-900">
                    {metrics.avg_latency_ms !== null ? `${metrics.avg_latency_ms} ms` : '—'}
                  </p>
                </div>
                <div className="rounded-xl bg-slate-50 p-2.5">
                  <p className="text-[10px] font-bold text-slate-500 uppercase">Completed Txns</p>
                  <p className="text-lg font-black text-emerald-700">{metrics.transactions_completed}</p>
                </div>
                <div className="rounded-xl bg-slate-50 p-2.5">
                  <p className="text-[10px] font-bold text-slate-500 uppercase">Automation Rate</p>
                  <p className="text-lg font-black text-indigo-700">{metrics.automation_rate_pct}%</p>
                </div>
                <div className="rounded-xl bg-slate-50 p-2.5">
                  <p className="text-[10px] font-bold text-slate-500 uppercase">Est. Cost / Txn</p>
                  <p className="text-lg font-black text-slate-900">
                    ${metrics.estimated_cost_per_txn_usd}{' '}
                    <span className="text-xs font-semibold text-slate-500">
                      (₹{metrics.estimated_cost_per_txn_inr})
                    </span>
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600 border-t border-slate-100 pt-2.5">
                <span className="flex items-center gap-1">
                  <Clock className="w-3.5 h-3.5 text-emerald-600" />
                  Time saved: <b>{metrics.time_saved_minutes} min</b> (vs {metrics.assumptions.manual_seconds_per_txn}s manual)
                </span>
                <span>
                  Human interventions: <b>{metrics.human_interventions}</b> · Languages:{' '}
                  <b>{Object.keys(metrics.languages).join(', ') || 'en-IN'}</b>
                </span>
              </div>

              <div className="flex items-center gap-2 text-[11px] text-slate-500">
                <span>Cost assumption ($/txn):</span>
                <input
                  type="number"
                  step="0.001"
                  min="0"
                  value={customCost}
                  onChange={(e) => setCustomCost(e.target.value)}
                  className="w-20 h-7 px-2 rounded-lg border border-slate-300 font-mono text-xs text-slate-900"
                />
                <button
                  onClick={() => onRefreshMetrics(parseFloat(customCost) || 0)}
                  className="h-7 px-2.5 rounded-lg bg-slate-900 text-white font-bold cursor-pointer"
                >
                  Recalculate
                </button>
              </div>
            </>
          ) : (
            <p className="text-xs text-slate-400">Loading Live metrics…</p>
          )}
        </div>
      )}
    </div>
  );
};
