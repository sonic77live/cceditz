/**
 * Core types for the client-side video editor.
 *
 * Design rules:
 *  - Everything under "Persisted model" is plain JSON (no Blobs, functions,
 *    class instances, Maps/Sets), so it can be stored in IndexedDB via
 *    idb-keyval and survive structured cloning.
 *  - Heavy binary data (video/audio/image files, thumbnails) is stored
 *    separately as Blobs under `assetBlobKey(id)`; the project only refers to
 *    them by AssetId. This keeps project saves small and fast.
 *  - Clips reference assets by ID and never embed them.
 *  - All times are in SECONDS (floating point) on the project timeline unless
 *    a name says otherwise.
 *  - Bump SCHEMA_VERSION and add a migration whenever the persisted shape
 *    changes in a breaking way.
 */

/* -------------------------------------------------------------------------- */
/* Branded IDs                                                                */
/* -------------------------------------------------------------------------- */

declare const brand: unique symbol;
type Brand<T, B extends string> = T & { readonly [brand]: B };

export type ProjectId = Brand<string, 'ProjectId'>;
export type AssetId = Brand<string, 'AssetId'>;
export type TrackId = Brand<string, 'TrackId'>;
export type ClipId = Brand<string, 'ClipId'>;

export const newId = {
	project: () => crypto.randomUUID() as ProjectId,
	asset: () => crypto.randomUUID() as AssetId,
	track: () => crypto.randomUUID() as TrackId,
	clip: () => crypto.randomUUID() as ClipId
};

/* -------------------------------------------------------------------------- */
/* Persistence                                                                */
/* -------------------------------------------------------------------------- */

export const SCHEMA_VERSION = 1;

/** idb-keyval keys. Keep all key construction here so storage layout is in one place. */
export const storageKeys = {
	/** Index of lightweight project summaries for the project list. */
	projectIndex: 'project-index',
	project: (id: ProjectId) => `project:${id}`,
	/** Original media file (Blob / File). */
	assetBlob: (id: AssetId) => `asset-blob:${id}`,
	/** Small preview image (Blob) used on the timeline/media bin. */
	assetThumbnail: (id: AssetId) => `asset-thumb:${id}`,
	settings: 'app-settings'
} as const;

/** Entry shown in the project list; stored in one array under `storageKeys.projectIndex`. */
export interface ProjectSummary {
	id: ProjectId;
	name: string;
	/** Epoch ms. */
	createdAt: number;
	updatedAt: number;
	durationSec: number;
	/** Data URL or undefined; keep it tiny. */
	posterDataUrl?: string;
}

/** Wrapper stored under `storageKeys.project(id)`. */
export interface PersistedProject {
	schemaVersion: number;
	project: Project;
}

export interface AppSettings {
	schemaVersion: number;
	theme: 'system' | 'light' | 'dark';
	autosave: boolean;
	/** Last opened project, for restoring the session. */
	lastProjectId?: ProjectId;
}

/* -------------------------------------------------------------------------- */
/* Shared primitives                                                          */
/* -------------------------------------------------------------------------- */

/** Normalised 0..1 coordinates relative to the canvas, origin top-left. */
export interface Vec2 {
	x: number;
	y: number;
}

/** CSS color string, e.g. "#ff0000" or "rgb(0 0 0 / 50%)". */
export type CssColor = string;

export type TimeRange = {
	/** Start in seconds. */
	start: number;
	/** End in seconds (exclusive). */
	end: number;
};

/* -------------------------------------------------------------------------- */
/* Assets (media library)                                                     */
/* -------------------------------------------------------------------------- */

export type AssetKind = 'video' | 'audio' | 'image';

interface AssetBase {
	id: AssetId;
	kind: AssetKind;
	/** Original file name, for display. */
	name: string;
	mimeType: string;
	/** Size in bytes. */
	size: number;
	addedAt: number;
}

export interface VideoAsset extends AssetBase {
	kind: 'video';
	durationSec: number;
	width: number;
	height: number;
	fps: number;
	hasAudio: boolean;
}

