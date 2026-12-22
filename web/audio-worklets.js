// Runs on the audio thread. The page's AudioContext keeps the device's own
// sample rate, and these two processors convert to and from the agent's rates.

const RATE_UP = 16000;
const RATE_DOWN = 24000;
const CHUNK = 320; // 20 ms at 16 kHz

class Microphone extends AudioWorkletProcessor {
  constructor() {
    super();
    this.step = sampleRate / RATE_UP;
    this.sum = 0;
    this.count = 0;
    this.position = 0;
    this.chunk = new Int16Array(CHUNK);
    this.filled = 0;
  }

  // Averages the input samples that fall inside each output sample.
  process([input]) {
    const samples = input[0];
    if (!samples) return true;
    for (const sample of samples) {
      this.sum += sample;
      this.count += 1;
      this.position += 1;
      if (this.position < this.step) continue;
      this.position -= this.step;
      const value = Math.max(-1, Math.min(1, this.sum / this.count));
      this.sum = this.count = 0;
      this.chunk[this.filled++] = value * 32767;
      if (this.filled === CHUNK) {
        this.port.postMessage(this.chunk.buffer, [this.chunk.buffer]);
        this.chunk = new Int16Array(CHUNK);
        this.filled = 0;
      }
    }
    return true;
  }
}

class Speaker extends AudioWorkletProcessor {
  constructor() {
    super();
    this.step = RATE_DOWN / sampleRate;
    this.queue = [];
    this.offset = 0;
    this.previous = 0;
    this.port.onmessage = ({ data }) => {
      if (data === 'clear') {
        this.queue = [];
        this.offset = 0;
      } else if (data === 'drain') {
        this.draining = true;
      } else {
        this.queue.push(new Int16Array(data));
      }
    };
  }

  process(_inputs, [output]) {
    const channel = output[0];
    for (let i = 0; i < channel.length; i++) channel[i] = this.next();
    for (let c = 1; c < output.length; c++) output[c].set(channel);
    if (this.draining && !this.queue.length) {
      this.draining = false;
      this.port.postMessage('drained');
    }
    return true;
  }

  // Linear interpolation between neighbouring samples.
  next() {
    while (this.queue.length && this.offset >= this.queue[0].length) {
      this.offset -= this.queue[0].length;
      this.previous = this.queue[0][this.queue[0].length - 1] / 32768;
      this.queue.shift();
    }
    if (!this.queue.length) {
      this.offset = 0;
      this.previous = 0;
      return 0;
    }
    const samples = this.queue[0];
    const index = Math.floor(this.offset);
    const before = index ? samples[index - 1] / 32768 : this.previous;
    const value = before + (samples[index] / 32768 - before) * (this.offset - index);
    this.offset += this.step;
    return value;
  }
}

registerProcessor('microphone', Microphone);
registerProcessor('speaker', Speaker);
