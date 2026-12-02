/**
 * Music Gym — Sample-Accurate AudioWorklet Metronome Processor
 * Loaded as an external static asset (/audio/metronome.worklet.js) to comply with strict CSP.
 *
 * Emits crisp percussive woodblock clicks locked directly to the audio hardware sample clock:
 * - Beat 1 accent (1480 Hz) vs inner beat (980 Hz)
 * - Count-in beats (distinct 1220 Hz / 880 Hz with pre-roll flag)
 * - Stage transition double-chime (never colliding with beat 1)
 * - Posts sample-accurate beat & elapsed-time events back to main thread for UI pulse & sync.
 */

class MusicGymMetronomeProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.running = false;
    this.bpm = 90;
    this.manualFactor = 1.0;
    this.meterCount = 4;
    this.subdiv = 4;
    this.volume = 0.7;
    this.muted = false;

    this.countInRemaining = 0;
    this.currentBeat = 0; // 1-indexed inside bar once running
    this.samplesUntilNextBeat = 0;
    this.totalSamplesInStage = 0;

    // Short percussive click synthesis state (sample-accurate envelope)
    this.clickSamplesLeft = 0;
    this.clickFreq = 1000;
    this.clickPhase = 0;
    this.clickAmp = 0;

    // Optional soft transition chime (scheduled off beat 1)
    this.chimeSamplesLeft = 0;
    this.chimeFreq = 660;
    this.chimePhase = 0;
    this.chimeAmp = 0;

    this.port.onmessage = (event) => {
      const msg = event.data;
      if (!msg || typeof msg !== 'object') return;
      switch (msg.type) {
        case 'start': {
          this.bpm = clamp(Number(msg.bpm) || 90, 30, 300);
          this.manualFactor = clamp(Number(msg.manualFactor) || 1.0, 0.5, 1.5);
          this.meterCount = clamp(Number(msg.meterCount) || 4, 2, 6);
          this.subdiv = clamp(Number(msg.subdiv) || 4, 2, 6);
          this.countInRemaining = Math.max(0, Number(msg.countInBeats) || 0);
          this.currentBeat = 0;
          this.samplesUntilNextBeat = 0;
          this.totalSamplesInStage = 0;
          this.running = true;
          break;
        }
        case 'stop': {
          this.running = false;
          this.clickSamplesLeft = 0;
          this.chimeSamplesLeft = 0;
          break;
        }
        case 'setTempo': {
          if (typeof msg.bpm === 'number') {
            this.bpm = clamp(msg.bpm, 30, 300);
          }
          if (typeof msg.manualFactor === 'number') {
            this.manualFactor = clamp(msg.manualFactor, 0.5, 1.5);
          }
          if (typeof msg.meterCount === 'number') {
            this.meterCount = clamp(msg.meterCount, 2, 6);
          }
          break;
        }
        case 'setVolume': {
          this.volume = clamp(Number(msg.volume ?? 0.7), 0, 1);
          this.muted = Boolean(msg.muted);
          break;
        }
        case 'stageChime': {
          // Soft melodic fifth chime (off beat 1) for stage or round transition
          const kind = msg.kind || 'stage';
          this.chimeFreq = kind === 'round' ? 784 : 587.33;
          this.chimeSamplesLeft = Math.floor(sampleRate * 0.14);
          this.chimePhase = 0;
          this.chimeAmp = 0.28;
          break;
        }
        default:
          break;
      }
    };
  }

  triggerClick(isAccent, isCountIn) {
    this.clickSamplesLeft = Math.floor(sampleRate * (isAccent ? 0.032 : 0.022));
    this.clickPhase = 0;
    if (isCountIn) {
      this.clickFreq = isAccent ? 1240 : 880;
      this.clickAmp = isAccent ? 0.65 : 0.45;
    } else {
      this.clickFreq = isAccent ? 1480 : 980;
      this.clickAmp = isAccent ? 0.85 : 0.52;
    }
  }

  process(_inputs, outputs) {
    const output = outputs[0];
    if (!output || output.length === 0) return true;
    const ch0 = output[0];
    const ch1 = output.length > 1 ? output[1] : null;
    const frameCount = ch0.length;

    const effectiveBpm = clamp(this.bpm * this.manualFactor, 24, 360);
    const samplesPerBeat = (sampleRate * 60.0) / effectiveBpm;
    const twoPiOverSr = (2 * Math.PI) / sampleRate;

    for (let i = 0; i < frameCount; i++) {
      let sample = 0;

      if (this.running) {
        if (this.samplesUntilNextBeat <= 0) {
          if (this.countInRemaining > 0) {
            const beatNum = this.meterCount - this.countInRemaining + 1;
            const isAccent = beatNum === 1;
            this.triggerClick(isAccent, true);
            this.port.postMessage({
              type: 'beat',
              isCountIn: true,
              beat: beatNum,
              meterCount: this.meterCount,
              remainingCountIn: this.countInRemaining,
              effectiveBpm,
              audioTime: currentTime + i / sampleRate,
            });
            this.countInRemaining -= 1;
          } else {
            this.currentBeat = (this.currentBeat % this.meterCount) + 1;
            const isAccent = this.currentBeat === 1;
            this.triggerClick(isAccent, false);
            this.port.postMessage({
              type: 'beat',
              isCountIn: false,
              beat: this.currentBeat,
              meterCount: this.meterCount,
              effectiveBpm,
              audioTime: currentTime + i / sampleRate,
            });
          }
          this.samplesUntilNextBeat += samplesPerBeat;
        }
        this.samplesUntilNextBeat -= 1;
        this.totalSamplesInStage += 1;
      }

      if (this.clickSamplesLeft > 0) {
        const total = Math.floor(sampleRate * 0.032);
        const env = Math.pow(this.clickSamplesLeft / total, 2.2);
        const tone = Math.sin(this.clickPhase) + 0.35 * Math.sin(this.clickPhase * 2.1);
        sample += tone * env * this.clickAmp;
        this.clickPhase += this.clickFreq * twoPiOverSr;
        this.clickSamplesLeft -= 1;
      }

      if (this.chimeSamplesLeft > 0) {
        const total = Math.floor(sampleRate * 0.14);
        const env = Math.pow(this.chimeSamplesLeft / total, 1.5);
        const tone = Math.sin(this.chimePhase) + 0.25 * Math.sin(this.chimePhase * 1.5);
        sample += tone * env * this.chimeAmp;
        this.chimePhase += this.chimeFreq * twoPiOverSr;
        this.chimeSamplesLeft -= 1;
      }

      const outVal = this.muted ? 0 : sample * this.volume;
      ch0[i] = outVal;
      if (ch1) ch1[i] = outVal;
    }

    return true;
  }
}

function clamp(v, min, max) {
  return Math.max(min, Math.min(max, v));
}

registerProcessor('mgym-metronome', MusicGymMetronomeProcessor);
