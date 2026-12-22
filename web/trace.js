// The call trace: your voice above the line, the agent's below, newest on the
// right. The silence before each answer is marked with its measured length.

const SECONDS = 12;
const TICK_MS = 50;
const COLORS = { you: '#FBF8F2', agent: '#E4572E', line: '#4A4339', gap: '#C9C0B2' };

export class Trace {
  constructor(canvas) {
    this.canvas = canvas;
    this.ink = canvas.getContext('2d');
    this.bars = [];
    this.gaps = [];
    new ResizeObserver(() => this.resize()).observe(canvas);
    this.resize();
  }

  resize() {
    const ratio = window.devicePixelRatio || 1;
    this.width = this.canvas.clientWidth;
    this.height = this.canvas.clientHeight;
    this.canvas.width = this.width * ratio;
    this.canvas.height = this.height * ratio;
    this.ink.setTransform(ratio, 0, 0, ratio, 0, 0);
    this.draw();
  }

  start(levels) {
    this.bars = [];
    this.gaps = [];
    this.levels = levels;
    let last = 0;
    const frame = (now) => {
      this.running = requestAnimationFrame(frame);
      if (now - last < TICK_MS) return;
      last = now;
      this.bars.push({ at: now, ...this.levels() });
      const oldest = now - (SECONDS + 1) * 1000;
      while (this.bars.length && this.bars[0].at < oldest) this.bars.shift();
      this.gaps = this.gaps.filter((gap) => gap.end > oldest);
      this.draw(now);
    };
    this.running = requestAnimationFrame(frame);
  }

  stop() {
    cancelAnimationFrame(this.running);
  }

  addGap(ms) {
    const end = performance.now();
    this.gaps.push({ start: end - ms, end, ms });
  }

  draw(now = this.bars.at(-1)?.at ?? 0) {
    const { ink, width, height } = this;
    const middle = height / 2;
    const x = (at) => width - 20 - ((now - at) / 1000 / SECONDS) * width;
    ink.clearRect(0, 0, width, height);
    ink.fillStyle = COLORS.line;
    ink.fillRect(0, middle - 0.5, width, 1);

    const reach = middle - 34;
    const barWidth = Math.max(2, ((TICK_MS / 1000 / SECONDS) * width) * 0.6);
    for (const bar of this.bars) {
      ink.fillStyle = COLORS.you;
      ink.fillRect(x(bar.at), middle - 2 - bar.you * reach, barWidth, bar.you * reach);
      ink.fillStyle = COLORS.agent;
      ink.fillRect(x(bar.at), middle + 2, barWidth, bar.agent * reach);
    }

    ink.font = '500 13px "IBM Plex Mono", monospace';
    ink.textAlign = 'center';
    for (const gap of this.gaps) {
      const from = x(gap.start);
      const to = x(gap.end);
      ink.fillStyle = COLORS.gap;
      ink.fillRect(from, middle - 1.5, to - from, 3);
      ink.fillRect(from, middle - 7, 1.5, 14);
      ink.fillRect(to, middle - 7, 1.5, 14);
      ink.fillText(`${gap.ms} ms`, (from + to) / 2, middle - 14);
    }
  }
}

export function levelMeter(analyser) {
  const samples = new Float32Array(analyser.fftSize);
  return () => {
    analyser.getFloatTimeDomainData(samples);
    let sum = 0;
    for (const sample of samples) sum += sample * sample;
    return Math.min(1, Math.sqrt(sum / samples.length) * 5);
  };
}
