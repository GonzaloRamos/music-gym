/**
 * Music Gym — Sample-Accurate Audio Engine
 * Combines:
 *   1. External AudioWorklet metronome (/audio/metronome.worklet.js) — strict CSP compliant
 *   2. Offline Web Audio plucked-string synth playing manifest.notes
 *   3. Warm chord-pad backing playing manifest.harmony_chords
 *   4. Hardware output timestamp (`getOutputTimestamp()`) for tight rAF cursor sync
 *   5. es-AR transition voice cues (scheduled off beat 1)
 */

import type { HarmonyChord, ManifestNote, ManifestRound } from '../types/api';
import { cancelSpeechCues, speakCueEsAR } from './speechCue';

export interface BeatEvent {
  isCountIn: boolean;
  beat: number;
  meterCount: number;
  effectiveBpm: number;
  audioTime: number;
}

export interface AudioMixSettings {
  metronomeVolume: number;
  metronomeMuted: boolean;
  synthEnabled: boolean;
  synthVolume: number;
  padEnabled: boolean;
  padVolume: number;
  voiceCuesEnabled: boolean;
}

export const DEFAULT_MIX: AudioMixSettings = {
  metronomeVolume: 0.75,
  metronomeMuted: false,
  synthEnabled: true,
  synthVolume: 0.5,
  padEnabled: true,
  padVolume: 0.28,
  voiceCuesEnabled: true,
};

function midiToFreq(midi: number): number {
  return 440 * Math.pow(2, (midi - 69) / 12);
}

export class MusicGymAudioEngine {
  private ctx: AudioContext | null = null;
  private workletNode: AudioWorkletNode | null = null;
  private workletReady = false;
  private fallbackTimer: number | null = null;

  private masterGain: GainNode | null = null;
  private synthGain: GainNode | null = null;
  private padGain: GainNode | null = null;

  private mix: AudioMixSettings = { ...DEFAULT_MIX };
  private running = false;
  private bpm = 90;
  private manualFactor = 1.0;
  private meterCount = 4;

  // Timeline tracking (for audible output timestamp -> round elapsed seconds)
  private roundBaseAudibleS = 0;
  private roundStartedAtCtxTime = 0;
  private countInRemaining = 0;
  private inCountIn = false;

  // Note & chord scheduler state
  private activeRound: ManifestRound | null = null;
  private lastScheduledNoteKey = '';
  private activePadOscs: OscillatorNode[] = [];
  private activePadGainNode: GainNode | null = null;
  private beatListeners = new Set<(ev: BeatEvent) => void>();

  // Fallback metronome scheduler state (when AudioWorklet is unavailable)
  private fallbackNextBeatTime = 0;
  private fallbackBeat = 0;

  async init(): Promise<void> {
    if (this.ctx) {
      if (this.ctx.state === 'suspended') {
        await this.ctx.resume();
      }
      return;
    }

    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;

    this.ctx = new AudioCtx({ latencyHint: 'interactive' });
    this.masterGain = this.ctx.createGain();
    this.masterGain.gain.value = 0.9;
    this.masterGain.connect(this.ctx.destination);

    this.synthGain = this.ctx.createGain();
    this.synthGain.gain.value = this.mix.synthEnabled ? this.mix.synthVolume : 0;
    this.synthGain.connect(this.masterGain);

    this.padGain = this.ctx.createGain();
    this.padGain.gain.value = this.mix.padEnabled ? this.mix.padVolume : 0;
    this.padGain.connect(this.masterGain);

    if (this.ctx.audioWorklet) {
      try {
        await this.ctx.audioWorklet.addModule('/audio/metronome.worklet.js');
        this.workletNode = new AudioWorkletNode(this.ctx, 'mgym-metronome', {
          numberOfInputs: 0,
          numberOfOutputs: 1,
          outputChannelCount: [2],
        });
        this.workletNode.connect(this.masterGain);
        this.workletNode.port.onmessage = (ev: MessageEvent<BeatEvent & { type?: string }>) => {
          const data = ev.data;
          if (data && data.type === 'beat') {
            this.handleBeatEvent(data);
          }
        };
        this.workletNode.port.postMessage({
          type: 'setVolume',
          volume: this.mix.metronomeVolume,
          muted: this.mix.metronomeMuted,
        });
        this.workletReady = true;
      } catch {
        this.workletReady = false;
      }
    }
  }

  onBeat(listener: (ev: BeatEvent) => void): () => void {
    this.beatListeners.add(listener);
    return () => {
      this.beatListeners.delete(listener);
    };
  }

