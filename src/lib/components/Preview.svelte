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

	// Clips under the playhead. The top lane of the timeline draws on top, so go from the bottom lane up.
	const active = $derived(
		[...project.tracks]
			.reverse()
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

<svelte:window
	onkeydown={(e) => {
		if (e.code === 'Space' && !(e.target as HTMLElement).closest('input, button, textarea')) {
			e.preventDefault();
			toggle();
		}
	}}
/>

<div class="flex h-full min-h-0 flex-col items-center gap-3 p-4">
	<!-- The composition is the largest box with the project's aspect ratio that fits the available space. -->
	<div class="grid min-h-0 w-full flex-1 place-items-center" style:container-type="size">
		<div
			class="relative overflow-hidden bg-black shadow-2xl ring-1 ring-white/30"
			style:aspect-ratio="{project.width} / {project.height}"
			style:width="min(100cqw, 100cqh * {project.width / project.height})"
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
		<span class="text-muted">{project.width} × {project.height} · {project.fps} fps</span>
	</div>
</div>