export interface AudioAsset extends AssetBase {
	kind: 'audio';
	durationSec: number;
}

export interface ImageAsset extends AssetBase {
	kind: 'image';
	width: number;
	height: number;
}

export type Asset = VideoAsset | AudioAsset | ImageAsset;

/* -------------------------------------------------------------------------- */
/* Animation                                                                  */
/* -------------------------------------------------------------------------- */

export type Easing = 'linear' | 'ease-in' | 'ease-out' | 'ease-in-out' | 'hold';

export interface Keyframe<T> {
	/** Time relative to the START OF THE CLIP, in seconds. */
	time: number;
	value: T;
	/** Easing used between this keyframe and the next. */
	easing: Easing;
}

/**
 * A value that is either constant or animated.
 * Resolve with a single `evaluate(prop, clipTime)` helper so preview and export agree.
 */
export type Animatable<T> = { type: 'static'; value: T } | { type: 'keyframes'; keyframes: Keyframe<T>[] };

/* -------------------------------------------------------------------------- */
/* Clips                                                                      */
/* -------------------------------------------------------------------------- */

export type BlendMode = 'normal' | 'multiply' | 'screen' | 'overlay' | 'darken' | 'lighten';

export interface Transform {
	/** Center position, normalised 0..1 of the canvas. */
	position: Animatable<Vec2>;
	/** Uniform-ish scale; 1 = natural size fitted to canvas. */
	scale: Animatable<Vec2>;
	/** Degrees, clockwise. */
	rotation: Animatable<number>;
}

export interface VisualProps {
	transform: Transform;
	/** 0..1 */
	opacity: Animatable<number>;
	blendMode: BlendMode;
	filters: FilterEffect[];
}

/**
 * Filters map 1:1 to both CSS `filter` (live preview) and ffmpeg filters (export).
 * Keep the set small and make sure every entry has an implementation in both.
 */
export type FilterEffect =
	| { type: 'brightness'; amount: number } // 1 = unchanged
	| { type: 'contrast'; amount: number }
	| { type: 'saturate'; amount: number }
	| { type: 'blur'; radiusPx: number }
	| { type: 'grayscale'; amount: number } // 0..1
	| { type: 'hue-rotate'; degrees: number };

interface ClipBase {
	id: ClipId;
	trackId: TrackId;
	/** Where the clip starts on the project timeline. */
	startSec: number;
	/** Length on the timeline (after speed is applied). */
	durationSec: number;
	/** Display label; defaults to the asset/text name. */
	label?: string;
	locked?: boolean;
	muted?: boolean;
}

/** Fields for clips that play a slice of a source file. */
interface TrimmedSource {
	assetId: AssetId;
	/** Offset into the source file where playback begins. */
	sourceInSec: number;
	/** Playback rate; 1 = normal. */
	speed: number;
}

export interface AudioProps {
	/** 0..2, 1 = unchanged. */
	volume: Animatable<number>;
	fadeInSec: number;
	fadeOutSec: number;
}

export interface VideoClip extends ClipBase, TrimmedSource {
	type: 'video';
	visual: VisualProps;
	audio: AudioProps;
}

export interface AudioClip extends ClipBase, TrimmedSource {
	type: 'audio';
	audio: AudioProps;
}

export interface ImageClip extends ClipBase {
	type: 'image';
	assetId: AssetId;
	visual: VisualProps;
}

export interface TextStyle {
	fontFamily: string;
	fontSizePx: number;
	fontWeight: number;
	color: CssColor;
	align: 'left' | 'center' | 'right';
	backgroundColor?: CssColor;
	strokeColor?: CssColor;
	strokeWidthPx?: number;
}

export interface TextClip extends ClipBase {
	type: 'text';
	text: string;
	style: TextStyle;
	visual: VisualProps;
}

export type Clip = VideoClip | AudioClip | ImageClip | TextClip;
export type ClipType = Clip['type'];

/** Clip types that draw pixels (have `visual`). */
export type VisualClip = VideoClip | ImageClip | TextClip;
/** Clip types that make sound (have `audio`). */
export type AudibleClip = VideoClip | AudioClip;

