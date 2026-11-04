<script lang="ts">
	import type { Asset, MediaClip } from '#lib/types.ts';

	let {
		clip,
		asset,
		url,
		time,
		playing
	}: { clip: MediaClip; asset: Asset; url: string; time: number; playing: boolean } = $props();

	let el = $state<HTMLMediaElement>();

	// Position of the source file that belongs to the current timeline time.
	const target = $derived(clip.sourceInSec + time - clip.startSec);

	// While playing, only correct drift; while paused (scrubbing), always jump to the exact frame.
	$effect(() => {
		if (el && (!playing || Math.abs(el.currentTime - target) > 0.3)) el.currentTime = target;
	});

	$effect(() => {
		if (!el) return;
		el.volume = Math.min(1, clip.volume);
		if (playing) el.play().catch(() => {});
		else el.pause();
	});
</script>

{#if asset.kind === 'image'}
	<img src={url} alt={asset.name} class="absolute inset-0 size-full object-contain" />
{:else if asset.kind === 'video'}
	<!-- svelte-ignore a11y_media_has_caption -->
	<video bind:this={el} src={url} class="absolute inset-0 size-full object-contain"></video>
{:else}
	<audio bind:this={el} src={url}></audio>
{/if}
