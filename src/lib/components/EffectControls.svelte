<script lang="ts">
	import {
		PROPS,
		keyAt,
		neighbourKey,
		setValue,
		toggleAnimated,
		toggleKey,
		valueAt
	} from '#lib/animation.ts';
	import { saveProject } from '#lib/storage.ts';
	import type { Prop, Project } from '#lib/types.ts';

	let {
		project,
		selectedId,
		time = $bindable()
	}: { project: Project; selectedId?: string; time: number } = $props();

	const clip = $derived(project.tracks.flatMap((t) => t.clips).find((c) => c.id === selectedId));
	const asset = $derived(
		clip?.type === 'media' ? project.assets.find((a) => a.id === clip.assetId) : undefined
	);

	// The playhead position inside the clip; keys are always set at this time.
	const local = $derived(clip ? Math.min(Math.max(time - clip.startSec, 0), clip.durationSec) : 0);

	// Edits to the same field in quick succession (typing, dragging the color picker) undo as one step.
	const save = (mergeKey?: string) => saveProject(project, { mergeKey });

	/** Moves the playhead to the previous / next keyframe of a property. */
	function jump(prop: Prop, direction: -1 | 1) {
		const key = neighbourKey(prop, local, direction);
		if (clip && key) time = clip.startSec + key.time;
	}

	const icon = 'grid size-6 shrink-0 place-items-center rounded text-sm hover:bg-line disabled:opacity-30 disabled:hover:bg-transparent';
</script>

<div class="flex h-full flex-col gap-4 overflow-y-auto p-4 text-sm">
	<h2 class="text-xs font-medium tracking-widest text-muted uppercase">Effect controls</h2>

	{#if !clip}
		<p class="text-muted">Select a clip on the timeline to edit its properties.</p>
	{:else}
		<p class="truncate font-medium">{clip.type === 'solid' ? 'Solid' : (asset?.name ?? 'Clip')}</p>

		{#if clip.type === 'solid'}
			<label class="flex items-center justify-between">
				Color
				<input
					type="color"
					value={clip.color}
					oninput={(e) => {
						clip.color = e.currentTarget.value;
						save(`${clip.id}:color`);
					}}
					class="h-7 w-12 cursor-pointer rounded border border-line bg-transparent"
				/>
			</label>
		{/if}

		<div class="grid gap-2">
			{#each PROPS as { key, label, unit, min, max } (key)}
				{@const prop = clip.transform[key]}
				{@const animated = prop.keys.length > 0}
				<div class="flex items-center gap-1">
					<button
						class="{icon} {animated ? 'text-accent' : 'text-muted'}"
						title={animated ? 'Turn off keyframes' : 'Animate: add a keyframe at the playhead'}
						onclick={() => {
							toggleAnimated(prop, local);
							save();
						}}
					>
						⏱
					</button>
					<label class="flex min-w-0 flex-1 items-center justify-between gap-1">
						<span class="truncate text-muted">{label}</span>
						<span class="flex items-center gap-1">
							<input
								type="number"
								{min}
								{max}
								value={+valueAt(prop, local).toFixed(2)}
								oninput={(e) => {
									const value = e.currentTarget.valueAsNumber;
									if (!Number.isFinite(value)) return;
									setValue(prop, local, value);
									save(`${clip.id}:${key}`);
								}}
								class="w-[4.5rem] rounded border border-line bg-bg px-2 py-1 text-right tabular-nums"
							/>
							<span class="w-3 text-xs text-muted">{unit}</span>
						</span>
					</label>

					<!-- Keyframe navigator: previous key, add/remove key at the playhead, next key -->
					<div class="flex w-[4.5rem] shrink-0 justify-end">
						{#if animated}
							<button
								class={icon}
								title="Previous keyframe"
								disabled={!neighbourKey(prop, local, -1)}
								onclick={() => jump(prop, -1)}
							>
								◀
							</button>
							<button
								class="{icon} text-accent"
								title="Add or remove a keyframe at the playhead"
								onclick={() => {
									toggleKey(prop, local);
									save();
								}}
							>
								{keyAt(prop, local) ? '◆' : '◇'}
							</button>
							<button
								class={icon}
								title="Next keyframe"
								disabled={!neighbourKey(prop, local, 1)}
								onclick={() => jump(prop, 1)}
							>
								▶
							</button>
						{/if}
					</div>
				</div>
			{/each}
		</div>

		<p class="text-xs text-muted">
			Click ⏱ to animate a property. While it is animated, changing a value sets a keyframe at the
			playhead. Keyframes appear below the lanes of the timeline: drag them, select several with
			Shift, change their easing, or press Delete to remove them. J / K jump to the previous / next
			keyframe.
		</p>
	{/if}
</div>
