import { FFmpeg } from '@ffmpeg/ffmpeg';
import { toBlobURL } from '@ffmpeg/util';
import coreURL from '@ffmpeg/core?url';
import wasmURL from '@ffmpeg/core/wasm?url';
import { get } from 'idb-keyval';
import { valueAt } from './animation.ts';
import { loadUrls, urls } from './media.svelte.ts';
import { assetKey } from './storage.ts';
import { projectDuration, type MediaClip, type Project, type SolidClip } from './types.ts';

// Renders the timeline to an mp4 entirely in the browser:
//  1. every frame is drawn on a canvas (same math as the preview) and handed to ffmpeg.wasm as a JPEG,
//  2. ffmpeg encodes the frames to H.264 and mixes the audio of all clips.

let ffmpeg: FFmpeg | undefined;
let cancelled = false;

async function getFFmpeg() {
	if (ffmpeg?.loaded) return ffmpeg;
	ffmpeg = new FFmpeg();
	await ffmpeg.load({
		coreURL: await toBlobURL(coreURL, 'text/javascript'),
		wasmURL: await toBlobURL(wasmURL, 'application/wasm')
	});
	return ffmpeg;
}

/** Stops a running export. The encoder is reloaded on the next export. */
export function cancelExport() {
	cancelled = true;
	ffmpeg?.terminate();
	ffmpeg = undefined;
}

/** Runs ffmpeg and passes every log line to `onLog`. Returns the exit code. */
async function run(ff: FFmpeg, args: string[], onLog: (line: string) => void) {
	const listener = ({ message }: { message: string }) => onLog(message);
	ff.on('log', listener);
	try {
		return await ff.exec(args);
	} finally {
		ff.off('log', listener);
	}
}

const even = (n: number) => Math.max(2, Math.round(n / 2) * 2);
const checkCancelled = () => {
	if (cancelled) throw new Error('Cancelled');
};

type Source = { el: HTMLVideoElement | HTMLImageElement; width: number; height: number };

/** Loads a clip's picture (video or image) so it can be drawn on a canvas. */
async function loadSource(url: string, kind: 'video' | 'image'): Promise<Source> {
	if (kind === 'image') {
		const el = new Image();
		el.src = url;
		await el.decode();
		return { el, width: el.naturalWidth, height: el.naturalHeight };
	}
	const el = document.createElement('video');
	el.muted = true;
	el.preload = 'auto';
	el.src = url;
	await new Promise((resolve, reject) => {
		el.onloadeddata = resolve;
		el.onerror = () => reject(new Error('A video could not be loaded.'));
	});
	return { el, width: el.videoWidth, height: el.videoHeight };
}

async function seek(video: HTMLVideoElement, time: number) {
	const target = Number.isFinite(video.duration) ? Math.min(time, video.duration - 0.001) : time;
	if (Math.abs(video.currentTime - target) < 0.0005 && video.readyState >= 2) return;
	video.currentTime = Math.max(0, target);
	await new Promise((resolve) => video.addEventListener('seeked', resolve, { once: true }));
}

