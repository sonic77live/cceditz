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

export type Transform = { x: number; y: number; scale: number; rotation: number; opacity: number };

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

export type Clip = MediaClip | TextClip;

export type Track = { id: string; clips: Clip[] };

export type Project = {
	id: string;
	name: string;
	createdAt: number;
	updatedAt: number;
	width: number;
	height: number;
	fps: number;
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
	assets: [],
	tracks: []
});
