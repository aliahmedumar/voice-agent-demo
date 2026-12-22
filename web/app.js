import { Trace, levelMeter } from './trace.js';

const $ = (id) => document.getElementById(id);
const embedded = new URLSearchParams(location.search).has('embed');
if (embedded) document.body.classList.add('embed');
const trace = new Trace($('trace'));
const PART_NAMES = {
  endpointing_wait: 'Waiting to be sure you stopped',
  transcription: 'Transcribing',
  turn_detection: 'Deciding you finished',
  llm_inference: 'Language model',
  llm_tool_call: 'Writing the tool call',
  function_handler: 'Calendar or booking',
  sentence_aggregation: 'Finishing the first sentence',
  speech_synthesis: 'Starting to speak',
  output_transport: 'Sending audio',
  pipeline: 'Everything else',
};
const TOOL_NAMES = { book_call: 'Request sent to Ali', end_call: 'Ended the call' };

let call = null;


class Call {
  constructor() {
    this.replies = [];
    this.tools = new Map();
  }

  async start() {
    this.audio = new AudioContext();
    await this.audio.audioWorklet.addModule('audio-worklets.js');
    await this.audio.resume();

    this.speaker = new AudioWorkletNode(this.audio, 'speaker', { numberOfInputs: 0 });
    const agentMeter = new AnalyserNode(this.audio, { fftSize: 1024 });
    this.speaker.connect(agentMeter).connect(this.audio.destination);

    this.microphone = new AudioWorkletNode(this.audio, 'microphone', { numberOfOutputs: 0 });
    const youMeter = new AnalyserNode(this.audio, { fftSize: 1024 });
    const hasMic = await this.openMicrophone(youMeter);

    await this.connect();
    this.microphone.port.onmessage = ({ data }) => this.send(data);
    const you = levelMeter(youMeter);
    const agent = levelMeter(agentMeter);
    trace.start(() => showLevels({ you: you(), agent: agent() }));
    return hasMic;
  }

  async openMicrophone(meter) {
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      const source = this.audio.createMediaStreamSource(this.stream);
      source.connect(this.microphone);
      source.connect(meter);
      return true;
    } catch {
      // The agent still needs an audio stream to keep time by, so send silence.
      const silence = new ConstantSourceNode(this.audio, { offset: 0 });
      silence.connect(this.microphone);
      silence.start();
      return false;
    }
  }

  connect() {
    return new Promise((resolve, reject) => {
      const url = new URL('ws', location.href);
      url.searchParams.set('tz', Intl.DateTimeFormat().resolvedOptions().timeZone);
      url.protocol = url.protocol.replace('http', 'ws');
      this.socket = new WebSocket(url);
      this.socket.binaryType = 'arraybuffer';
      this.socket.onopen = resolve;
      this.socket.onerror = () => reject(new Error('Could not reach the server.'));
      this.socket.onmessage = ({ data }) => {
        if (typeof data === 'string') this.handle(JSON.parse(data));
        else this.speaker.port.postMessage(data, [data]);
      };
      this.socket.onclose = () => this.finish();
    });
  }

  send(data) {
    if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(data);
  }

  say(text) {
    this.send(JSON.stringify({ type: 'say', text }));
    addLine('you', 'You', text);
  }

  // Let audio that has already arrived play out, unless the visitor hung up.
  async finish() {
    if (this.finished) return;
    this.finished = true;
    if (!this.hungUp) {
      await Promise.race([
        new Promise((done) => {
          this.speaker.port.onmessage = done;
          this.speaker.port.postMessage('drain');
        }),
        new Promise((done) => setTimeout(done, 8000)),
      ]);
    }
    this.stop();
    if (call === this) {
      call = null;
      showIdle(this.refusal || 'Call ended.');
    }
  }

  stop() {
    trace.stop();
    this.stream?.getTracks().forEach((track) => track.stop());
    this.socket?.close();
    if (this.audio?.state !== 'closed') this.audio?.close();
  }

  handle(message) {
    switch (message.type) {
      case 'interrupt':
        this.speaker.port.postMessage('clear');
        break;
      case 'user_partial':
        this.partial ??= addLine('you pending', 'You', '');
        setText(this.partial, message.text);
        break;
      case 'user_text':
        this.partial ??= addLine('you', 'You', '');
        this.partial.classList.remove('pending');
        setText(this.partial, message.text);
        this.partial = null;
        break;
      case 'agent_text':
        this.answer ??= addLine('agent', 'Assistant', '');
        setText(this.answer, `${this.answer.lastChild.textContent} ${message.text}`.trim());
        break;
      case 'agent_done':
        if (message.interrupted) this.answer?.classList.add('cut');
        this.answer = null;
        break;
      case 'tool_call':
        this.tools.set(message.id, addTool(message));
        break;
      case 'tool_result':
        this.showResult(message);
        break;
      case 'latency':
        this.showLatency(message);
        break;
      case 'ask_email':
        $('email').hidden = false;
        $('address').focus();
        break;
      case 'email':
        $('email').hidden = message.accepted;
        $('email-error').textContent = message.accepted ? '' : 'That does not look like an email address. Check it and try again.';
        break;
      case 'refused':
        this.refusal = message.message;
        this.hungUp = true;
        break;
      case 'error':
        $('status').textContent = message.message;
        break;
    }
  }

  showResult({ id, name, result }) {
    const row = this.tools.get(id);
    if (row) row.querySelector('.out').textContent = describe(name, result);
    if (result?.status === 'sent') showTicket(result);
  }

  showLatency({ total_ms: total, parts }) {
    this.replies.push(total);
    trace.addGap(total);
    $('big').hidden = false;
    $('last').textContent = total;
    const sorted = [...this.replies].sort((a, b) => a - b);
    const middle = sorted.length >> 1;
    const median = sorted.length % 2 ? sorted[middle] : Math.round((sorted[middle - 1] + sorted[middle]) / 2);
    $('median').textContent = `Median ${median} ms over ${this.replies.length} ${this.replies.length === 1 ? 'reply' : 'replies'}, from the moment you stop talking to the first sound leaving the server.`;
    // A reply that used a tool runs the model twice, so stages can repeat.
    const stages = new Map();
    for (const { key, label, ms } of parts) {
      const name = PART_NAMES[key] ?? label;
      stages.set(name, (stages.get(name) ?? 0) + ms);
    }
    $('parts').replaceChildren(...[...stages].map(([name, ms]) => {
      const row = document.createElement('li');
      const bar = document.createElement('i');
      bar.style.width = `${(ms / total) * 100}%`;
      row.append(span(name), span(`${ms} ms`), bar);
      return row;
    }));
  }
}

