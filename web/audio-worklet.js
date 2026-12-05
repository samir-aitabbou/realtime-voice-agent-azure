// Microphone capture: resamples the context rate (44.1/48 kHz) to 24 kHz PCM16 mono,
// posts 50 ms chunks (1200 samples) and an input level for the meter.
const TARGET_RATE = 24000;
const CHUNK = 1200;

class CaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / TARGET_RATE;
    this.pending = new Float32Array(0);
    this.pos = 0;
    this.out = new Int16Array(CHUNK);
    this.outLen = 0;
    this.levelAcc = 0;
    this.levelN = 0;
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (!channel) return true;

    const merged = new Float32Array(this.pending.length + channel.length);
    merged.set(this.pending);
    merged.set(channel, this.pending.length);

    while (this.pos + 1 < merged.length) {
      const i = Math.floor(this.pos);
      const frac = this.pos - i;
      const s = merged[i] * (1 - frac) + merged[i + 1] * frac;
      this.levelAcc += s * s;
      this.levelN += 1;
      const c = Math.max(-1, Math.min(1, s));
      this.out[this.outLen++] = c < 0 ? c * 0x8000 : c * 0x7fff;
      if (this.outLen === CHUNK) {
        this.port.postMessage({ pcm: this.out.buffer, level: Math.sqrt(this.levelAcc / this.levelN) }, [this.out.buffer]);
        this.out = new Int16Array(CHUNK);
        this.outLen = 0;
        this.levelAcc = 0;
        this.levelN = 0;
      }
      this.pos += this.ratio;
    }
    const consumed = Math.floor(this.pos);
    this.pending = merged.slice(consumed);
    this.pos -= consumed;
    return true;
  }
}

registerProcessor("capture-processor", CaptureProcessor);