  setMix(partial: Partial<AudioMixSettings>): void {
    this.mix = { ...this.mix, ...partial };
    if (this.workletNode) {
      this.workletNode.port.postMessage({
        type: 'setVolume',
        volume: this.mix.metronomeVolume,
        muted: this.mix.metronomeMuted,
      });
    }
    if (this.synthGain && this.ctx) {
      this.synthGain.gain.setTargetAtTime(
        this.mix.synthEnabled ? this.mix.synthVolume : 0,
        this.ctx.currentTime,
        0.02
      );
    }
    if (this.padGain && this.ctx) {
      this.padGain.gain.setTargetAtTime(
        this.mix.padEnabled ? this.mix.padVolume : 0,
        this.ctx.currentTime,
        0.05
      );
    }
  }

  /**
   * Returns hardware-aligned audible time in seconds using getOutputTimestamp().
   */
  getAudibleContextTime(): number {
    if (!this.ctx) return 0;
    if (typeof this.ctx.getOutputTimestamp === 'function') {
      const ts = this.ctx.getOutputTimestamp();
      if (typeof ts.contextTime === 'number' && ts.contextTime > 0) {
        return ts.contextTime;
      }
    }
    const baseLat = this.ctx.baseLatency ?? 0;
    return Math.max(0, this.ctx.currentTime - baseLat);
  }

  getElapsedRoundSeconds(): number {
    if (!this.running || !this.ctx) return this.roundBaseAudibleS;
    if (this.inCountIn) return this.roundBaseAudibleS;
    const now = this.getAudibleContextTime();
    return Math.max(0, this.roundBaseAudibleS + (now - this.roundStartedAtCtxTime));
  }

  async startRound(
    round: ManifestRound,
    options: {
      bpm: number;
      manualFactor: number;
      startAtSeconds?: number;
      countInBeats?: number;
    }
  ): Promise<void> {
    await this.init();
    if (!this.ctx) return;
    if (this.ctx.state === 'suspended') {
      await this.ctx.resume();
    }

    this.activeRound = round;
    this.bpm = options.bpm;
    this.manualFactor = options.manualFactor;
    this.meterCount = round.meter_count || 4;
    this.roundBaseAudibleS = options.startAtSeconds ?? 0;
    this.countInRemaining = options.countInBeats ?? this.meterCount;
    this.inCountIn = this.countInRemaining > 0;
    this.roundStartedAtCtxTime = this.getAudibleContextTime();
    this.lastScheduledNoteKey = '';
    this.running = true;

    this.startChordPad(round.harmony_chords[0]);

    if (this.workletReady && this.workletNode) {
      this.workletNode.port.postMessage({
        type: 'start',
        bpm: this.bpm,
        manualFactor: this.manualFactor,
        meterCount: this.meterCount,
        subdiv: round.subdiv,
        countInBeats: this.countInRemaining,
      });
    } else {
      this.startFallbackScheduler();
    }
  }

  /**
   * Standalone metronome start (e.g., Onboarding Ramp Calibration Test).
   */
  async startMetronomeOnly(bpm: number, meterCount = 4, countInBeats = 0): Promise<void> {
    await this.init();
    if (!this.ctx) return;
    if (this.ctx.state === 'suspended') {
      await this.ctx.resume();
    }
    this.activeRound = null;
    this.bpm = bpm;
    this.manualFactor = 1.0;
    this.meterCount = meterCount;
    this.countInRemaining = countInBeats;
    this.inCountIn = countInBeats > 0;
    this.roundBaseAudibleS = 0;
    this.roundStartedAtCtxTime = this.getAudibleContextTime();
    this.running = true;

    if (this.workletReady && this.workletNode) {
      this.workletNode.port.postMessage({
        type: 'start',
        bpm: this.bpm,
        manualFactor: 1.0,
        meterCount,
        subdiv: 4,
        countInBeats,
      });
    } else {
      this.startFallbackScheduler();
    }
  }

  setTempo(bpm: number, manualFactor?: number): void {
    // Re-anchor elapsed time seamlessly before changing factor
    if (this.running && !this.inCountIn) {
      this.roundBaseAudibleS = this.getElapsedRoundSeconds();
      this.roundStartedAtCtxTime = this.getAudibleContextTime();
    }
    this.bpm = bpm;
    if (manualFactor !== undefined) {
      this.manualFactor = manualFactor;
    }
    if (this.workletReady && this.workletNode) {
      this.workletNode.port.postMessage({
        type: 'setTempo',
        bpm: this.bpm,
        manualFactor: this.manualFactor,
        meterCount: this.meterCount,
      });
    }
  }

