<script lang="ts">
	import { tick, untrack } from 'svelte';
	import { drag } from '#lib/media.svelte.ts';
	import { saveProject } from '#lib/storage.ts';
	import { PROPS, allKeys, keyTimes, removeKeys, setEase, shiftKeys, splitKeys } from '#lib/animation.ts';
	import { floorToFrame, snapToFrame, timecode } from '#lib/frames.ts';
	import { defaultTransform, projectDuration, type Asset, type Clip, type Ease, type Project } from '#lib/types.ts';

	let {
		project,
		time = $bindable(),
		selectedId = $bindable()
	}: { project: Project; time: number; selectedId?: string } = $props();

	const LANE = 44; // lane height (40) + gap (4)
	const MIN_LENGTH = $derived(1 / project.fps); // one frame
	const toFrame = (sec: number) => snapToFrame(sec, project.fps);
	const SNAP_PX = 8;

	let pxPerSec = $state(80);
	let viewWidth = $state(0);
	let scroller: HTMLElement;
	let lanesEl: HTMLElement;
	let ghost = $state<{ lane: number; startSec: number; durationSec: number }>();
	let snapLine = $state<number>(); // second of the guide line shown while a clip is snapped

	// Second 0 starts in the middle of the view.
	const offset = $derived(viewWidth / 2);
	const x = (sec: number) => offset + sec * pxPerSec;
	const seconds = $derived(Math.max(30, Math.ceil(projectDuration(project)) + 10));

	// All clips in one flat list, so a clip keeps its element when it moves to another lane.
	const clips = $derived(project.tracks.flatMap((track, lane) => track.clips.map((clip) => ({ clip, lane }))));

	// Keyframes of the selected clip are shown as rows under the lanes.
	let selectedKeys = $state<string[]>([]);
	const selectedClip = $derived(clips.find((c) => c.clip.id === selectedId)?.clip);
	const animatedProps = $derived(
		selectedClip ? PROPS.filter((p) => selectedClip.transform[p.key].keys.length > 0) : []
	);
	$effect(() => {
		selectedId; // keys belong to one clip: forget the key selection when another clip is selected
		untrack(() => (selectedKeys = []));
	});

	// Ruler ticks: the smallest step that leaves at least 60px between labels.
	const tickStep = $derived([1, 2, 5, 10, 30, 60].find((s) => s * pxPerSec >= 60) ?? 60);
	const formatTick = (s: number) => (s < 60 ? `${s}s` : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`);

	const assetOf = (clip: Clip) =>
		clip.type === 'media' ? project.assets.find((a) => a.id === clip.assetId) : undefined;
	const lengthOf = (asset: Asset) =>
		asset.durationSec && isFinite(asset.durationSec) ? floorToFrame(asset.durationSec, project.fps) : 5;
	/** How long a clip may get: video/audio can't run past the end of their file. */
	const maxLength = (clip: Clip) => {
		const asset = assetOf(clip);
		if (clip.type !== 'media' || !asset || asset.kind === 'image') return Infinity;
		return lengthOf(asset) - clip.sourceInSec;
	};

	/** Timeline second under a screen x, measured from the left edge of `el` (which spans the whole timeline). */
	const timeAt = (clientX: number, el: HTMLElement) =>
		Math.max(0, (clientX - el.getBoundingClientRect().left - offset) / pxPerSec);
	const laneAt = (clientY: number) =>
		Math.min(
			project.tracks.length - 1,
			Math.max(0, Math.floor((clientY - lanesEl.getBoundingClientRect().top) / LANE))
		);

	// --- Snapping: to 0, the playhead and the edges of other clips -----------------------------

	function nearest(sec: number, ignoreId?: string): number | undefined {
		const points = [0, time, ...clips.filter((c) => c.clip.id !== ignoreId).flatMap(({ clip }) => [clip.startSec, clip.startSec + clip.durationSec])];
		const best = points.reduce((a, b) => (Math.abs(b - sec) < Math.abs(a - sec) ? b : a));
		return Math.abs(best - sec) * pxPerSec <= SNAP_PX ? best : undefined;
	}
	/** Snaps the start or the end of a clip, whichever is closer to a snap point. */
	function snapClip(start: number, duration: number, ignoreId?: string) {
		const a = nearest(start, ignoreId);
		if (a !== undefined) return a;
		const b = nearest(start + duration, ignoreId);
		return b !== undefined ? b - duration : start;
	}

	/** The snap point a clip at `start` with `duration` is touching, if any (used for the guide line). */
	function touching(start: number, duration: number, ignoreId?: string) {
		const points = [0, time, ...clips.filter((c) => c.clip.id !== ignoreId).flatMap(({ clip }) => [clip.startSec, clip.startSec + clip.durationSec])];
		return points.find((p) => Math.abs(p - start) < 1e-6 || Math.abs(p - (start + duration)) < 1e-6);
	}

	// --- No overlapping: clips in a lane never share time -------------------------------------

	/** The free start closest to `start` where a clip of `duration` fits in `lane`, or undefined if it doesn't fit anywhere. */
	function fit(lane: number, start: number, duration: number, ignoreId?: string) {
		const others = project.tracks[lane].clips
			.filter((c) => c.id !== ignoreId)
			.toSorted((a, b) => a.startSec - b.startSec);
		const gaps: [number, number][] = [];
		let gapStart = 0;
		for (const c of others) {
			gaps.push([gapStart, c.startSec]);
			gapStart = c.startSec + c.durationSec;
		}
		gaps.push([gapStart, Infinity]);

		let best: number | undefined;
		for (const [from, to] of gaps) {
			if (to - from < duration - 1e-6) continue;
			const s = Math.min(Math.max(start, from), to - duration);
			if (best === undefined || Math.abs(s - start) < Math.abs(best - start)) best = s;
		}
		return best;
	}

	/** Where the neighbours of a clip end/start, so trimming can't run into them. */
	function neighbours(clip: Clip) {
		const lane = project.tracks.find((t) => t.clips.some((c) => c.id === clip.id));
		let prevEnd = 0;
		let nextStart = Infinity;
		for (const c of lane?.clips ?? []) {
			if (c.id === clip.id) continue;
			if (c.startSec >= clip.startSec) nextStart = Math.min(nextStart, c.startSec);
			else prevEnd = Math.max(prevEnd, c.startSec + c.durationSec);
		}
		return { prevEnd, nextStart };
	}

	// --- Pointer dragging ----------------------------------------------------------------------

	/** Runs `move(dxSeconds, event)` while the pointer is dragged from this element; saves when released. */
	function startDrag(e: PointerEvent, move: (dx: number, ev: PointerEvent) => void) {
		e.stopPropagation();
		const el = e.currentTarget as HTMLElement;
		el.setPointerCapture(e.pointerId);
		const startX = e.clientX;
		el.onpointermove = (ev) => move((ev.clientX - startX) / pxPerSec, ev);
		el.onpointerup = () => {
			el.onpointermove = el.onpointerup = null;
			snapLine = undefined;
			saveProject(project);
		};
	}

	// Playhead: click or drag on the ruler.
	function scrub(e: PointerEvent) {
		const ruler = e.currentTarget as HTMLElement;
		ruler.setPointerCapture(e.pointerId);
		time = toFrame(timeAt(e.clientX, ruler));
		ruler.onpointermove = (ev) => (time = toFrame(timeAt(ev.clientX, ruler)));
		ruler.onpointerup = () => (ruler.onpointermove = ruler.onpointerup = null);
	}

	// Move a clip: sideways in time, up/down between lanes.
	function moveClip(e: PointerEvent, clip: Clip) {
		selectedId = clip.id;
		const startSec = clip.startSec;
		startDrag(e, (dx, ev) => {
			const want = Math.max(0, toFrame(snapClip(startSec + dx, clip.durationSec, clip.id)));
			const from = project.tracks.findIndex((t) => t.clips.some((c) => c.id === clip.id));
			// Land in the nearest free spot; if the lane under the pointer has no room, stay in the current one.
			let to = laneAt(ev.clientY);
			let start = fit(to, want, clip.durationSec, clip.id);
			if (start === undefined) {
				to = from;
				start = fit(from, want, clip.durationSec, clip.id) ?? clip.startSec;
			}
			clip.startSec = start;
			snapLine = touching(start, clip.durationSec, clip.id);
			if (to === from) return;
			project.tracks[from].clips = project.tracks[from].clips.filter((c) => c.id !== clip.id);
			project.tracks[to].clips.push(clip);
		});
	}

	// Trim the right edge: only changes the length.
	function trimEnd(e: PointerEvent, clip: Clip) {
		selectedId = clip.id;
		const { startSec, durationSec } = clip;
		const { nextStart } = neighbours(clip);
		startDrag(e, (dx) => {
			const end = nearest(startSec + durationSec + dx, clip.id) ?? startSec + durationSec + dx;
			clip.durationSec = toFrame(Math.min(maxLength(clip), nextStart - startSec, Math.max(MIN_LENGTH, end - startSec)));
			snapLine = touching(clip.startSec, clip.durationSec, clip.id);
		});
	}

	// Trim the left edge: moves the start, and the point in the source file the clip starts at.
	function trimStart(e: PointerEvent, clip: Clip) {
		selectedId = clip.id;
		const { startSec, durationSec } = clip;
		const endSec = startSec + durationSec;
		const sourceIn = clip.type === 'media' ? clip.sourceInSec : 0;
		const canExtend = clip.type === 'media' && assetOf(clip)?.kind !== 'image';
		const { prevEnd } = neighbours(clip);
		let shifted = startSec; // keyframes stay on the same picture content when the start moves
		startDrag(e, (dx) => {
			let start = nearest(startSec + dx, clip.id) ?? startSec + dx;
			start = Math.min(endSec - MIN_LENGTH, Math.max(prevEnd, start));
			if (canExtend) start = Math.max(start, startSec - sourceIn); // can't start before the source file does
			start = toFrame(start);
			clip.startSec = start;
			shiftKeys(clip.transform, shifted - start);
			shifted = start;
			clip.durationSec = endSec - start;
			if (clip.type === 'media' && canExtend) clip.sourceInSec = sourceIn + (start - startSec);
			snapLine = touching(clip.startSec, clip.durationSec, clip.id);
		});
	}

	// --- Dropping assets from the media browser ------------------------------------------------

	// Dragging an asset over the lanes shows a ghost clip where it will land.
	function dragover(e: DragEvent) {
		const asset = project.assets.find((a) => a.id === drag.assetId);
		if (!asset) return;
		const durationSec = lengthOf(asset);
		const lane = laneAt(e.clientY);
		const startSec = fit(lane, Math.max(0, toFrame(snapClip(timeAt(e.clientX, lanesEl), durationSec))), durationSec);
		if (startSec === undefined) return clearGhost(); // no room in this lane: not a valid drop target
		e.preventDefault();
		ghost = { lane, startSec, durationSec };
		snapLine = touching(startSec, durationSec);
	}

	function clearGhost() {
		ghost = undefined;
		snapLine = undefined;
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
			transform: defaultTransform()
		});
		clearGhost();
		saveProject(project);
	}

	// --- Tools ---------------------------------------------------------------------------------

	/** Cuts the selected clip at the playhead (or every clip under the playhead if none is selected). */
	function split() {
		for (const track of project.tracks) {
			for (const clip of [...track.clips]) {
				if (selectedId && clip.id !== selectedId) continue;
				const cut = time - clip.startSec;
				if (cut <= MIN_LENGTH || cut >= clip.durationSec - MIN_LENGTH) continue;

				const right = structuredClone($state.snapshot(clip));
				right.id = crypto.randomUUID();
				right.startSec = time;
				right.durationSec = clip.durationSec - cut;
				if (right.type === 'media') right.sourceInSec += cut;
				splitKeys(clip.transform, right.transform, cut);
				clip.durationSec = cut;
				track.clips.push(right);
			}
		}
		saveProject(project);
	}

	/** Adds a 5 second solid at the playhead, in the top lane that has room for it there. */
	function addSolid() {
		const durationSec = 5;
		const options = project.tracks
			.map((_, lane) => ({ lane, start: fit(lane, time, durationSec) }))
			.filter((o): o is { lane: number; start: number } => o.start !== undefined)
			.sort((a, b) => Math.abs(a.start - time) - Math.abs(b.start - time) || a.lane - b.lane);
		if (!options.length) return;

		const id = crypto.randomUUID();
		project.tracks[options[0].lane].clips.push({
			id,
			type: 'solid',
			color: '#7c6cff',
			startSec: options[0].start,
			durationSec,
			transform: defaultTransform()
		});
		selectedId = id;
		saveProject(project);
	}

	// --- Keyframes -----------------------------------------------------------------------------

	/** Selects a key (Shift adds to the selection) and drags it, with the other selected keys, in time. */
	function dragKey(e: PointerEvent, clip: Clip, id: string) {
		if (e.shiftKey) {
			selectedKeys = selectedKeys.includes(id) ? selectedKeys.filter((k) => k !== id) : [...selectedKeys, id];
		} else if (!selectedKeys.includes(id)) {
			selectedKeys = [id];
		}

		const moving = allKeys(clip.transform)
			.filter(({ key }) => selectedKeys.includes(key.id))
			.map(({ key }) => ({ key, from: key.time }));
		if (!moving.length) return e.stopPropagation();

		const first = Math.min(...moving.map((m) => m.from));
		const last = Math.max(...moving.map((m) => m.from));
		startDrag(e, (dx) => {
			// Keys stay on whole frames and inside the clip.
			const delta = Math.min(clip.durationSec - last, Math.max(-first, toFrame(dx)));
			for (const m of moving) m.key.time = m.from + delta;
			for (const prop of Object.values(clip.transform)) prop.keys.sort((a, b) => a.time - b.time);
		});
	}

	function deleteKeys() {
		if (!selectedClip) return;
		removeKeys(selectedClip.transform, selectedKeys, time - selectedClip.startSec);
		selectedKeys = [];
		saveProject(project);
	}

	/** Sets the easing of the selected keys; without an argument it toggles easy ease on/off. */
	function ease(kind?: Ease) {
		if (!selectedClip || !selectedKeys.length) return;
		const keys = allKeys(selectedClip.transform).filter(({ key }) => selectedKeys.includes(key.id));
		const next = kind ?? (keys.every(({ key }) => key.ease === 'ease') ? 'linear' : 'ease');
		setEase(selectedClip.transform, selectedKeys, next);
		saveProject(project);
	}

	function remove() {
		if (!selectedId) return;
		for (const track of project.tracks) track.clips = track.clips.filter((c) => c.id !== selectedId);
		selectedId = undefined;
		saveProject(project);
	}

	function onkeydown(e: KeyboardEvent) {
		if (e.ctrlKey || e.metaKey || (e.target as HTMLElement).closest?.('input, textarea')) return;
		if (e.key === 'Delete' || e.key === 'Backspace') (selectedKeys.length ? deleteKeys : remove)();
		if (e.key === 's' || e.key === 'S') split();
		// Arrow keys step the playhead one frame.
		if (e.key === 'ArrowLeft') time = Math.max(0, toFrame(time - 1 / project.fps));
		if (e.key === 'ArrowRight') time = toFrame(time + 1 / project.fps);
		// J / K jump to the previous / next keyframe of the selected clip, F9 toggles easy ease.
		if ((e.key === 'j' || e.key === 'k') && selectedClip) {
			const half = 0.5 / project.fps;
			const times = keyTimes(selectedClip.transform).map((t) => selectedClip.startSec + t).sort((a, b) => a - b);
			const target = e.key === 'j' ? times.findLast((t) => t < time - half) : times.find((t) => t > time + half);
			if (target !== undefined) time = toFrame(target);
		}
		if (e.key === 'F9') {
			e.preventDefault();
			ease();
		}
	}

	// --- Scrolling and zoom --------------------------------------------------------------------

	/** Mouse wheel scrolls sideways; ctrl + wheel zooms around the pointer. */
	function wheel(node: HTMLElement) {
		async function onwheel(e: WheelEvent) {
			e.preventDefault();
			if (!e.ctrlKey) {
				node.scrollLeft += e.deltaX || e.deltaY;
				return;
			}
			const pointerX = e.clientX - node.getBoundingClientRect().left;
			const sec = (node.scrollLeft + pointerX - offset) / pxPerSec;
			pxPerSec = Math.min(300, Math.max(10, pxPerSec * (e.deltaY < 0 ? 1.15 : 1 / 1.15)));
			await tick();
			node.scrollLeft = offset + sec * pxPerSec - pointerX;
		}
		node.addEventListener('wheel', onwheel, { passive: false });
		return { destroy: () => node.removeEventListener('wheel', onwheel) };
	}

	// Keep the playhead in view while playing.
	$effect(() => {
		time; // only re-run when the playhead moves, not on zoom or resize
		untrack(() => {
			const px = x(time);
			if (px < scroller.scrollLeft || px > scroller.scrollLeft + viewWidth) scroller.scrollLeft = px - 40;
		});
	});

	// A new frame rate moves the playhead onto the new frame grid too.
	$effect(() => {
		project.fps;
		untrack(() => (time = toFrame(time)));
	});

	const kindColor ={ video: 'bg-indigo-500', audio: 'bg-emerald-500', image: 'bg-amber-500' };
	const tool = 'rounded-md border border-line bg-raised px-3 py-1 text-xs hover:bg-line disabled:opacity-40';
</script>

<svelte:window {onkeydown} />

<div class="flex h-full flex-col">
	<div class="flex items-center gap-2 border-b border-line px-3 py-1.5">
		<button class={tool} onclick={addSolid}>+ Solid</button>
		<button class={tool} onclick={split}>Split <kbd class="text-muted">S</kbd></button>
		<button class={tool} onclick={remove} disabled={!selectedId}>Delete <kbd class="text-muted">Del</kbd></button>
		{#if selectedKeys.length}
			<span class="mx-1 h-4 w-px bg-line"></span>
			<span class="text-xs text-muted">{selectedKeys.length} keyframe{selectedKeys.length > 1 ? 's' : ''}</span>
			<button class={tool} onclick={() => ease('ease')}>Ease <kbd class="text-muted">F9</kbd></button>
			<button class={tool} onclick={() => ease('linear')}>Linear</button>
			<button class={tool} onclick={() => ease('hold')}>Hold</button>
		{/if}
		<label class="ml-auto flex items-center gap-2 text-xs text-muted">
			Zoom
			<input type="range" min="10" max="300" bind:value={pxPerSec} class="w-28 accent-accent" />
		</label>
	</div>

	<div class="min-h-0 flex-1 overflow-auto" bind:this={scroller} bind:clientWidth={viewWidth} use:wheel>
		<div class="relative min-h-full" style:width="{x(seconds)}px">
			<!-- Ruler -->
			<div
				role="presentation"
				class="sticky top-0 z-10 h-7 cursor-pointer border-b border-line bg-surface"
				onpointerdown={scrub}
			>
				{#each { length: Math.floor(seconds / tickStep) + 1 } as _, i (i)}
					<span
						class="absolute bottom-0 h-3 border-l border-muted/50 pl-1 text-xs leading-3 text-muted select-none"
						style:left="{x(i * tickStep)}px"
					>
						{formatTick(i * tickStep)}
					</span>
				{/each}
			</div>

			<!-- Lanes: fixed rows, clips sit on top of them -->
			<div
				bind:this={lanesEl}
				role="presentation"
				class="relative mt-1"
				onpointerdown={() => (selectedId = undefined)}
				ondragover={dragover}
				ondragleave={(e) => !e.currentTarget.contains(e.relatedTarget as Node) && clearGhost()}
				ondrop={drop}
			>
				{#each project.tracks as track, i (track.id)}
					<div
						class="mb-1 h-10 rounded {ghost?.lane === i ? 'bg-white/10' : 'bg-bg/60'}"
						style:margin-left="{offset}px"
					></div>
				{/each}

				{#each clips as { clip, lane } (clip.id)}
					{@const asset = assetOf(clip)}
					<div
						role="presentation"
						class="group absolute h-10 cursor-grab touch-none overflow-hidden rounded px-3 py-1 text-xs text-white select-none
							{asset ? kindColor[asset.kind] : clip.type === 'solid' ? '' : 'bg-gray-500'}
							{clip.id === selectedId ? 'ring-2 ring-white' : ''}"
						style:top="{lane * LANE}px"
						style:background-color={clip.type === 'solid' ? clip.color : undefined}
						style:left="{x(clip.startSec)}px"
						style:width="{clip.durationSec * pxPerSec}px"
						onpointerdown={(e) => moveClip(e, clip)}
					>
						<div
							role="presentation"
							class="absolute inset-y-0 left-0 w-2 cursor-ew-resize bg-black/20 hover:bg-white/60"
							onpointerdown={(e) => trimStart(e, clip)}
						></div>
						<span class="block truncate drop-shadow">{clip.type === 'solid' ? 'Solid' : asset?.name}</span>
						{#if clip.id === selectedId}
							{#each keyTimes(clip.transform) as keyTime (keyTime)}
								<span
									class="pointer-events-none absolute bottom-0.5 size-2 -translate-x-1/2 rotate-45 bg-white"
									style:left="{keyTime * pxPerSec}px"
								></span>
							{/each}
						{/if}
						<div
							role="presentation"
							class="absolute inset-y-0 right-0 w-2 cursor-ew-resize bg-black/20 hover:bg-white/60"
							onpointerdown={(e) => trimEnd(e, clip)}
						></div>
					</div>
				{/each}

				{#if snapLine !== undefined}
					<div
						class="pointer-events-none absolute inset-y-0 z-10 w-px -translate-x-1/2 bg-amber-300"
						style:left="{x(snapLine)}px"
					></div>
				{/if}

				{#if ghost}
					<div
						class="pointer-events-none absolute h-10 rounded border-2 border-dashed border-white bg-white/25"
						style:top="{ghost.lane * LANE}px"
						style:left="{x(ghost.startSec)}px"
						style:width="{ghost.durationSec * pxPerSec}px"
					></div>
				{/if}
			</div>

			<!-- Keyframes of the selected clip: one row per animated property -->
			{#if selectedClip && animatedProps.length}
				{@const clip = selectedClip}
				<div class="mt-2 border-t border-line pt-1">
					{#each animatedProps as { key, label } (key)}
						<div class="relative h-6">
							<div
								class="absolute inset-y-1 rounded bg-white/5"
								style:left="{x(clip.startSec)}px"
								style:width="{clip.durationSec * pxPerSec}px"
							></div>
							<span class="pointer-events-none sticky left-2 inline-block text-xs text-muted select-none">
								{label}
							</span>
							{#each clip.transform[key].keys as k (k.id)}
								<div
									role="presentation"
									class="absolute top-1/2 z-10 size-3 -translate-x-1/2 -translate-y-1/2 cursor-ew-resize touch-none
										{k.ease === 'hold' ? '' : k.ease === 'ease' ? 'rounded-full' : 'rotate-45'}
										{selectedKeys.includes(k.id) ? 'bg-amber-300' : 'bg-white'}"
									style:left="{x(clip.startSec + k.time)}px"
									title="{label}: {k.value.toFixed(2)}"
									onpointerdown={(e) => dragKey(e, clip, k.id)}
								></div>
							{/each}
						</div>
					{/each}
				</div>
			{/if}

			<!-- Playhead: line with a labelled handle on the ruler -->
			<div class="pointer-events-none absolute inset-y-0 z-20" style:left="{x(time)}px">
				<div class="absolute inset-y-0 w-0.5 -translate-x-1/2 bg-white"></div>
				<div
					class="absolute top-0 -translate-x-1/2 rounded-b bg-white px-1.5 py-0.5 text-xs font-medium text-black tabular-nums"
				>
					{timecode(time, project.fps)}
				</div>
			</div>
		</div>
	</div>
</div>
