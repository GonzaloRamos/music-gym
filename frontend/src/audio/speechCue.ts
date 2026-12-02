/**
 * Music Gym — es-AR Spoken Transition Cues & Chime Helper
 * Rule (UX Principle 4): Voice announces upcoming rounds/stages during transition bar,
 * NEVER colliding with beat 1.
 */

export function speakCueEsAR(text: string, enabled: boolean): void {
  if (!enabled) return;
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return;
  try {
    const synth = window.speechSynthesis;
    synth.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = 'es-AR';
    utter.rate = 1.06;
    utter.pitch = 1.0;
    utter.volume = 0.85;
    const voices = synth.getVoices();
    const arVoice =
      voices.find((v) => v.lang.toLowerCase().startsWith('es-ar')) ??
      voices.find((v) => v.lang.toLowerCase().startsWith('es-419')) ??
      voices.find((v) => v.lang.toLowerCase().startsWith('es'));
    if (arVoice) {
      utter.voice = arVoice;
    }
    synth.speak(utter);
  } catch {
    // Graceful no-op when SpeechSynthesis is unavailable or blocked
  }
}

export function cancelSpeechCues(): void {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return;
  try {
    window.speechSynthesis.cancel();
  } catch {
    // ignore
  }
}
