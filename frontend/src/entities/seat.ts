import { words } from '../words';
import type { SeatPose } from './character';

// What a person does on a seat. The map's Stations layer uses these words in
// its property "kind", and art/pack.py checks them there.
const SEAT_KINDS = [
  'table',
  'computer',
  'sofa',
  'bean-bag',
  'bench',
  'treadmill',
  'punching-bag',
] as const;
export type SeatKind = (typeof SEAT_KINDS)[number];

// A seat: one point of the map's "Stations" layer. x and y are where the
// bottom middle of the sitting picture's frame goes, or, for a pose that
// plays (on a treadmill, at a punching bag), where the feet of the standing
// character are, in screen pixels.
export type Station = { name: string; x: number; y: number; kind: SeatKind; pose: SeatPose };

export function isSeatKind(value: unknown): value is SeatKind {
  return (SEAT_KINDS as readonly unknown[]).includes(value);
}

// What a person on this seat is doing, in the words of the language that
// shows now: "at the computer". The compiler stops here when a kind of seat
// has no words.
export function activityOn(seat: Station): string {
  return words().activity[seat.kind];
}

// A person at a computer, or on a treadmill, looks at a screen: the monitor,
// or the treadmill's console. At the usual height the name and the time would
// lie over it. So there they stand this much higher, in screen pixels: at a
// computer 16 map pixels, and they end at the monitor's upper edge; on a
// treadmill 8, and they end 1 pixel above the treadmill's top.
const LIFTS: Partial<Record<SeatKind, number>> = { computer: 32, treadmill: 16 };

// The point that a name tag is placed by for a person on this seat. The
// hint of E above a free seat uses it too. It is the seat's own point,
// except at a computer and on a treadmill: there it lies higher.
export function tagPointOf(seat: Station): { x: number; y: number } {
  return { x: seat.x, y: seat.y - (LIFTS[seat.kind] ?? 0) };
}

// How long someone has been sitting, written short, in the language that
// shows now. In English: "now" in the first minute, then "12 min", and
// "1 h 05" from an hour on.
export function sittingTime(milliseconds: number): string {
  const minutes = Math.floor(Math.max(milliseconds, 0) / 60_000);
  if (minutes < 1) return words().satNow;
  if (minutes < 60) return words().satMinutes(minutes);
  return words().satHours(Math.floor(minutes / 60), minutes % 60);
}
