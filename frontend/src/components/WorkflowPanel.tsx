import React, { useState } from 'react';
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Check,
  ChevronDown,
  ChevronUp,
  Clock,
  Cpu,
  MessageCircle,
  Mic,
  ShieldCheck,
  Square,
  UserCheck,
  Wallet,
  X,
  Zap,
} from 'lucide-react';
import { LanguageCode, LiveMetrics, LiveToolStep, PendingApproval, SignatureRequest } from '../types';
import { LiveShopSettingsCard, LiveTranscriptItem, LiveWhatsAppAction, LiveWhatsAppBatch } from '../hooks/useGeminiLive';
import { formatINR } from '../utils/whatsapp';
import { LANGS } from '../utils/lang';
import { api } from '../services/api';

interface Props {
  transcripts: LiveTranscriptItem[];
  steps: LiveToolStep[];
  pendingApprovals: PendingApproval[];
  signatureRequest: SignatureRequest | null;
  whatsappAction: LiveWhatsAppAction | null;
  whatsappBatch?: LiveWhatsAppBatch | null;
  shopSettingsCard?: LiveShopSettingsCard | null;
  lastLatencyMs: number | null;
  avgSessionLatencyMs: number | null;
  metrics: LiveMetrics | null;
  language: LanguageCode;
  onResolveApproval: (id: string, approved: boolean) => void;
  onDismissWhatsapp: () => void;
  onDismissWhatsappBatch?: () => void;
  onDismissShopSettings?: () => void;
  onOpenSettings?: () => void;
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
  whatsappBatch,
  shopSettingsCard,
  lastLatencyMs,
  avgSessionLatencyMs,
  metrics,
  language,
  onResolveApproval,
  onDismissWhatsapp,
  onDismissWhatsappBatch,
  onDismissShopSettings,
  onOpenSettings,
  onSignatureDone,
  onSkipSignature,
  recorder,
  onRefreshMetrics,
}) => {
  // Collapsed by default so shopkeepers see a clean conversation view;
  // judges/developers can expand Trace or Metrics in one tap.
  const [inspectorTab, setInspectorTab] = useState<'hidden' | 'trace' | 'metrics'>('hidden');
  const [sigStatus, setSigStatus] = useState<'ask' | 'recording' | 'saving' | 'done' | 'error'>('ask');
  const [sigError, setSigError] = useState<string | null>(null);
  const [customCost, setCustomCost] = useState<string>('0.008');
  const [sentIds, setSentIds] = useState<Record<string, boolean>>({});

  const toggleTab = (target: 'trace' | 'metrics') => {
    if (inspectorTab === target) {
      setInspectorTab('hidden');
      return;
    }
    setInspectorTab(target);
    if (target === 'metrics') {
      onRefreshMetrics();
    }
  };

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
      {/* Compact latency & inspector toggle bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl bg-slate-900/95 text-white px-3.5 py-2 text-xs">
        <div className="flex items-center gap-2">
          <Zap className="w-3.5 h-3.5 text-amber-400" />
          <span className="font-semibold text-slate-300">Latency:</span>
          <span className="font-mono font-black text-emerald-400">
            {lastLatencyMs !== null ? `${Math.round(lastLatencyMs)} ms` : '—'}
          </span>
          {avgSessionLatencyMs !== null && (
            <span className="text-slate-400 font-mono text-[11px]">(avg {avgSessionLatencyMs} ms)</span>
          )}
        </div>
        <div className="flex items-center gap-1 rounded-xl bg-white/10 p-0.5">
          <button
            onClick={() => toggleTab('trace')}
            className={`px-2.5 py-1 rounded-lg font-bold flex items-center gap-1 cursor-pointer ${
              inspectorTab === 'trace' ? 'bg-white text-slate-900' : 'text-slate-200 hover:text-white'
            }`}
          >
            <Activity className="w-3.5 h-3.5" /> Trace ({steps.length})
            {inspectorTab === 'trace' ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
          </button>
          <button
            onClick={() => toggleTab('metrics')}
            className={`px-2.5 py-1 rounded-lg font-bold flex items-center gap-1 cursor-pointer ${
              inspectorTab === 'metrics' ? 'bg-white text-slate-900' : 'text-slate-200 hover:text-white'
            }`}
          >
            <BarChart3 className="w-3.5 h-3.5" /> Metrics
          </button>
        </div>
      </div>

      {/* Expandable Agent Trace / Metrics Inspector */}
      {inspectorTab === 'trace' && (
        <div className="rounded-2xl border border-slate-200 bg-white p-3.5 shadow-xs space-y-2 max-h-60 overflow-y-auto">
          <div className="flex items-center justify-between">
            <p className="text-[11px] font-black uppercase text-slate-500 flex items-center gap-1">
              <Cpu className="w-3.5 h-3.5 text-indigo-600" /> Agent Tool Trace (for judges & debugging)
            </p>
            <button onClick={() => setInspectorTab('hidden')} className="text-xs text-slate-400 hover:text-slate-700 cursor-pointer">
              Hide
            </button>
          </div>
          {steps.length === 0 ? (
            <p className="text-xs text-slate-400 italic">Backend tool calls and safety checks appear here as you speak.</p>
          ) : (
            <div className="space-y-2 text-xs">
              {[...steps].reverse().map((s) => (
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
              ))}
            </div>
          )}
        </div>
      )}

      {inspectorTab === 'metrics' && (
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
          <div className="flex items-center justify-between">
            <p className="text-[11px] font-black uppercase text-slate-500">Live Voice Metrics & ROI</p>
            <button onClick={() => setInspectorTab('hidden')} className="text-xs text-slate-400 hover:text-slate-700 cursor-pointer">
              Hide
            </button>
          </div>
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

      {/* Human-in-the-loop: Flagged Approvals */}
      {pendingApprovals.map((apr) => (
        <div key={apr.id} className="rounded-2xl border-2 border-rose-300 bg-rose-50 p-3.5 shadow-xs space-y-2">
          <div className="flex items-start justify-between gap-2">
            <div className="flex items-center gap-2 text-rose-900 font-black text-xs uppercase">
              <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
              Needs Owner Approval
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
            Customer Voice Proof ({formatINR(signatureRequest.amount)})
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

      {/* WhatsApp 1-tap reminder card (single customer) */}
      {whatsappAction && (
        <div className="rounded-2xl border border-emerald-200 bg-white p-3.5 shadow-xs space-y-2">
          <div className="flex items-center justify-between">
            <p className="text-xs font-black text-slate-900">
              WhatsApp Reminder Ready · {whatsappAction.customer_name} ({formatINR(whatsappAction.balance)})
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
            href={whatsappAction.url || whatsappAction.whatsapp_url}
            target="_blank"
            rel="noreferrer"
            onClick={() => {
              if (whatsappAction.customer_id) {
                api.markReminded(whatsappAction.customer_id);
                setSentIds((prev) => ({ ...prev, [whatsappAction.customer_id!]: true }));
              }
            }}
            className="w-full h-10 rounded-xl bg-emerald-600 text-white text-xs font-bold flex items-center justify-center gap-1.5"
          >
            <MessageCircle className="w-4 h-4" />{' '}
            {whatsappAction.customer_id && sentIds[whatsappAction.customer_id] ? 'Opened WhatsApp ✓' : 'Send on WhatsApp (1 tap)'}
          </a>
        </div>
      )}

      {/* WhatsApp 1-tap reminder batch ("Remind everyone") */}
      {whatsappBatch && whatsappBatch.reminders.length > 0 && (
        <div className="rounded-2xl border-2 border-emerald-300 bg-white p-3.5 shadow-xs space-y-2.5">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-xs font-black text-emerald-900 uppercase">
                Remind Everyone ({whatsappBatch.reminders.length} customers · {formatINR(whatsappBatch.total_outstanding)})
              </p>
              <p className="text-[11px] text-slate-500">Not sent yet — tap Send on each customer to open WhatsApp.</p>
            </div>
            {onDismissWhatsappBatch && (
              <button onClick={onDismissWhatsappBatch} className="text-slate-400 cursor-pointer" aria-label="Dismiss">
                <X className="w-4 h-4" />
              </button>
            )}
          </div>
          <div className="divide-y divide-slate-100">
            {whatsappBatch.reminders.map((r, idx) => {
              const key = r.customer_id || `${r.customer_name}_${idx}`;
              const isSent = !!sentIds[key];
              return (
                <div key={key} className="py-2 flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <p className="text-xs font-bold text-slate-900 truncate">{r.customer_name}</p>
                    <p className="text-[11px] font-bold text-rose-600">{formatINR(r.balance)}</p>
                  </div>
                  <a
                    href={r.whatsapp_url || r.url}
                    target="_blank"
                    rel="noreferrer"
                    onClick={() => {
                      if (r.customer_id) api.markReminded(r.customer_id);
                      setSentIds((prev) => ({ ...prev, [key]: true }));
                    }}
                    className={`shrink-0 h-9 px-3 rounded-xl text-xs font-bold flex items-center gap-1 ${
                      isSent ? 'bg-emerald-50 text-emerald-700 border border-emerald-200' : 'bg-emerald-600 text-white'
                    }`}
                  >
                    {isSent ? <Check className="w-3.5 h-3.5" /> : <MessageCircle className="w-3.5 h-3.5" />}
                    {isSent ? 'Opened' : 'Send'}
                  </a>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Getting paid / UPI & Voice Proof Settings Card */}
      {shopSettingsCard && (
        <div className="rounded-2xl border border-indigo-200 bg-white p-3.5 shadow-xs space-y-2">
          <div className="flex items-center justify-between">
            <p className="text-xs font-black text-slate-900 flex items-center gap-1.5">
              <Wallet className="w-4 h-4 text-emerald-600" /> Getting paid &amp; Voice proof
            </p>
            {onDismissShopSettings && (
              <button onClick={onDismissShopSettings} className="text-slate-400 cursor-pointer" aria-label="Dismiss">
                <X className="w-4 h-4" />
              </button>
            )}
          </div>
          <div className="text-xs text-slate-700 space-y-0.5">
            <p>
              <b>UPI ID:</b>{' '}
              {shopSettingsCard.upi_id ? (
                <span className="font-mono font-bold text-emerald-700">{shopSettingsCard.upi_id}</span>
              ) : (
                <span className="text-amber-700 font-semibold">Not set yet (speak it or type in Settings)</span>
              )}
            </p>
            <p>
              <b>Voice proof:</b>{' '}
              {shopSettingsCard.signature_mode === 'always'
                ? 'Always ask'
                : shopSettingsCard.signature_mode === 'never'
                  ? 'Off'
                  : `Above ${formatINR(shopSettingsCard.signature_min)}`}
            </p>
          </div>
          {onOpenSettings && (
            <button
              onClick={onOpenSettings}
              className="w-full h-9 rounded-xl bg-slate-900 text-white text-xs font-bold cursor-pointer"
            >
              Open Settings → Getting paid
            </button>
          )}
        </div>
      )}

      {/* Shopkeeper-friendly conversation feed */}
      <div className="space-y-3 pt-1">
        {transcripts.length === 0 ? (
          <div className="flex flex-col items-start">
            <div className="max-w-[85%] px-4 py-2.5 rounded-3xl rounded-bl-md bg-white text-slate-800 text-[15px] leading-snug shadow-sm border border-slate-100">
              {LANGS[language].ui.welcome}
            </div>
          </div>
        ) : (
          transcripts.map((t) => (
            <div
              key={t.id}
              className={`flex flex-col ${
                t.role === 'user' ? 'items-end' : t.role === 'system' ? 'items-center' : 'items-start'
              }`}
            >
              {t.role === 'system' ? (
                <div className="text-[11px] font-semibold text-amber-800 bg-amber-50 border border-amber-200 rounded-full px-3 py-1">
                  {t.text}
                </div>
              ) : (
                <div
                  className={`max-w-[85%] px-4 py-2.5 rounded-3xl text-[15px] leading-snug ${
                    t.role === 'user'
                      ? 'bg-indigo-600 text-white rounded-br-md'
                      : 'bg-white text-slate-800 rounded-bl-md shadow-sm border border-slate-100'
                  }`}
                >
                  {t.text}
                </div>
              )}
            </div>
          ))
        )}
      </div>
    </div>
  );
};