  triggerTransitionCue(kind: 'stage' | 'round', spokenText?: string): void {
    // Never fire on beat 1 — schedule slight offset onto beat 2-3 window
    const beatMs = 60000 / Math.max(40, this.bpm * this.manualFactor);
    const offsetMs = Math.min(350, Math.round(beatMs * 0.45));
    window.setTimeout(() => {
      if (!this.running) return;
      if (this.workletReady && this.workletNode) {
        this.workletNode.port.postMessage({ type: 'stageChime', kind });
      } else {
        this.playSoftChime(kind);
      }
      if (spokenText) {
        speakCueEsAR(spokenText, this.mix.voiceCuesEnabled);
      }
    }, offsetMs);
  }

  /**
   * Plays a plucked-string note from manifest.notes when cursor crosses into a new note.
   */
  triggerPluckedNoteIfNew(note: ManifestNote | null, passIndex: number): void {
    if (!note || !this.ctx || !this.synthGain || !this.mix.synthEnabled || this.inCountIn) return;
    const key = `${passIndex}:${note.note_id}`;
    if (key === this.lastScheduledNoteKey) return;
    this.lastScheduledNoteKey = key;

    const isBass = this.activeRound?.technique === 'bass_fundamentals';
    this.playPluck(note.midi, isBass ? 0.32 : 0.22, isBass);
  }

  /**
   * Short demo arpeggio preview for Onboarding level selector (audible reference).
   */
  async playLevelPreview(level: 'beginner' | 'intermediate' | 'advanced'): Promise<void> {
    await this.init();
    if (!this.ctx) return;
    if (this.ctx.state === 'suspended') {
      await this.ctx.resume();
    }
    const notes = [45, 48, 50, 52, 55, 57, 60, 57];
    const stepMs = level === 'beginner' ? 230 : level === 'intermediate' ? 145 : 95;
    notes.forEach((midi, idx) => {
      window.setTimeout(() => {
        this.playPluck(midi, 0.2, false);
      }, idx * stepMs);
    });
  }

  pause(): number {
    const elapsed = this.getElapsedRoundSeconds();
    this.roundBaseAudibleS = elapsed;
    this.running = false;
    this.stopAudioNodes();
    return elapsed;
  }

  stop(): void {
    this.running = false;
    this.roundBaseAudibleS = 0;
    this.inCountIn = false;
    this.stopAudioNodes();
    cancelSpeechCues();
  }

  private stopAudioNodes(): void {
    if (this.workletReady && this.workletNode) {
      this.workletNode.port.postMessage({ type: 'stop' });
    }
    if (this.fallbackTimer !== null) {
      window.clearInterval(this.fallbackTimer);
      this.fallbackTimer = null;
    }
    this.stopChordPad();
  }

  private handleBeatEvent(ev: BeatEvent): void {
    if (ev.isCountIn) {
      this.inCountIn = true;
    } else if (this.inCountIn) {
      // Transition from count-in to beat 1 of bar 1!
      this.inCountIn = false;
      this.roundStartedAtCtxTime = ev.audioTime || this.getAudibleContextTime();
    }
    // Rotate harmony chord on bar downbeats if round has multiple chords
    if (!ev.isCountIn && ev.beat === 1 && this.activeRound && this.activeRound.harmony_chords.length > 1) {
      const barIdx = Math.floor(this.getElapsedRoundSeconds() / Math.max(1, (60 / this.bpm) * this.meterCount));
      const chord = this.activeRound.harmony_chords[barIdx % this.activeRound.harmony_chords.length];
      this.startChordPad(chord);
    }
    this.beatListeners.forEach((fn) => fn(ev));
  }

  private playPluck(midi: number, durationS: number, isBass: boolean): void {
    if (!this.ctx || !this.synthGain) return;
    const now = this.ctx.currentTime;
    const freq = midiToFreq(midi);

    const osc = this.ctx.createOscillator();
    osc.type = isBass ? 'triangle' : 'sawtooth';
    osc.frequency.setValueAtTime(freq, now);

    const filter = this.ctx.createBiquadFilter();
    filter.type = 'lowpass';
    filter.frequency.setValueAtTime(isBass ? freq * 4.5 : Math.min(4800, freq * 6.5), now);
    filter.frequency.exponentialRampToValueAtTime(Math.max(180, freq * 1.6), now + durationS);

    const env = this.ctx.createGain();
    env.gain.setValueAtTime(0.001, now);
    env.gain.linearRampToValueAtTime(0.45, now + 0.006);
    env.gain.exponentialRampToValueAtTime(0.001, now + durationS);

    osc.connect(filter);
    filter.connect(env);
    env.connect(this.synthGain);

    osc.start(now);
    osc.stop(now + durationS + 0.02);
  }

