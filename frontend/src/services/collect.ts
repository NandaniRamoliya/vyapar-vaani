/**
 * Collecting udhar: polite WhatsApp reminders that carry a link to the customer's own khata
 * (where they can pay by UPI). Links are loaded ahead of time so "Send" can open WhatsApp
 * immediately (browsers block pop-ups that open after a network wait).
 */
import { LanguageCode } from '../types';
import { api } from './api';
import { t } from '../utils/i18n';
import { SHOP_NAME, formatINR, openWhatsApp } from '../utils/whatsapp';

let links: Record<string, string> = {};

export async function refreshKhataLinks() {
  try {
    links = await api.getKhataLinks();
  } catch (_e) {
    /* reminders still work, just without the link */
  }
}

export const khataUrl = (token: string) => `${window.location.origin}${window.location.pathname}#/k/${token}`;

export function linkFor(customerId?: string): string | undefined {
  const token = customerId ? links[customerId] : undefined;
  return token ? khataUrl(token) : undefined;
}

export function reminderMessage(name: string, balance: number, lang: LanguageCode, customerId?: string): string {
  const url = linkFor(customerId);
  return t(lang, 'col.msg', {
    name: name.split(' ')[0],
    shop: SHOP_NAME,
    amt: formatINR(balance),
    link: url ? t(lang, 'col.msgLink', { url }) : '',
  });
}

/** Opens WhatsApp with the reminder and remembers that it was sent. */
export function sendReminder(c: { customerId?: string; name: string; phone?: string; balance: number }, lang: LanguageCode) {
  openWhatsApp(c.phone, reminderMessage(c.name, c.balance, lang, c.customerId));
  if (c.customerId) api.markReminded(c.customerId);
}

/** UPI deep link: opens GPay / PhonePe / Paytm / BHIM with the amount filled in. */
export function upiLink(upiId: string, payee: string, amount: number, note: string): string {
  const q = new URLSearchParams({ pa: upiId, pn: payee, am: amount.toFixed(2), cu: 'INR', tn: note });
  return `upi://pay?${q.toString()}`;
}
