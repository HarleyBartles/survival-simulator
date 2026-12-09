export function scenarioClock(startTimeSeconds: number, elapsedSeconds: number): string {
  return scenarioClockWithSeconds(startTimeSeconds, elapsedSeconds);
}

export function scenarioClockWithSeconds(startTimeSeconds: number, elapsedSeconds: number): string {
  const total = startTimeSeconds + elapsedSeconds;
  const day = Math.floor(total / 86400) + 1;
  const hours = Math.floor(total % 86400 / 3600);
  const minutes = Math.floor(total % 3600 / 60);
  const seconds = Math.floor(total % 60);
  return `Day ${day} · ${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
}

export function formatElapsedTime(elapsedSeconds: number): string {
  const total = Math.max(0, Math.floor(elapsedSeconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor(total % 3600 / 60);
  const seconds = total % 60;
  return `${hours}h ${minutes}m ${seconds}s`;
}
