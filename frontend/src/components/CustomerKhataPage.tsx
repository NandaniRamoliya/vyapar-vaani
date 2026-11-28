import React, { useEffect, useState } from 'react';
import { Copy, Check, Phone, ShieldCheck, Loader2, Wallet } from 'lucide-react';
import { LanguageCode, PublicKhata } from '../types';
import { api } from '../services/api';
import { upiLink } from '../services/collect';
import { useT } from '../utils/i18n';
import { formatINR } from '../utils/whatsapp';

/**
 * What the customer sees when they open the link in their reminder: their own khata with the
 * shop, read-only, and a button that opens their UPI app with the amount filled in.
 */
export const CustomerKhataPage: React.FC<{ token: string; language: LanguageCode }> = ({ token, language }) => {
  const tr = useT(language);
  const [data, setData] = useState<PublicKhata | null>(null);
  const [error, setError] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    api.getPublicKhata(token).then(setData).catch(() => setError(true));
  }, [token]);

  if (error) {
    return (
      <div className="min-h-[100dvh] bg-slate-50 flex items-center justify-center p-6 text-center">
        <p className="text-slate-600 max-w-xs">{tr('pub.invalid')}</p>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="min-h-[100dvh] bg-slate-50 flex items-center justify-center">
        <Loader2 className="w-7 h-7 animate-spin text-slate-400" />
      </div>
    );
  }

  const due = data.balance > 0;
  const pay = due && data.shop.upi_id ? upiLink(data.shop.upi_id, data.shop.name, data.balance, `Khata ${data.customer.name}`) : null;

  return (
    <div className="min-h-[100dvh] bg-slate-50">
      <header className="bg-gradient-to-br from-indigo-700 via-violet-700 to-fuchsia-700 text-white px-5 pt-[max(env(safe-area-inset-top),28px)] pb-20">
        <p className="text-sm text-indigo-100">{data.shop.city}</p>
        <h1 className="text-2xl font-black">{tr('pub.title', { shop: data.shop.name })}</h1>
        <p className="mt-1 text-indigo-100">{data.customer.name}</p>
      </header>

      <main className="px-4 -mt-14 pb-10 max-w-md mx-auto space-y-4">
        <section className="bg-white rounded-3xl shadow-xl shadow-indigo-900/10 p-6 text-center">
          {due ? (
            <>
              <p className="text-sm font-semibold text-slate-500">{tr('pub.due')}</p>
              <p className="text-5xl font-black text-rose-600 tracking-tight mt-1">{formatINR(data.balance)}</p>
              {pay && (
                <>
                  <a href={pay} className="mt-5 h-14 rounded-2xl bg-emerald-600 hover:bg-emerald-700 text-white text-lg font-black flex items-center justify-center gap-2">
                    <Wallet className="w-6 h-6" /> {tr('pub.pay', { amt: formatINR(data.balance) })}
                  </a>
                  <p className="mt-2 text-xs text-slate-500">{tr('pub.payHelp')}</p>
                  <button
                    onClick={() => {
                      navigator.clipboard?.writeText(data.shop.upi_id);
                      setCopied(true);
                      setTimeout(() => setCopied(false), 1500);
                    }}
                    className="mt-3 text-sm font-semibold text-indigo-700 inline-flex items-center gap-1.5 cursor-pointer"
                  >
                    {copied ? <Check className="w-4 h-4" /> : <Copy className="w-4 h-4" />} {tr('pub.copyUpi')}: {data.shop.upi_id}
                  </button>
                </>
              )}
            </>
          ) : (
            <p className="text-lg font-bold text-emerald-700">{tr('pub.clear')}</p>
          )}
          {data.shop.phone && (
            <a href={`tel:${data.shop.phone.replace(/[^0-9+]/g, '')}`} className="mt-4 h-11 rounded-2xl border border-slate-200 text-slate-700 font-bold flex items-center justify-center gap-2">
              <Phone className="w-4 h-4" /> {tr('pub.callShop')}
            </a>
          )}
        </section>

        <section className="bg-white rounded-3xl border border-slate-200 overflow-hidden">
          <h2 className="px-5 pt-4 pb-2 font-black text-slate-900">{tr('pub.history')}</h2>
          <div className="divide-y divide-slate-100">
            {data.entries.map((e, i) => (
              <div key={i} className="px-5 py-3 flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-slate-800">{e.type === 'credit' ? tr('pub.took') : tr('pub.paid')}</p>
                  <p className="text-xs text-slate-500">
                    {new Date(e.date.replace(' ', 'T')).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })}
                  </p>
                  {e.voice_signed && (
                    <p className="text-[11px] text-emerald-700 font-semibold flex items-center gap-1 mt-0.5">
                      <ShieldCheck className="w-3 h-3" /> {tr('pub.voice')}
                    </p>
                  )}
                </div>
                <div className="text-right shrink-0">
                  <p className={`font-black ${e.type === 'credit' ? 'text-rose-600' : 'text-emerald-600'}`}>
                    {e.type === 'credit' ? '+' : '−'}
                    {formatINR(e.amount)}
                  </p>
                  <p className="text-[11px] text-slate-400">{formatINR(e.balance)}</p>
                </div>
              </div>
            ))}
          </div>
        </section>
        <p className="text-center text-xs text-slate-400">{tr('pub.footer')} · VyaparVaani</p>
      </main>
    </div>
  );
};
