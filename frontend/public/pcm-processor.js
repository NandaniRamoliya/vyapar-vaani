/**
 * AudioWorkletProcessor: captures microphone audio at the device's native sample rate
 * (typically 48 kHz or 44.1 kHz) and downsamples to 16 kHz Int16 mono PCM for Gemini Live API.
 */
class Pcm16Processor extends AudioWorkletProcessor {
  constructor() {
    super();
    this._targetRate = 16000;
    this._chunkSamples = 1600; // 100ms at 16kHz
    this._outBuffer = new Int16Array(this._chunkSamples);
    this._outOffset = 0;
    this._phase = 0;
    this._prevSample = 0;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || !input[0] || input[0].length === 0) return true;
    const channel = input[0];
    const ratio = sampleRate / this._targetRate;

    // Simple linear-interpolated downsampler
    let sumSq = 0;
    for (let i = 0; i < channel.length; i++) {
      sumSq += channel[i] * channel[i];
    }
    const rms = Math.sqrt(sumSq / channel.length);

    if (ratio <= 1.01) {
      for (let i = 0; i < channel.length; i++) {
        this._pushSample(channel[i], rms);
      }
    } else {
      let pos = this._phase;
      while (pos < channel.length) {
        const idx = Math.floor(pos);
        const frac = pos - idx;
        const s0 = idx === 0 && pos < 1 ? this._prevSample : channel[idx];
        const s1 = idx + 1 < channel.length ? channel[idx + 1] : channel[idx];
        const sample = s0 + (s1 - s0) * frac;
        this._pushSample(sample, rms);
        pos += ratio;
      }
      this._phase = pos - channel.length;
      this._prevSample = channel[channel.length - 1];
    }
    return true;
  }

  _pushSample(sample, rms) {
    const clamped = Math.max(-1, Math.min(1, sample));
    this._outBuffer[this._outOffset++] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
    if (this._outOffset >= this._chunkSamples) {
      const copy = new Int16Array(this._outBuffer);
      this.port.postMessage({ pcm: copy.buffer, rms }, [copy.buffer]);
      this._outOffset = 0;
    }
  }
}

registerProcessor('pcm-16-processor', Pcm16Processor);