  private startChordPad(chord?: HarmonyChord): void {
    this.stopChordPad();
    if (!chord || !this.ctx || !this.padGain || !this.mix.padEnabled) return;

    const now = this.ctx.currentTime;
    const groupGain = this.ctx.createGain();
    groupGain.gain.setValueAtTime(0.001, now);
    groupGain.gain.linearRampToValueAtTime(0.22 / Math.max(1, chord.midi_notes.length), now + 0.35);

    const filter = this.ctx.createBiquadFilter();
    filter.type = 'lowpass';
    filter.frequency.setValueAtTime(920, now);

    groupGain.connect(filter);
    filter.connect(this.padGain);

    const oscs: OscillatorNode[] = [];
    for (const midi of chord.midi_notes) {
      const osc = this.ctx.createOscillator();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(midiToFreq(midi), now);
      osc.connect(groupGain);
      osc.start(now);
      oscs.push(osc);
    }

    this.activePadOscs = oscs;
    this.activePadGainNode = groupGain;
  }

  private stopChordPad(): void {
    if (!this.ctx) {
      this.activePadOscs = [];
      this.activePadGainNode = null;
      return;
    }
    const now = this.ctx.currentTime;
    if (this.activePadGainNode) {
      try {
        this.activePadGainNode.gain.cancelScheduledValues(now);
        this.activePadGainNode.gain.setTargetAtTime(0.0001, now, 0.06);
      } catch {
        // ignore
      }
    }
    const oscs = this.activePadOscs;
    this.activePadOscs = [];
    this.activePadGainNode = null;
    window.setTimeout(() => {
      for (const osc of oscs) {
        try {
          osc.stop();
          osc.disconnect();
        } catch {
          // ignore
        }
      }
    }, 180);
  }

  private playSoftChime(kind: 'stage' | 'round'): void {
    if (!this.ctx || !this.masterGain || this.mix.metronomeMuted) return;
    const now = this.ctx.currentTime;
    const osc = this.ctx.createOscillator();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(kind === 'round' ? 784 : 587.33, now);
    const gain = this.ctx.createGain();
    gain.gain.setValueAtTime(0.001, now);
    gain.gain.linearRampToValueAtTime(0.16 * this.mix.metronomeVolume, now + 0.01);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.16);
    osc.connect(gain);
    gain.connect(this.masterGain);
    osc.start(now);
    osc.stop(now + 0.18);
  }

  private startFallbackScheduler(): void {
    if (!this.ctx) return;
    if (this.fallbackTimer !== null) {
      window.clearInterval(this.fallbackTimer);
    }
    this.fallbackNextBeatTime = this.ctx.currentTime + 0.03;
    this.fallbackBeat = 0;

    this.fallbackTimer = window.setInterval(() => {
      if (!this.ctx || !this.running) return;
      const effBpm = Math.max(30, Math.min(360, this.bpm * this.manualFactor));
      const secPerBeat = 60.0 / effBpm;

      while (this.fallbackNextBeatTime < this.ctx.currentTime + 0.1) {
        const beatTime = this.fallbackNextBeatTime;
        const isCountIn = this.countInRemaining > 0;
        let beatNum: number;
        if (isCountIn) {
          beatNum = this.meterCount - this.countInRemaining + 1;
          this.countInRemaining -= 1;
        } else {
          this.fallbackBeat = (this.fallbackBeat % this.meterCount) + 1;
          beatNum = this.fallbackBeat;
        }
        this.scheduleFallbackClick(beatTime, beatNum === 1, isCountIn);
        this.handleBeatEvent({
          isCountIn,
          beat: beatNum,
          meterCount: this.meterCount,
          effectiveBpm: effBpm,
          audioTime: beatTime,
        });
        this.fallbackNextBeatTime += secPerBeat;
      }
    }, 25);
  }

  private scheduleFallbackClick(time: number, isAccent: boolean, isCountIn: boolean): void {
    if (!this.ctx || !this.masterGain || this.mix.metronomeMuted) return;
    const osc = this.ctx.createOscillator();
    const gain = this.ctx.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(
      isCountIn ? (isAccent ? 1240 : 880) : isAccent ? 1480 : 980,
      time
    );
    gain.gain.setValueAtTime(0.001, time);
    gain.gain.linearRampToValueAtTime((isAccent ? 0.55 : 0.32) * this.mix.metronomeVolume, time + 0.002);
    gain.gain.exponentialRampToValueAtTime(0.001, time + 0.03);
    osc.connect(gain);
    gain.connect(this.masterGain);
    osc.start(time);
    osc.stop(time + 0.035);
  }
}

export const sharedAudioEngine = new MusicGymAudioEngine();
