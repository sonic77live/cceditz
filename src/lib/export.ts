import { FFmpeg } from '@ffmpeg/ffmpeg';
import { toBlobURL } from '@ffmpeg/util';
import coreURL from '@ffmpeg/core?url';
import wasmURL from '@ffmpeg/core/wasm?url';
import { get } from 'idb-keyval';
import { assetKey } from './storage.ts';
import { projectDuration, type Asset, type MediaClip, type Project } from './types.ts';

// Renders the timeline to an mp4 with ffmpeg.wasm, entirely in the browser.
// The whole composition is described as one ffmpeg filter graph: a black background, every
// visual clip overlaid at its time (bottom lane first), and every audio track delayed and mixed.

let ffmpeg: FFmpeg | undefined;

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

export async function exportProject(
	project: Project,
	{ height, onProgress }: { height: number; onProgress: (progress: number) => void }
): Promise<Blob> {
	const duration = projectDuration(project);
	if (duration <= 0) throw new Error('The timeline is empty.');

	const H = even(height);
	const W = even((height * project.width) / project.height);
	const { fps } = project;

	const ff = await getFFmpeg();

	// Bottom lane first, so higher lanes are overlaid last (= on top).
	const clips = [...project.tracks]
		.reverse()
		.flatMap((t) => t.clips)
		.filter((c): c is MediaClip => c.type === 'media');
	const assetOf = (clip: MediaClip) => project.assets.find((a) => a.id === clip.assetId);

	// Copy each used media file into ffmpeg's in-memory file system once.
	const files = new Map<string, string>(); // asset id -> file name
	for (const clip of clips) {
		const asset = assetOf(clip);
		if (!asset || files.has(asset.id)) continue;
		const blob = await get<Blob>(assetKey(asset.id));
		if (!blob) throw new Error(`The file for "${asset.name}" is missing.`);
		const ext = asset.name.split('.').pop()?.replace(/[^a-z0-9]/gi, '') || 'bin';
		const name = `asset${files.size}.${ext}`;
		await ff.writeFile(name, new Uint8Array(await blob.arrayBuffer()));
		files.set(asset.id, name);
	}

	try {
		// Which videos have a sound track? (Mapping a missing audio stream would fail the export.)
		const hasAudio = new Map<string, boolean>();
		for (const [id, name] of files) {
			if (project.assets.find((a) => a.id === id)?.kind !== 'video') continue;
			let found = false;
			await run(ff, ['-i', name], (line) => (found ||= /Stream #.*Audio/.test(line)));
			hasAudio.set(id, found);
		}

		// Build the filter graph.
		const inputs: string[] = [];
		const filters = [`color=c=black:s=${W}x${H}:r=${fps}:d=${duration}[bg0]`];
		const audio: string[] = [];
		let layer = 0;
		let inputCount = 0;

		clips.forEach((clip, k) => {
			const asset = assetOf(clip) as Asset | undefined;
			const file = asset && files.get(asset.id);
			if (!asset || !file) return;

			const i = inputCount++;
			const start = clip.startSec;
			const end = start + clip.durationSec;
			if (asset.kind === 'image') {
				inputs.push('-loop', '1', '-framerate', String(fps), '-t', String(clip.durationSec), '-i', file);
			} else {
				inputs.push('-i', file);
			}

			if (asset.kind !== 'audio') {
				const source = asset.kind === 'video'
					? `[${i}:v]trim=start=${clip.sourceInSec}:duration=${clip.durationSec},`
					: `[${i}:v]`;
				filters.push(
					`${source}setpts=PTS-STARTPTS+${start}/TB,scale=${W}:${H}:force_original_aspect_ratio=decrease,setsar=1[v${k}]`,
					`[bg${layer}][v${k}]overlay=x=(W-w)/2:y=(H-h)/2:format=auto:eof_action=pass:enable='between(t,${start},${end})'[bg${layer + 1}]`
				);
				layer++;
			}

			if (asset.kind === 'audio' || hasAudio.get(asset.id)) {
				const ms = Math.round(start * 1000);
				filters.push(
					`[${i}:a]atrim=start=${clip.sourceInSec}:duration=${clip.durationSec},asetpts=PTS-STARTPTS,volume=${clip.volume},` +
						`aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,adelay=${ms}:all=1[a${k}]`
				);
				audio.push(`[a${k}]`);
			}
		});

		filters.push(`[bg${layer}]format=yuv420p[vout]`);
		if (audio.length) {
			filters.push(`${audio.join('')}amix=inputs=${audio.length}:normalize=0:duration=longest[aout]`);
		}

		const args = [
			...inputs,
			'-filter_complex', filters.join(';'),
			'-map', '[vout]',
			...(audio.length ? ['-map', '[aout]', '-c:a', 'aac', '-b:a', '160k'] : ['-an']),
			'-t', String(duration),
			'-r', String(fps),
			'-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '23',
			'-movflags', '+faststart',
			'out.mp4'
		];

		// ffmpeg prints "time=HH:MM:SS.xx" while rendering; use it for the progress bar.
		const tail: string[] = [];
		const code = await run(ff, args, (line) => {
			tail.push(line);
			if (tail.length > 6) tail.shift();
			const t = /time=(\d+):(\d+):([\d.]+)/.exec(line);
			if (t) onProgress(Math.min(1, (+t[1] * 3600 + +t[2] * 60 + +t[3]) / duration));
		});
		if (code !== 0) throw new Error(`ffmpeg failed:\n${tail.join('\n')}`);

		const data = (await ff.readFile('out.mp4')) as Uint8Array<ArrayBuffer>;
		return new Blob([data], { type: 'video/mp4' });
	} finally {
		// Free the encoder's memory (ignore errors, e.g. after a cancel).
		for (const name of [...files.values(), 'out.mp4']) await ff.deleteFile(name).catch(() => {});
	}
}
