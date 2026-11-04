import type { Project } from './types.ts';

// Everything on the timeline lives on the frame grid of the composition: a multiple of 1 / fps.

/** The nearest frame boundary. */
export const snapToFrame = (sec: number, fps: number) => Math.round(sec * fps) / fps;

/** The frame boundary at or before `sec` (a tiny tolerance avoids float errors like 29.999999 -> 29). */
export const floorToFrame = (sec: number, fps: number) => Math.floor(sec * fps + 1e-6) / fps;

/** m:ss:ff, where ff is the frame within the second. */
export function timecode(sec: number, fps: number) {
	const total = Math.round(sec * fps);
	const seconds = Math.floor(total / fps);
	const pad = (n: number) => String(n).padStart(2, '0');
	return `${Math.floor(seconds / 60)}:${pad(seconds % 60)}:${pad(total % fps)}`;
}

/** Moves the start and length of every clip onto the frame grid (a clip is at least one frame long). */
export function alignProject(project: Project) {
	const { fps } = project;
	for (const track of project.tracks) {
		for (const clip of track.clips) {
			clip.startSec = snapToFrame(clip.startSec, fps);
			clip.durationSec = Math.max(1 / fps, snapToFrame(clip.durationSec, fps));
		}
	}
}
