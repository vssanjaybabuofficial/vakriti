// Mic capture (16 kHz PCM16 + VAD) and gapless 24 kHz playback with instant flush on barge-in.

export type MicHandle = { stop: () => void };

export async function startMic(
  onPcm: (pcm: ArrayBuffer) => void,
  onVad: (speech: boolean) => void,
  onLevel: (rms: number, noiseFloor: number) => void,
): Promise<MicHandle> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
  const ctx = new AudioContext();
  await ctx.audioWorklet.addModule("/pcm-worklet.js");
  const src = ctx.createMediaStreamSource(stream);
  const node = new AudioWorkletNode(ctx, "pcm-capture");
  src.connect(node);

  // Adaptive VAD: speech = RMS well above a slowly tracked noise floor (crowded-centre friendly).
  let floor = 0.01;
  let speaking = false;
  let quietFrames = 0;
  node.port.onmessage = (e: MessageEvent<{ pcm: ArrayBuffer; rms: number }>) => {
    const { pcm, rms } = e.data;
    onPcm(pcm);
    if (!speaking) floor = 0.95 * floor + 0.05 * rms;
    const isSpeech = rms > Math.max(0.02, floor * 2.5);
    if (isSpeech) {
      quietFrames = 0;
      if (!speaking) { speaking = true; onVad(true); }
    } else if (speaking && ++quietFrames >= 6) { // 600 ms of quiet
      speaking = false;
      onVad(false);
    }
    onLevel(rms, floor);
  };
  return {
    stop: () => {
      node.disconnect();
      stream.getTracks().forEach((t) => t.stop());
      void ctx.close();
    },
  };
}

export class Player {
  private ctx = new AudioContext({ sampleRate: 24000 });
  private next = 0;
  private sources: AudioBufferSourceNode[] = [];

  play(pcm: ArrayBuffer) {
    const i16 = new Int16Array(pcm);
    const f32 = new Float32Array(i16.length);
    for (let i = 0; i < i16.length; i++) f32[i] = i16[i] / 0x8000;
    const buf = this.ctx.createBuffer(1, f32.length, 24000);
    buf.copyToChannel(f32, 0);
    const src = this.ctx.createBufferSource();
    src.buffer = buf;
    src.connect(this.ctx.destination);
    const now = this.ctx.currentTime;
    this.next = Math.max(this.next, now + 0.02);
    src.start(this.next);
    this.next += buf.duration;
    this.sources.push(src);
    src.onended = () => { this.sources = this.sources.filter((s) => s !== src); };
  }

  flush() { // barge-in: stop talking the moment the citizen cuts in
    this.sources.forEach((s) => { try { s.stop(); } catch { /* already stopped */ } });
    this.sources = [];
    this.next = 0;
  }
}
