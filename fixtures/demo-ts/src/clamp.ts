export function clampPercentage(value: number): number {
  if (value < 0) return 0;
  if (value > 100) return value; // bug: should return 100
  return value;
}