export async function exportProject(
	project: Project,
	{ height, onProgress }: { height: number; onProgress: (progress: number) => void }
): Promise<Blob> {
	cancelled = false;
	const duration = projectDuration(project);
	if (duration <= 0) throw new Error('The timeline is empty.');

	const H = even(height);
	const W = even((height * project.width) / project.height);
	const k = W / project.width; // project pixels -> output pixels
	const { fps } = project;
	const frames = Math.max(1, Math.round(duration * fps));
	const frameName = (n: number) => `f${String(n).padStart(6, '0')}.jpg`;

	// Bottom lane first, so higher lanes are drawn last (= on top).
	const clips = [...project.tracks]
		.reverse()
		.flatMap((t) => t.clips)
		.filter((c): c is MediaClip | SolidClip => c.type === 'media' || c.type === 'solid');
	const assetOf = (clip: MediaClip) => project.assets.find((a) => a.id === clip.assetId);

	await loadUrls(project.assets);
	const ff = await getFFmpeg();
	checkCancelled();

	// One picture source per clip (two clips of the same file can be at different times at once).
	const sources = new Map<string, Source>();
	for (const clip of clips) {
		const asset = clip.type === 'media' ? assetOf(clip) : undefined;
		if (clip.type !== 'media' || !asset || asset.kind === 'audio') continue;
		if (!urls[asset.id]) throw new Error(`The file for "${asset.name}" is missing.`);
		sources.set(clip.id, await loadSource(urls[asset.id], asset.kind));
	}

	const written: string[] = [];
	try {
		// --- 1. Draw every frame -------------------------------------------------------------
		const canvas = new OffscreenCanvas(W, H);
		const ctx = canvas.getContext('2d')!;

		for (let n = 0; n < frames; n++) {
			checkCancelled();
			const t = n / fps;
			ctx.globalAlpha = 1;
			ctx.fillStyle = project.background;
			ctx.fillRect(0, 0, W, H);

			for (const clip of clips) {
				if (t < clip.startSec || t >= clip.startSec + clip.durationSec) continue;
				const local = t - clip.startSec;
				const { x, y, scale, rotation, opacity } = clip.transform;

				ctx.save();
				ctx.globalAlpha = Math.min(1, Math.max(0, valueAt(opacity, local) / 100));
				ctx.translate(W / 2 + valueAt(x, local) * k, H / 2 + valueAt(y, local) * k);
				ctx.rotate((valueAt(rotation, local) * Math.PI) / 180);
				const s = valueAt(scale, local) / 100;
				ctx.scale(s, s);

				if (clip.type === 'solid') {
					ctx.fillStyle = clip.color;
					ctx.fillRect(-W / 2, -H / 2, W, H);
				} else {
					const source = sources.get(clip.id);
					if (source) {
						if (source.el instanceof HTMLVideoElement) await seek(source.el, clip.sourceInSec + local);
						// Fit inside the composition, like object-fit: contain in the preview.
						const fit = Math.min(W / source.width, H / source.height);
						const w = source.width * fit;
						const h = source.height * fit;
						ctx.drawImage(source.el, -w / 2, -h / 2, w, h);
					}
				}
				ctx.restore();
			}

			const jpeg = await canvas.convertToBlob({ type: 'image/jpeg', quality: 0.92 });
			await ff.writeFile(frameName(n), new Uint8Array(await jpeg.arrayBuffer()));
			written.push(frameName(n));
			onProgress((0.8 * (n + 1)) / frames);
		}

		// --- 2. Audio: copy the files of clips that have sound into ffmpeg --------------------
		const audioFiles = new Map<string, string>(); // asset id -> file name
		const inputs: string[] = [];
		const audioFilters: string[] = [];
		const labels: string[] = [];

		for (const clip of clips) {
			const asset = clip.type === 'media' ? assetOf(clip) : undefined;
			if (clip.type !== 'media' || !asset || asset.kind === 'image') continue;

			let name = audioFiles.get(asset.id);
			if (!name) {
				const blob = await get<Blob>(assetKey(asset.id));
				if (!blob) throw new Error(`The file for "${asset.name}" is missing.`);
				const ext = asset.name.split('.').pop()?.replace(/[^a-z0-9]/gi, '') || 'bin';
				name = `asset${audioFiles.size}.${ext}`;
				await ff.writeFile(name, new Uint8Array(await blob.arrayBuffer()));
				written.push(name);
				audioFiles.set(asset.id, name);
			}

			// Videos without a sound track can't be mapped as audio.
			if (asset.kind === 'video') {
				let hasAudio = false;
				await run(ff, ['-i', name], (line) => (hasAudio ||= /Stream #.*Audio/.test(line)));
				if (!hasAudio) continue;
			}

			const i = 1 + inputs.length / 2; // input 0 is the frame sequence
			inputs.push('-i', name);
			const ms = Math.round(clip.startSec * 1000);
			audioFilters.push(
				`[${i}:a]atrim=start=${clip.sourceInSec}:duration=${clip.durationSec},asetpts=PTS-STARTPTS,volume=${clip.volume},` +
					`aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,adelay=${ms}:all=1[a${i}]`
			);
			labels.push(`[a${i}]`);
		}

		if (labels.length) {
			audioFilters.push(`${labels.join('')}amix=inputs=${labels.length}:normalize=0:duration=longest[aout]`);
		}

		// --- 3. Encode ------------------------------------------------------------------------
		const args = [
			'-framerate', String(fps), '-i', 'f%06d.jpg',
			...inputs,
			...(labels.length
				? ['-filter_complex', audioFilters.join(';'), '-map', '0:v', '-map', '[aout]', '-c:a', 'aac', '-b:a', '160k']
				: ['-map', '0:v', '-an']),
			'-t', String(duration),
			'-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '20', '-pix_fmt', 'yuv420p',
			'-movflags', '+faststart',
			'out.mp4'
		];
		written.push('out.mp4');

		// ffmpeg prints "time=HH:MM:SS.xx" while encoding; use it for the last 20% of the progress bar.
		const tail: string[] = [];
		const code = await run(ff, args, (line) => {
			tail.push(line);
			if (tail.length > 6) tail.shift();
			const m = /time=(\d+):(\d+):([\d.]+)/.exec(line);
			if (m) onProgress(0.8 + 0.2 * Math.min(1, (+m[1] * 3600 + +m[2] * 60 + +m[3]) / duration));
		});
		checkCancelled();
		if (code !== 0) throw new Error(`ffmpeg failed:\n${tail.join('\n')}`);

		const data = (await ff.readFile('out.mp4')) as Uint8Array<ArrayBuffer>;
		return new Blob([data], { type: 'video/mp4' });
	} finally {
		// Free the encoder's memory (ignore errors, e.g. after a cancel).
		for (const name of written) await ff.deleteFile(name).catch(() => {});
	}
}
