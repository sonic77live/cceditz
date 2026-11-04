// All times are in seconds. Everything here is plain JSON so it can be saved to IndexedDB as-is.
// Media files are stored separately as Blobs (see storage.ts) and referenced by assetId.

export type Asset = {
	id: string;
	kind: 'video' | 'audio' | 'image';
	name: string;
	mimeType: string;
	durationSec?: number;
	width?: number;
	height?: number;
};

/**
 * A number that can be animated. Without keys it is just `value`; with keys it is interpolated
 * linearly between them (and `value` is ignored). Key times are in seconds from the start of the clip.
 */
export type Prop = { value: number; keys: Key[] };

/** How a value moves from this key to the next one: straight, smooth (easy ease), or jump (hold). */
export type Ease = 'linear' | 'ease' | 'hold';
export type Key = { id: string; time: number; value: number; ease?: Ease };

/** x, y: pixels from the center of the composition. scale, opacity: percent. rotation: degrees. */
export type Transform = { x: Prop; y: Prop; scale: Prop; rotation: Prop; opacity: Prop };

export const defaultTransform = (): Transform => ({
	x: { value: 0, keys: [] },
	y: { value: 0, keys: [] },
	scale: { value: 100, keys: [] },
	rotation: { value: 0, keys: [] },
	opacity: { value: 100, keys: [] }
});

type ClipBase = { id: string; startSec: number; durationSec: number };

export type MediaClip = ClipBase & {
	type: 'media';
	assetId: string;
	/** Where in the source file playback starts. */
	sourceInSec: number;
	volume: number;
	transform: Transform;
};

export type TextClip = ClipBase & {
	type: 'text';
	text: string;
	color: string;
	fontSizePx: number;
	transform: Transform;
};

/** A flat color that fills the whole composition (like a solid layer in other editors). */
export type SolidClip = ClipBase & {
	type: 'solid';
	color: string;
	transform: Transform;
};

export type Clip = MediaClip | SolidClip | TextClip;

export type Track = { id: string; clips: Clip[] };

export type Project = {
	id: string;
	name: string;
	createdAt: number;
	updatedAt: number;
	width: number;
	height: number;
	fps: number;
	background: string;
	assets: Asset[];
	/** First track is the top lane of the timeline and is drawn on top of the others. */
	tracks: Track[];
};

export const projectDuration = (project: Project) =>
	Math.max(0, ...project.tracks.flatMap((t) => t.clips.map((c) => c.startSec + c.durationSec)));

export const newProject =(name: string): Project => ({
	id: crypto.randomUUID(),
	name,
	createdAt: Date.now(),
	updatedAt: Date.now(),
	width: 1920,
	height: 1080,
	fps: 30,
	background: '#000000',
	assets: [],
	tracks: []
});
