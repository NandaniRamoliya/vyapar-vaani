import React, { useEffect, useState } from 'react';
import { X, Send, Check, AlertCircle, Loader2 } from 'lucide-react';
import { KhataAccount, LanguageCode } from '../types';
import { api } from '../services/api';
import { refreshKhataLinks, sendReminder } from '../services/collect';
import { ago, useT } from '../utils/i18n';
import { formatINR } from '../utils/whatsapp';

interface Props {
  language: LanguageCode;
  onClose: () => void;
  onOpenSettings: () => void;
}

/** "Remind everyone": one polite WhatsApp reminder per customer who owes, each with their khata + UPI link. */
export const CollectSheet: React.FC<Props> = ({ language, onClose, onOpenSettings }) => {
  const tr = useT(language);
  const [due, setDue] = useState<KhataAccount[] | null>(null);
  const [sent, setSent] = useState<Record<string, boolean>>({});
  const [hasUpi, setHasUpi] = useState(true);

  useEffect(() => {
    Promise.all([api.getKhata(), api.getShopProfile(), refreshKhataLinks()]).then(([k, p]) => {
      setDue(k.accounts.filter((a) => a.balance > 0));
      setHasUpi(!!p.upi_id);
    });
  }, []);

  const total = (due || []).reduce((s, a) => s + a.balance, 0);

  return (
    <div className="fixed inset-0 z-[55] bg-slate-900/50 flex items-end md:items-center justify-center" onClick={onClose} role="dialog" aria-modal="true" aria-label={tr('col.title')}>
      <div className="w-full md:max-w-lg max-h-[90dvh] bg-white rounded-t-3xl md:rounded-3xl flex flex-col shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="p-5 border-b border-slate-100">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h2 className="text-lg font-black text-slate-900">{tr('col.title')}</h2>
              {due && due.length > 0 && (
                <p className="text-sm text-slate-500">
                  <b className="text-rose-600">{formatINR(total)}</b> {tr('col.people', { n: due.length })}
                </p>
              )}
            </div>
            <button onClick={onClose} aria-label="Close" className="w-10 h-10 -mr-2 rounded-xl flex items-center justify-center text-slate-500 hover:bg-slate-100 cursor-pointer">
              <X className="w-5 h-5" />
            </button>
          </div>
          <p className="mt-2 text-xs text-slate-500">{tr('col.help')}</p>
          {!hasUpi && (
            <div className="mt-3 rounded-2xl bg-amber-50 border border-amber-200 p-3 flex items-center gap-3">
              <AlertCircle className="w-5 h-5 text-amber-600 shrink-0" />
              <p className="text-xs text-amber-900 flex-1">{tr('col.noUpi')}</p>
              <button onClick={onOpenSettings} className="shrink-0 h-9 px-3 rounded-xl bg-amber-500 text-white text-xs font-bold cursor-pointer">
                {tr('col.addUpi')}
              </button>
            </div>
          )}
        </div>

        <div className="flex-1 overflow-y-auto divide-y divide-slate-100">
          {!due && (
            <div className="p-10 flex justify-center">
              <Loader2 className="w-6 h-6 animate-spin text-slate-400" />
            </div>
          )}
          {due && due.length === 0 && <p className="p-10 text-center text-slate-500">{tr('col.none')}</p>}
          {due?.map((a) => (
            <div key={a.customer_id} className="px-5 py-3 flex items-center gap-3">
              <div className="min-w-0 flex-1">
                <p className="font-bold text-slate-900 truncate">{a.customer_name}</p>
                <p className="text-xs text-slate-500">
                  {a.last_reminded_at ? tr('col.lastReminded', { ago: ago(language, a.last_reminded_at) }) : tr('col.never')}
                </p>
              </div>
              <p className="font-black text-rose-600 shrink-0">{formatINR(a.balance)}</p>
              <button
                onClick={() => {
                  sendReminder({ customerId: a.customer_id, name: a.customer_name, phone: a.phone, balance: a.balance }, language);
                  setSent((s) => ({ ...s, [a.customer_id]: true }));
                }}
                className={`shrink-0 h-10 px-3 rounded-xl text-sm font-bold flex items-center gap-1.5 cursor-pointer ${
                  sent[a.customer_id] ? 'bg-emerald-50 text-emerald-700 border border-emerald-200' : 'bg-emerald-600 text-white'
                }`}
              >
                {sent[a.customer_id] ? <Check className="w-4 h-4" /> : <Send className="w-4 h-4" />}
                {sent[a.customer_id] ? tr('col.sent') : tr('col.send')}
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
