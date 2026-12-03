import { useCallback, useEffect, useRef, useState } from 'react';
import {
  LanguageCode,
  LiveMetrics,
  LiveToolStep,
  PendingApproval,
  SignatureRequest,
} from '../types';
import { getServer, getSession } from '../services/auth';
import { api } from '../services/api';

export interface LiveTranscriptItem {
  id: string;
  role: 'user' | 'vaani' | 'system';
  text: string;
  language?: string;
  timestamp: string;
}

export interface LiveWhatsAppAction {
  customer_id?: string;
  customer_name: string;
  phone?: string;
  balance: number;
  url: string;
  whatsapp_url?: string;
  message_preview?: string;
}

export interface LiveWhatsAppBatch {
  count: number;
  total_outstanding: number;
  reminders: LiveWhatsAppAction[];
}

export interface LiveShopSettingsCard {
  status: string;
  upi_id: string;
  has_upi: boolean;
  signature_mode: string;
  signature_min: number;
}

function buildWsUrl(token: string, lang: LanguageCode): string {
  const base = getServer();
  const origin = base || window.location.origin;
  const wsOrigin = origin.replace(/^http:/i, 'ws:').replace(/^https:/i, 'wss:');
  return `${wsOrigin}/ws/live?token=${encodeURIComponent(token)}&lang=${encodeURIComponent(lang)}`;
}

const nowTime = () =>
  new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });

