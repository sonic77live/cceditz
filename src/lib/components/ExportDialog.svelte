<script lang="ts">
	import type { Project } from '#lib/types.ts';

	let { project }: { project: Project } = $props();

	let dialog: HTMLDialogElement;
	let height = $state(720);
	let status = $state<'idle' | 'working' | 'done' | 'error'>('idle');
	let progress = $state(0);
	let error = $state('');
	let url = $state<string>();
	let cancelled = false;

	export function open() {
		dialog.showModal();
	}

	async function start() {
		if (url) URL.revokeObjectURL(url);
		url = undefined;
		status = 'working';
		progress = 0;
		cancelled = false;
		try {
			const { exportProject } = await import('#lib/export.ts');
			const blob = await exportProject(project, { height, onProgress: (p) => (progress = p) });
			url = URL.createObjectURL(blob);
			status = 'done';
		} catch (e) {
			status = cancelled ? 'idle' : 'error';
			error = e instanceof Error ? e.message : String(e);
		}
	}

	async function cancel() {
		cancelled = true;
		(await import('#lib/export.ts')).cancelExport();
	}

	const filename = $derived(`${project.name.replace(/[\\/:*?"<>|]/g, '_')}.mp4`);
	const btn = 'rounded-md border border-line bg-raised px-3 py-1.5 text-sm hover:bg-line';
	const primary = 'rounded-md bg-accent px-4 py-1.5 text-sm font-medium text-white hover:bg-accent-hover';
</script>

<dialog
	bind:this={dialog}
	class="m-auto w-full max-w-sm rounded-xl border border-line bg-surface p-6 text-fg backdrop:bg-black/60"
>
	<div class="grid gap-4">
		<h2 class="text-lg font-semibold">Export video</h2>

		{#if status === 'working'}
			<div>
				<div class="h-2 overflow-hidden rounded bg-bg">
					<div class="h-full bg-accent transition-[width]" style:width="{progress * 100}%"></div>
				</div>
				<p class="mt-2 text-sm text-muted">
					{progress === 0 ? 'Preparing…' : `Rendering… ${Math.round(progress * 100)}%`}
				</p>
			</div>
			<div class="flex justify-end"><button class={btn} onclick={cancel}>Cancel</button></div>
		{:else}
			<label class="grid gap-1 text-sm">
				<span class="text-muted">Resolution</span>
				<select bind:value={height} class="rounded-md border border-line bg-bg px-3 py-2">
					{#each [...new Set([360, 480, 720, 1080, project.height])].sort((a, b) => a - b) as h (h)}
						<option value={h}>{h}p</option>
					{/each}
				</select>
			</label>
			<p class="text-xs text-muted">
				Rendered in your browser as MP4. Longer or larger videos take a while.
			</p>

			{#if status === 'error'}
				<pre class="max-h-40 overflow-auto rounded-md bg-bg p-2 text-xs whitespace-pre-wrap text-danger">{error}</pre>
			{/if}

			<div class="flex justify-end gap-2">
				<button class={btn} onclick={() => dialog.close()}>Close</button>
				{#if status === 'done' && url}
					<a class={primary} href={url} download={filename}>Download</a>
				{/if}
				<button class={status === 'done' ? btn : primary} onclick={start}>
					{status === 'done' ? 'Export again' : 'Export'}
				</button>
			</div>
		{/if}
	</div>
</dialog>
