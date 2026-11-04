<script lang="ts">
	import { alignProject } from '#lib/frames.ts';
	import { saveProject } from '#lib/storage.ts';
	import type { Project } from '#lib/types.ts';

	let { project }: { project: Project } = $props();

	let dialog: HTMLDialogElement;

	export function open() {
		dialog.showModal();
	}

	const PRESETS = [
		{ label: 'HD 1080p (16:9)', width: 1920, height: 1080 },
		{ label: 'HD 720p (16:9)', width: 1280, height: 720 },
		{ label: '4K UHD (16:9)', width: 3840, height: 2160 },
		{ label: 'Vertical (9:16)', width: 1080, height: 1920 },
		{ label: 'Square (1:1)', width: 1080, height: 1080 }
	];
	const FPS = [24, 25, 30, 50, 60];

	const preset = $derived(
		PRESETS.findIndex((p) => p.width === project.width && p.height === project.height)
	);
	const fpsOptions = $derived([...new Set([...FPS, project.fps])].sort((a, b) => a - b));

	const save = () => saveProject(project);

	function setSize(width: number, height: number) {
		project.width = width;
		project.height = height;
		save();
	}

	/** Commits a typed size if it is sensible, otherwise puts the old value back. */
	function typedSize(e: Event & { currentTarget: HTMLInputElement }, key: 'width' | 'height') {
		const value = Math.round(e.currentTarget.valueAsNumber);
		if (value >= 16 && value <= 8192) {
			project[key] = value;
			save();
		} else {
			e.currentTarget.value = String(project[key]);
		}
	}

	function setFps(fps: number) {
		project.fps = fps;
		alignProject(project); // clips snap to the new frame grid
		save();
	}

	const field = 'rounded-md border border-line bg-bg px-3 py-2 text-sm';
</script>

<dialog
	bind:this={dialog}
	class="m-auto w-full max-w-sm rounded-xl border border-line bg-surface p-6 text-fg backdrop:bg-black/60"
>
	<div class="grid gap-4">
		<h2 class="text-lg font-semibold">Composition settings</h2>

		<label class="grid gap-1 text-sm">
			<span class="text-muted">Preset</span>
			<select
				class={field}
				value={preset}
				onchange={(e) => {
					const p = PRESETS[+e.currentTarget.value];
					if (p) setSize(p.width, p.height);
				}}
			>
				{#each PRESETS as p, i (p.label)}
					<option value={i}>{p.label}</option>
				{/each}
				<option value={-1}>Custom</option>
			</select>
		</label>

		<div class="grid grid-cols-2 gap-3">
			<label class="grid gap-1 text-sm">
				<span class="text-muted">Width (px)</span>
				<input
					type="number"
					min="16"
					max="8192"
					class={field}
					value={project.width}
					onchange={(e) => typedSize(e, 'width')}
				/>
			</label>
			<label class="grid gap-1 text-sm">
				<span class="text-muted">Height (px)</span>
				<input
					type="number"
					min="16"
					max="8192"
					class={field}
					value={project.height}
					onchange={(e) => typedSize(e, 'height')}
				/>
			</label>
		</div>

		<div class="grid grid-cols-2 gap-3">
			<label class="grid gap-1 text-sm">
				<span class="text-muted">Frame rate</span>
				<select class={field} value={project.fps} onchange={(e) => setFps(+e.currentTarget.value)}>
					{#each fpsOptions as fps (fps)}
						<option value={fps}>{fps} fps</option>
					{/each}
				</select>
			</label>
			<label class="grid gap-1 text-sm">
				<span class="text-muted">Background</span>
				<input
					type="color"
					class="h-[2.375rem] w-full cursor-pointer rounded-md border border-line bg-transparent"
					value={project.background}
					oninput={(e) => {
						project.background = e.currentTarget.value;
						save();
					}}
				/>
			</label>
		</div>

		<p class="text-xs text-muted">
			Changing the frame rate moves clips to the nearest frame of the new rate. Clip positions are
			measured in pixels, so they stay put when the size changes.
		</p>

		<div class="flex justify-end">
			<button
				class="rounded-md bg-accent px-4 py-1.5 text-sm font-medium text-white hover:bg-accent-hover"
				onclick={() => dialog.close()}
			>
				Done
			</button>
		</div>
	</div>
</dialog>