function span(text, className = '') {
  const element = document.createElement('span');
  element.textContent = text;
  element.className = className;
  return element;
}

function showLevels(levels) {
  $('orb').style.setProperty('--you', levels.you.toFixed(2));
  $('orb').style.setProperty('--agent', levels.agent.toFixed(2));
  return levels;
}

function append(row) {
  const log = $('log');
  log.querySelector('.empty')?.remove();
  log.append(row);
  log.scrollTop = log.scrollHeight;
  return row;
}

function addLine(className, who, text) {
  const row = document.createElement('li');
  row.className = className;
  row.append(span(who, 'who'), span(text));
  if (text) $('caption').textContent = text;
  return append(row);
}

function setText(row, text) {
  row.lastChild.textContent = text;
  $('caption').textContent = text;
  $('log').scrollTop = $('log').scrollHeight;
}

function addTool({ name, args }) {
  const row = document.createElement('li');
  row.className = 'tool';
  const values = Object.values(args).join(', ');
  row.append(span(`${name}(${values})`), span('…', 'out'));
  return append(row);
}

function describe(name, result) {
  // Booking errors are worded for the model, not for the visitor.
  if (result?.error) return name === 'book_call' ? 'Not sent yet' : result.error;
  if (result?.open_times) return result.open_times.length ? `Open: ${result.open_times.join(', ')}` : 'Fully booked that day';
  return TOOL_NAMES[name] ?? 'Done';
}

function showTicket(result) {
  const rows = { Day: result.date, Time: `${result.time} (${result.minutes} min)`, Name: result.name, About: result.topic };
  $('ticket').replaceChildren(...Object.entries(rows).flatMap(([label, value]) => {
    const term = document.createElement('dt');
    const detail = document.createElement('dd');
    term.textContent = label;
    detail.textContent = value;
    return [term, detail];
  }));
  $('ticket').hidden = false;
  $('nobooking').textContent = 'Request sent. Ali confirms by email.';
}

function reset() {
  $('log').replaceChildren();
  $('big').hidden = true;
  $('hint').hidden = true;
  $('median').textContent = 'Waiting for your first reply.';
  $('network').textContent = '';
  $('parts').replaceChildren();
  $('ticket').hidden = true;
  $('email').hidden = true;
  $('nobooking').textContent = 'Nothing booked yet.';
}

function showIdle(status) {
  $('call').textContent = 'Start the call';
  showLevels({ you: 0, agent: 0 });
  $('call').classList.remove('live');
  $('call').disabled = false;
  $('status').textContent = status;
  $('email').hidden = true;
  for (const control of $('type').elements) control.disabled = true;
}

async function measureNetwork() {
  const times = [];
  for (let i = 0; i < 4; i++) {
    const started = performance.now();
    await fetch('health', { cache: 'no-store' });
    times.push(performance.now() - started);
  }
  $('network').textContent = `Your network adds about ${Math.round(Math.min(...times))} ms on top (round trip to the server).`;
}

$('call').addEventListener('click', async () => {
  if (call) {
    call.hungUp = true;
    call.finish();
    return;
  }
  const current = (call = new Call());
  reset();
  $('call').disabled = true;
  $('status').textContent = 'Connecting. Your browser may ask to use the microphone.';
  try {
    const hasMic = await current.start();
    if (call !== current) return;
    $('call').textContent = 'Hang up';
    $('call').classList.add('live');
    $('call').disabled = false;
    $('status').textContent = hasMic
      ? 'On the call. You can interrupt it at any time.'
      : 'No microphone, so type below. It still answers out loud.';
    for (const control of $('type').elements) control.disabled = false;
    if (!embedded) measureNetwork().catch(() => {});
  } catch (error) {
    current.hungUp = true;
    current.stop();
    if (call === current) call = null;
    showIdle(`The call could not start. ${error.message}`);
  }
});

$('email').addEventListener('submit', (event) => {
  event.preventDefault();
  call?.send(JSON.stringify({ type: 'email', text: $('address').value }));
});

$('type').addEventListener('submit', (event) => {
  event.preventDefault();
  const text = $('say').value.trim();
  if (!text || !call) return;
  call.say(text);
  $('say').value = '';
});
