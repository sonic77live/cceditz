import type { Ease, Key, Prop, Transform } from './types.ts';

// Keyframe helpers. `t` is always the time from the start of the clip, in seconds.

/** Two keys closer than this count as the same key. */
const SAME_KEY = 0.02;

/** The properties shown in the effect controls. */
export const PROPS: { key: keyof Transform; label: string; unit: string; min?: number; max?: number }[] = [
	{ key: 'x', label: 'Position X', unit: 'px' },
	{ key: 'y', label: 'Position Y', unit: 'px' },
	{ key: 'scale', label: 'Scale', unit: '%', min: 0 },
	{ key: 'rotation', label: 'Rotation', unit: '°' },
	{ key: 'opacity', label: 'Opacity', unit: '%', min: 0, max: 100 }
];

const newKey = (time: number, value: number): Key => ({ id: crypto.randomUUID(), time, value });

/** The value of a property at time `t`. */
export function valueAt(prop: Prop, t: number): number {
	const keys = prop.keys;
	if (keys.length === 0) return prop.value;
	if (t <= keys[0].time) return keys[0].value;
	const last = keys[keys.length - 1];
	if (t >= last.time) return last.value;

	const next = keys.findIndex((k) => k.time > t);
	const a = keys[next - 1];
	const b = keys[next];
	if (a.ease === 'hold') return a.value;
	let f = (t - a.time) / (b.time - a.time);
	if (a.ease === 'ease') f = f * f * (3 - 2 * f); // smoothstep: slow in, slow out
	return a.value + (b.value - a.value) * f;
}

export const keyAt = (prop: Prop, t: number) => prop.keys.find((k) => Math.abs(k.time - t) < SAME_KEY);

function setKey(prop: Prop, t: number, value: number) {
	const key = keyAt(prop, t);
	if (key) key.value = value;
	else prop.keys = [...prop.keys, newKey(t, value)].sort((a, b) => a.time - b.time);
}

/** Changes a value. If the property is animated this sets a key at `t` (like other editors do). */
export function setValue(prop: Prop, t: number, value: number) {
	if (prop.keys.length) setKey(prop, t, value);
	else prop.value = value;
}

/** Turns animation on (one key at `t`) or off (keeps the value at `t`). */
export function toggleAnimated(prop: Prop, t: number) {
	if (prop.keys.length) {
		prop.value = valueAt(prop, t);
		prop.keys = [];
	} else {
		prop.keys = [newKey(t, prop.value)];
	}
}

/** Adds a key at `t`, or removes the one that is there. */
export function toggleKey(prop: Prop, t: number) {
	const key = keyAt(prop, t);
	if (!key) return setKey(prop, t, valueAt(prop, t));
	if (prop.keys.length === 1) return toggleAnimated(prop, t);
	prop.keys = prop.keys.filter((k) => k !== key);
}

/** The key before (`-1`) or after (`1`) time `t`, if any. */
export function neighbourKey(prop: Prop, t: number, direction: -1 | 1) {
	const eps = SAME_KEY / 2;
	return direction < 0
		? prop.keys.findLast((k) => k.time < t - eps)
		: prop.keys.find((k) => k.time > t + eps);
}

/** All times (seconds from clip start) that have a key on any property. */
export const keyTimes = (transform: Transform) => [
	...new Set(Object.values(transform).flatMap((p) => p.keys.map((k) => k.time)))
];

/** Every key of a clip, with the property it belongs to. */
export const allKeys = (transform: Transform) =>
	Object.values(transform).flatMap((prop) => prop.keys.map((key) => ({ prop, key })));

/** Deletes keys. A property that loses its last key stops being animated and keeps its value at time `t`. */
export function removeKeys(transform: Transform, ids: string[], t: number) {
	for (const prop of Object.values(transform)) {
		const gone = prop.keys.filter((k) => ids.includes(k.id));
		if (!gone.length) continue;
		const rest = prop.keys.filter((k) => !ids.includes(k.id));
		if (!rest.length) prop.value = valueAt(prop, t); // keep what the playhead currently shows
		prop.keys = rest;
	}
}

export function setEase(transform: Transform, ids: string[], ease: Ease) {
	for (const { key } of allKeys(transform)) if (ids.includes(key.id)) key.ease = ease;
}

/** Moves all keys by `delta` seconds (used when the start of a clip is trimmed). */
export function shiftKeys(transform: Transform, delta: number) {
	for (const prop of Object.values(transform)) for (const key of prop.keys) key.time += delta;
}

/**
 * Cuts the animation at `cut`: `left` keeps what happens before it, `right` (a copy of the same
 * transform) gets what happens after, starting at 0. Both get a key at the cut so values don't jump.
 */
export function splitKeys(left: Transform, right: Transform, cut: number) {
	for (const name of Object.keys(left) as (keyof Transform)[]) {
		const l = left[name];
		const r = right[name];
		if (l.keys.length === 0) continue;
		const value = valueAt(l, cut);
		l.keys = [...l.keys.filter((k) => k.time < cut - SAME_KEY), newKey(cut, value)];
		r.keys = [
			newKey(0, value),
			...r.keys
				.filter((k) => k.time > cut + SAME_KEY)
				.map((k) => ({ ...k, id: crypto.randomUUID(), time: k.time - cut }))
		];
	}
}