export function useGeminiLive(options: {
  language: LanguageCode;
  onTransactionDone?: () => void;
}) {
  const { language, onTransactionDone } = options;
  const onDoneRef = useRef(onTransactionDone);
  onDoneRef.current = onTransactionDone;

  const [status, setStatus] = useState<'disconnected' | 'connecting' | 'ready' | 'error'>('disconnected');
  const [micActive, setMicActive] = useState(false);
  const [aiSpeaking, setAiSpeaking] = useState(false);
  const [muted, setMuted] = useState(false);
  const [micLevel, setMicLevel] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [modelName, setModelName] = useState<string>('');

  const [transcripts, setTranscripts] = useState<LiveTranscriptItem[]>([]);
  const [steps, setSteps] = useState<LiveToolStep[]>([]);
  const [pendingApprovals, setPendingApprovals] = useState<PendingApproval[]>([]);
  const [signatureRequest, setSignatureRequest] = useState<SignatureRequest | null>(null);
  const [whatsappAction, setWhatsappAction] = useState<LiveWhatsAppAction | null>(null);
  const [whatsappBatch, setWhatsappBatch] = useState<LiveWhatsAppBatch | null>(null);
  const [shopSettingsCard, setShopSettingsCard] = useState<LiveShopSettingsCard | null>(null);
  const [lastLatencyMs, setLastLatencyMs] = useState<number | null>(null);
  const [latencies, setLatencies] = useState<number[]>([]);
  const [metrics, setMetrics] = useState<LiveMetrics | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const captureCtxRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const workletNodeRef = useRef<AudioWorkletNode | ScriptProcessorNode | null>(null);

  const playbackCtxRef = useRef<AudioContext | null>(null);
  const nextPlayTimeRef = useRef(0);
  const activeSourcesRef = useRef<Set<AudioBufferSourceNode>>(new Set());
  const mutedRef = useRef(muted);
  mutedRef.current = muted;

  // Client-side RMS VAD tracker solely for marking speech_end timestamp -> latency measurement
  const speakingSpeechRef = useRef(false);
  const silenceTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const stopPlayback = useCallback(() => {
    for (const src of activeSourcesRef.current) {
      try {
        src.stop();
      } catch {
        /* already stopped */
      }
    }
    activeSourcesRef.current.clear();
    nextPlayTimeRef.current = 0;
    setAiSpeaking(false);
  }, []);

  const schedulePcm24k = useCallback(
    (arrayBuffer: ArrayBuffer) => {
      if (mutedRef.current) return;
      let ctx = playbackCtxRef.current;
      if (!ctx || ctx.state === 'closed') {
        ctx = new AudioContext({ sampleRate: 24000 });
        playbackCtxRef.current = ctx;
      }
      if (ctx.state === 'suspended') {
        ctx.resume().catch(() => {});
      }

      const int16 = new Int16Array(arrayBuffer);
      if (int16.length === 0) return;
      const float32 = new Float32Array(int16.length);
      for (let i = 0; i < int16.length; i++) {
        float32[i] = int16[i] / 32768;
      }

      const audioBuf = ctx.createBuffer(1, float32.length, 24000);
      audioBuf.copyToChannel(float32, 0);

      const src = ctx.createBufferSource();
      src.buffer = audioBuf;
      src.connect(ctx.destination);

      const now = ctx.currentTime;
      const startAt = Math.max(now + 0.015, nextPlayTimeRef.current);
      nextPlayTimeRef.current = startAt + audioBuf.duration;

      activeSourcesRef.current.add(src);
      setAiSpeaking(true);

      src.onended = () => {
        activeSourcesRef.current.delete(src);
        if (activeSourcesRef.current.size === 0) {
          setAiSpeaking(false);
        }
      };
      src.start(startAt);
    },
    [],
  );

  const appendTranscript = useCallback((role: 'user' | 'vaani' | 'system', text: string, lang?: string) => {
    const clean = text.trim();
    if (!clean) return;
    setTranscripts((prev) => {
      const last = prev[prev.length - 1];
      // Merge streaming incremental fragments from the same speaker
      if (last && last.role === role && role !== 'system') {
        const joined = last.text.endsWith(' ') || clean.startsWith(' ') ? `${last.text}${clean}` : `${last.text} ${clean}`;
        return [...prev.slice(0, -1), { ...last, text: joined.trim(), language: lang || last.language }];
      }
      return [
        ...prev.slice(-40),
        { id: `lt_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`, role, text: clean, language: lang, timestamp: nowTime() },
      ];
    });
  }, []);

  const refreshMetricsAndApprovals = useCallback(async (costPerTxnUsd?: number) => {
    try {
      const [m, ap] = await Promise.all([api.getLiveMetrics(costPerTxnUsd), api.getLiveApprovals('pending')]);
      setMetrics(m);
      setPendingApprovals(ap);
    } catch {
      /* non-fatal */
    }
  }, []);

  const stopMic = useCallback(() => {
    if (silenceTimerRef.current) {
      clearTimeout(silenceTimerRef.current);
      silenceTimerRef.current = null;
    }
    speakingSpeechRef.current = false;
    setMicLevel(0);
    if (workletNodeRef.current) {
      try {
        workletNodeRef.current.disconnect();
      } catch {
        /* ignore */
      }
      workletNodeRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    if (captureCtxRef.current && captureCtxRef.current.state !== 'closed') {
      captureCtxRef.current.close().catch(() => {});
      captureCtxRef.current = null;
    }
    setMicActive(false);
  }, []);

  const disconnect = useCallback(() => {
    stopMic();
    stopPlayback();
    if (wsRef.current) {
      try {
        wsRef.current.close();
      } catch {
        /* ignore */
      }
      wsRef.current = null;
    }
    setStatus('disconnected');
  }, [stopMic, stopPlayback]);

  useEffect(() => {
    return () => {
      disconnect();
      if (playbackCtxRef.current && playbackCtxRef.current.state !== 'closed') {
        playbackCtxRef.current.close().catch(() => {});
      }
    };
  }, [disconnect]);

  const startMicCapture = useCallback(async (ws: WebSocket) => {
    if (!window.isSecureContext) {
      throw new Error('Microphone requires https:// or localhost (use "npm run phone" on mobile).');
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      throw new Error('This browser does not support microphone capture.');
    }

    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    streamRef.current = stream;

    const ctx = new AudioContext();
    captureCtxRef.current = ctx;
    if (ctx.state === 'suspended') await ctx.resume();

    const source = ctx.createMediaStreamSource(stream);
    const silentSink = ctx.createGain();
    silentSink.gain.value = 0;

    const handlePcm = (pcmBuffer: ArrayBuffer, rms: number) => {
      setMicLevel(Math.min(1, rms * 6));
      if (rms > 0.015) {
        speakingSpeechRef.current = true;
        if (silenceTimerRef.current) {
          clearTimeout(silenceTimerRef.current);
          silenceTimerRef.current = null;
        }
      } else if (speakingSpeechRef.current && !silenceTimerRef.current) {
        silenceTimerRef.current = setTimeout(() => {
          speakingSpeechRef.current = false;
          silenceTimerRef.current = null;
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'speech_end' }));
          }
        }, 650);
      }
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(pcmBuffer);
      }
    };

    if (ctx.audioWorklet) {
      const workletUrl = `${import.meta.env.BASE_URL}pcm-processor.js`;
      await ctx.audioWorklet.addModule(workletUrl);
      const node = new AudioWorkletNode(ctx, 'pcm-16-processor');
      node.port.onmessage = (ev) => {
        const { pcm, rms } = ev.data || {};
        if (pcm) handlePcm(pcm, rms || 0);
      };
      source.connect(node);
      node.connect(silentSink);
      silentSink.connect(ctx.destination);
      workletNodeRef.current = node;
    } else {
      // Fallback for older browsers without AudioWorklet
      const proc = ctx.createScriptProcessor(4096, 1, 1);
      proc.onaudioprocess = (ev) => {
        const input = ev.inputBuffer.getChannelData(0);
        const ratio = ctx.sampleRate / 16000;
        const outLen = Math.floor(input.length / ratio);
        const out = new Int16Array(outLen);
        let sumSq = 0;
        for (let i = 0; i < input.length; i++) sumSq += input[i] * input[i];
        const rms = Math.sqrt(sumSq / input.length);
        for (let i = 0; i < outLen; i++) {
          const s = Math.max(-1, Math.min(1, input[Math.floor(i * ratio)] || 0));
          out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
        }
        handlePcm(out.buffer, rms);
      };
      source.connect(proc);
      proc.connect(silentSink);
      silentSink.connect(ctx.destination);
      workletNodeRef.current = proc;
    }

    setMicActive(true);
  }, []);

  const connectAndTalk = useCallback(async () => {
    const token = getSession()?.token;
    if (!token) {
      setError('Please log in first.');
      setStatus('error');
      return;
    }
    setError(null);
    setStatus('connecting');

    // Warm up playback AudioContext on user gesture (critical for mobile Chrome!)
    if (!playbackCtxRef.current || playbackCtxRef.current.state === 'closed') {
      playbackCtxRef.current = new AudioContext({ sampleRate: 24000 });
    }
    playbackCtxRef.current.resume().catch(() => {});

    const ws = new WebSocket(buildWsUrl(token, language));
    ws.binaryType = 'arraybuffer';
    wsRef.current = ws;

    ws.onopen = async () => {
      try {
        await startMicCapture(ws);
      } catch (err: any) {
        setError(err?.message || 'Could not start microphone.');
        setStatus('error');
        ws.close();
      }
    };

    ws.onmessage = (ev) => {
      if (ev.data instanceof ArrayBuffer) {
        schedulePcm24k(ev.data);
        return;
      }
      let msg: any;
      try {
        msg = JSON.parse(ev.data);
      } catch {
        return;
      }

      switch (msg.type) {
        case 'session_ready':
          setStatus('ready');
          setModelName(msg.model || '');
          refreshMetricsAndApprovals();
          break;
        case 'input_transcript':
          appendTranscript('user', msg.text || '', msg.language);
          break;
        case 'output_transcript':
          appendTranscript('vaani', msg.text || '');
          break;
        case 'interrupted':
          stopPlayback();
          appendTranscript('system', 'Interrupted — listening…');
          break;
        case 'latency':
          if (typeof msg.latency_ms === 'number') {
            setLastLatencyMs(msg.latency_ms);
            setLatencies((prev) => [...prev.slice(-19), msg.latency_ms]);
          }
          break;
        case 'tool_call':
          setSteps((prev) => [
            ...prev.slice(-24),
            {
              id: msg.id,
              name: msg.name,
              args: msg.args || {},
              status: 'running',
              human_involved: false,
              timestamp: nowTime(),
            },
          ]);
          break;
        case 'tool_result':
          setSteps((prev) =>
            prev.map((s) =>
              s.id === msg.id
                ? {
                    ...s,
                    status: msg.status || 'done',
                    human_involved: Boolean(msg.human_involved),
                    human_reason: msg.result?.human_reason || null,
                    result: msg.result,
                  }
                : s,
            ),
          );
          if (msg.name === 'confirm_transaction' && msg.status === 'executed') {
            onDoneRef.current?.();
          }
          if (msg.name === 'undo_last' && msg.status === 'undone') {
            onDoneRef.current?.();
          }
          break;
        case 'pending_approval':
          if (msg.approval) {
            setPendingApprovals((prev) => {
              const filtered = prev.filter((p) => p.id !== msg.approval.id);
              return [msg.approval, ...filtered];
            });
          }
          break;
        case 'approval_resolved':
          if (msg.result?.id) {
            setPendingApprovals((prev) => prev.filter((p) => p.id !== msg.result.id));
            if (msg.result.status === 'approved') {
              onDoneRef.current?.();
            }
          }
          break;
        case 'signature_request':
          if (msg.request) {
            setSignatureRequest(msg.request);
          }
          break;
        case 'whatsapp_action':
          setWhatsappAction(msg);
          break;
        case 'whatsapp_batch':
          setWhatsappBatch({
            count: msg.count || 0,
            total_outstanding: msg.total_outstanding || 0,
            reminders: msg.reminders || [],
          });
          break;
        case 'shop_settings_action':
          setShopSettingsCard({
            status: msg.status || 'ok',
            upi_id: msg.upi_id || '',
            has_upi: Boolean(msg.has_upi),
            signature_mode: msg.signature_mode || 'above',
            signature_min: msg.signature_min ?? 1000,
          });
          break;
        case 'turn_complete':
          refreshMetricsAndApprovals();
          onDoneRef.current?.();
          break;
        case 'error':
          setError(msg.message || 'Live session error');
          if (msg.code === 'missing_api_key' || msg.code === 'unauthorized') {
            setStatus('error');
            stopMic();
          }
          break;
      }
    };

    ws.onerror = () => {
      setError('WebSocket connection error. Check server or network.');
      setStatus('error');
      stopMic();
    };

    ws.onclose = () => {
      stopMic();
      stopPlayback();
      wsRef.current = null;
      setStatus((prev) => (prev === 'error' ? 'error' : 'disconnected'));
    };
  }, [appendTranscript, language, refreshMetricsAndApprovals, schedulePcm24k, startMicCapture, stopMic, stopPlayback]);

  const sendText = useCallback(
    (text: string) => {
      const clean = text.trim();
      if (!clean) return;
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        stopPlayback();
        wsRef.current.send(JSON.stringify({ type: 'text', text: clean }));
      }
    },
    [stopPlayback],
  );

  const resolveApproval = useCallback(
    async (approvalId: string, approved: boolean) => {
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: 'approve_pending', approval_id: approvalId, approved }));
      } else {
        await api.resolveLiveApproval(approvalId, approved, language);
        setPendingApprovals((prev) => prev.filter((p) => p.id !== approvalId));
        if (approved) onDoneRef.current?.();
      }
      refreshMetricsAndApprovals();
    },
    [language, refreshMetricsAndApprovals],
  );

  const bargeIn = useCallback(() => {
    stopPlayback();
  }, [stopPlayback]);

  const avgSessionLatencyMs =
    latencies.length > 0 ? Math.round(latencies.reduce((a, b) => a + b, 0) / latencies.length) : null;

  return {
    status,
    micActive,
    aiSpeaking,
    muted,
    setMuted,
    micLevel,
    error,
    modelName,
    transcripts,
    steps,
    pendingApprovals,
    signatureRequest,
    setSignatureRequest,
    whatsappAction,
    setWhatsappAction,
    whatsappBatch,
    setWhatsappBatch,
    shopSettingsCard,
    setShopSettingsCard,
    lastLatencyMs,
    avgSessionLatencyMs,
    metrics,
    connectAndTalk,
    disconnect,
    sendText,
    resolveApproval,
    bargeIn,
    refreshMetricsAndApprovals,
  };
}