/* -------------------------------------------------------------------------- */
/* Tracks & project                                                           */
/* -------------------------------------------------------------------------- */

export type TrackKind = 'visual' | 'audio';

export interface Track {
	id: TrackId;
	kind: TrackKind;
	name: string;
	hidden: boolean;
	muted: boolean;
	locked: boolean;
	/**
	 * Clips on this track, kept sorted by startSec and non-overlapping.
	 * Stored as an array (not a Map) so it serialises cleanly.
	 */
	clips: Clip[];
}

export interface CanvasSettings {
	width: number;
	height: number;
	fps: number;
	backgroundColor: CssColor;
}

export interface Project {
	id: ProjectId;
	name: string;
	createdAt: number;
	updatedAt: number;
	canvas: CanvasSettings;
	/** Index 0 renders at the bottom; later tracks draw on top. */
	tracks: Track[];
	/** Media library metadata only; Blobs live under `storageKeys.assetBlob`. */
	assets: Asset[];
	exportSettings: ExportSettings;
}

/* -------------------------------------------------------------------------- */
/* Export (ffmpeg.wasm)                                                       */
/* -------------------------------------------------------------------------- */

export type ExportFormat = 'mp4' | 'webm' | 'gif';
export type ExportQuality = 'low' | 'medium' | 'high';

export interface ExportSettings {
	format: ExportFormat;
	quality: ExportQuality;
	/** Overrides canvas size when set (e.g. render at 720p). */
	width?: number;
	height?: number;
	fps?: number;
	includeAudio: boolean;
}

export type ExportStatus =
	| { state: 'idle' }
	| { state: 'loading-ffmpeg' }
	| { state: 'rendering'; progress: number; timeSec: number }
	| { state: 'done'; blob: Blob; filename: string }
	| { state: 'error'; message: string };

/* -------------------------------------------------------------------------- */
/* Runtime / UI state (NEVER persisted)                                       */
/* -------------------------------------------------------------------------- */

export interface PlaybackState {
	playing: boolean;
	currentTimeSec: number;
	loop: boolean;
}

export interface EditorSelection {
	clipIds: ClipId[];
	trackId?: TrackId;
}

export interface TimelineView {
	/** Pixels per second. */
	zoom: number;
	scrollLeftPx: number;
	snapping: boolean;
}

/** In-memory object URL for an asset's Blob; revoke when the asset is removed. */
export type AssetUrlMap = Record<AssetId, string>;

/* -------------------------------------------------------------------------- */
/* Defaults & helpers                                                         */
/* -------------------------------------------------------------------------- */

export const DEFAULT_CANVAS: CanvasSettings = {
	width: 1920,
	height: 1080,
	fps: 30,
	backgroundColor: '#000000'
};

export const DEFAULT_EXPORT_SETTINGS: ExportSettings = {
	format: 'mp4',
	quality: 'medium',
	includeAudio: true
};

export const staticValue = <T>(value: T): Animatable<T> => ({ type: 'static', value });

export const clipEndSec = (clip: Pick<Clip, 'startSec' | 'durationSec'>): number =>
	clip.startSec + clip.durationSec;

export const hasVisual = (clip: Clip): clip is VisualClip => clip.type !== 'audio';
export const hasAudio = (clip: Clip): clip is AudibleClip =>
	clip.type === 'video' || clip.type === 'audio';

export function createProject(name = 'Untitled project'): Project {
	const now = Date.now();
	return {
		id: newId.project(),
		name,
		createdAt: now,
		updatedAt: now,
		canvas: { ...DEFAULT_CANVAS },
		tracks: [],
		assets: [],
		exportSettings: { ...DEFAULT_EXPORT_SETTINGS }
	};
}

export function summarizeProject(project: Project): ProjectSummary {
	const durationSec = project.tracks.reduce(
		(max, t) => t.clips.reduce((m, c) => Math.max(m, clipEndSec(c)), max),
		0
	);
	return {
		id: project.id,
		name: project.name,
		createdAt: project.createdAt,
		updatedAt: project.updatedAt,
		durationSec
	};
}
