/** Beep + vibration on scan: a high short tone for success, a low double tone for an unknown barcode. */
let ctx: AudioContext | null = null;

function tone(freq: number, ms: number, delay = 0): void {
  try {
    ctx ??= new AudioContext();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.frequency.value = freq;
    gain.gain.value = 0.15;
    osc.connect(gain).connect(ctx.destination);
    const start = ctx.currentTime + delay / 1000;
    osc.start(start);
    osc.stop(start + ms / 1000);
  } catch {
    /* audio is optional */
  }
}

export function scanOk(): void {
  tone(1200, 90);
  navigator.vibrate?.(40);
}

export function scanError(): void {
  tone(300, 150);
  tone(300, 150, 200);
  navigator.vibrate?.([80, 60, 80]);
}
