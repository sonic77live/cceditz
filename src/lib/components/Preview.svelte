<script lang="ts">
	import { urls } from '#lib/media.svelte.ts';
	import { projectDuration, type MediaClip, type Project } from '#lib/types.ts';
	import ClipPlayer from './ClipPlayer.svelte';

	let {
		project,
		time = $bindable(),
		playing = $bindable()
	}: { project: Project; time: number; playing: boolean } = $props();

	const duration = $derived(projectDuration(project));

	// Clips under the playhead, bottom track first so later tracks draw on top.
	const active = $derived(
		project.tracks
			.flatMap((t) => t.clips)
			.filter((c): c is MediaClip => c.type === 'media')
			.filter((c) => time >= c.startSec && time < c.startSec + c.durationSec)
	);

	// Playback clock.
	$effect(() => {
		if (!playing) return;
		let last = performance.now();
		let frame = requestAnimationFrame(function tick(now) {
			time += (now - last) / 1000;
			last = now;
			if (time >= duration) {
				time = duration;
				playing = false;
				return;
			}
			frame = requestAnimationFrame(tick);
		});
		return () => cancelAnimationFrame(frame);
	});

	function toggle() {
		if (!playing && time >= duration) time = 0;
		playing = !playing;
	}

	const format = (s: number) => `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, '0')}`;
</script>

<div class="flex h-full min-h-0 flex-col items-center gap-3 p-4">
	<div class="flex min-h-0 w-full flex-1 justify-center">
		<div
			class="relative h-full max-w-full overflow-hidden bg-black"
			style:aspect-ratio="{project.width} / {project.height}"
		>
			{#each active as clip (clip.id)}
				{@const asset = project.assets.find((a) => a.id === clip.assetId)}
				{#if asset && urls[asset.id]}
					<ClipPlayer {clip} {asset} url={urls[asset.id]} {time} {playing} />
				{/if}
			{/each}
		</div>
	</div>

	<div class="flex items-center gap-4 text-sm">
		<button
			class="w-20 rounded-md bg-accent py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-40"
			disabled={duration === 0}
			onclick={toggle}
		>
			{playing ? 'Pause' : 'Play'}
		</button>
		<span class="text-muted tabular-nums">{format(time)} / {format(duration)}</span>
	</div>
</div>
