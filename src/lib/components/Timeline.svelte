<script lang="ts">
	import { drag } from '#lib/media.svelte.ts';
	import { saveProject } from '#lib/storage.ts';
	import { projectDuration, type Asset, type Clip, type Project } from '#lib/types.ts';

	let { project, time = $bindable() }: { project: Project; time: number } = $props();

	const PX_PER_SEC = 80;
	const LANE = 52; // lane height (48) + gap (4)

	let viewWidth = $state(0);
	let lanesEl: HTMLElement;
	let selectedId = $state<string>();
	let ghost = $state<{ lane: number; startSec: number; durationSec: number }>();

	// Second 0 starts in the middle of the view.
	const offset = $derived(viewWidth / 2);
	const x = (sec: number) => offset + sec * PX_PER_SEC;
	const seconds = $derived(Math.max(30, Math.ceil(projectDuration(project)) + 10));

	// All clips in one flat list, so a clip keeps its element when it moves to another lane.
	const clips = $derived(project.tracks.flatMap((track, lane) => track.clips.map((clip) => ({ clip, lane }))));

	const assetOf = (clip: Clip) =>
		clip.type === 'media' ? project.assets.find((a) => a.id === clip.assetId) : undefined;
	const lengthOf = (asset: Asset) =>
		asset.durationSec && isFinite(asset.durationSec) ? asset.durationSec : 5;

	/** Timeline second under a screen x, measured from the left edge of `el` (which spans the whole timeline). */
	const timeAt = (clientX: number, el: HTMLElement) =>
		Math.max(0, (clientX - el.getBoundingClientRect().left - offset) / PX_PER_SEC);
	const laneAt = (clientY: number) =>
		Math.min(
			project.tracks.length - 1,
			Math.max(0, Math.floor((clientY - lanesEl.getBoundingClientRect().top) / LANE))
		);

	// Playhead: click or drag on the ruler.
	function scrub(e: PointerEvent) {
		const ruler = e.currentTarget as HTMLElement;
		ruler.setPointerCapture(e.pointerId);
		time = timeAt(e.clientX, ruler);
		ruler.onpointermove = (ev) => (time = timeAt(ev.clientX, ruler));
		ruler.onpointerup = () => (ruler.onpointermove = ruler.onpointerup = null);
	}

	// Dragging an asset over the lanes shows a ghost clip where it will land.
	function dragover(e: DragEvent) {
		const asset = project.assets.find((a) => a.id === drag.assetId);
		if (!asset) return;
		e.preventDefault();
		ghost = {
			lane: laneAt(e.clientY),
			startSec: timeAt(e.clientX, lanesEl),
			durationSec: lengthOf(asset)
		};
	}

	function drop(e: DragEvent) {
		const asset = project.assets.find((a) => a.id === drag.assetId);
		if (!asset || !ghost) return;
		e.preventDefault();
		project.tracks[ghost.lane].clips.push({
			id: crypto.randomUUID(),
			type: 'media',
			assetId: asset.id,
			startSec: ghost.startSec,
			durationSec: ghost.durationSec,
			sourceInSec: 0,
			volume: 1,
			transform: { x: 0, y: 0, scale: 1, rotation: 0, opacity: 1 }
		});
		ghost = undefined;
		saveProject(project);
	}

	// Drag a clip sideways to move it in time, up/down to move it to another lane.
	function dragClip(e: PointerEvent, clip: Clip) {
		const el = e.currentTarget as HTMLElement;
		el.setPointerCapture(e.pointerId);
		selectedId = clip.id;
		const startX = e.clientX;
		const startSec = clip.startSec;

		el.onpointermove = (ev) => {
			clip.startSec = Math.max(0, startSec + (ev.clientX - startX) / PX_PER_SEC);
			const from = project.tracks.findIndex((t) => t.clips.some((c) => c.id === clip.id));
			const to = laneAt(ev.clientY);
			if (to === from) return;
			project.tracks[from].clips = project.tracks[from].clips.filter((c) => c.id !== clip.id);
			project.tracks[to].clips.push(clip);
		};
		el.onpointerup = () => {
			el.onpointermove = el.onpointerup = null;
			saveProject(project);
		};
	}

	function onkeydown(e: KeyboardEvent) {
		if (e.key !== 'Delete' || !selectedId || e.target instanceof HTMLInputElement) return;
		for (const track of project.tracks) track.clips = track.clips.filter((c) => c.id !== selectedId);
		selectedId = undefined;
		saveProject(project);
	}

	const kindColor = { video: 'bg-indigo-500', audio: 'bg-emerald-500', image: 'bg-amber-500' };
</script>

<svelte:window {onkeydown} />

<div class="h-full overflow-auto" bind:clientWidth={viewWidth}>
	<div class="relative min-h-full" style:width="{x(seconds)}px">
		<!-- Ruler -->
		<div
			role="presentation"
			class="sticky top-0 z-10 h-7 cursor-pointer border-b border-line bg-surface"
			onpointerdown={scrub}
		>
			{#each { length: Math.floor(seconds / 5) + 1 } as _, i (i)}
				<span
					class="absolute bottom-0 h-3 border-l border-muted/50 pl-1 text-xs leading-3 text-muted select-none"
					style:left="{x(i * 5)}px"
				>
					{i * 5}s
				</span>
			{/each}
		</div>

		<!-- Lanes: fixed rows, clips sit on top of them -->
		<div
			bind:this={lanesEl}
			role="presentation"
			class="relative mt-1"
			ondragover={dragover}
			ondragleave={(e) => !e.currentTarget.contains(e.relatedTarget as Node) && (ghost = undefined)}
			ondrop={drop}
		>
			{#each project.tracks as track, i (track.id)}
				<div
					class="mb-1 h-12 rounded {ghost?.lane === i ? 'bg-white/10' : 'bg-bg/60'}"
					style:margin-left="{offset}px"
				></div>
			{/each}

			{#each clips as { clip, lane } (clip.id)}
				{@const asset = assetOf(clip)}
				<div
					role="presentation"
					class="absolute h-12 cursor-grab touch-none overflow-hidden rounded px-2 py-1 text-xs text-white select-none
						{asset ? kindColor[asset.kind] : 'bg-gray-500'}
						{clip.id === selectedId ? 'ring-2 ring-white' : ''}"
					style:top="{lane * LANE}px"
					style:left="{x(clip.startSec)}px"
					style:width="{clip.durationSec * PX_PER_SEC}px"
					onpointerdown={(e) => dragClip(e, clip)}
				>
					<span class="truncate">{asset?.name}</span>
				</div>
			{/each}

			{#if ghost}
				<div
					class="pointer-events-none absolute h-12 rounded border-2 border-dashed border-white bg-white/25"
					style:top="{ghost.lane * LANE}px"
					style:left="{x(ghost.startSec)}px"
					style:width="{ghost.durationSec * PX_PER_SEC}px"
				></div>
			{/if}
		</div>

		<!-- Playhead: line with a labelled handle on the ruler -->
		<div class="pointer-events-none absolute inset-y-0 z-20" style:left="{x(time)}px">
			<div class="absolute inset-y-0 w-0.5 -translate-x-1/2 bg-white"></div>
			<div
				class="absolute top-0 -translate-x-1/2 rounded-b bg-white px-1.5 py-0.5 text-xs font-medium text-black tabular-nums"
			>
				{time.toFixed(1)}s
			</div>
		</div>
	</div>
</div>
