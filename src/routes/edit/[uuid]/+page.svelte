<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import CompositionDialog from '#lib/components/CompositionDialog.svelte';
	import EffectControls from '#lib/components/EffectControls.svelte';
	import ExportDialog from '#lib/components/ExportDialog.svelte';
	import MediaBrowser from '#lib/components/MediaBrowser.svelte';
	import Preview from '#lib/components/Preview.svelte';
	import Timeline from '#lib/components/Timeline.svelte';
	import { redo, resetHistory, undo } from '#lib/history.ts';
	import { loadProject, saveProject } from '#lib/storage.ts';
	import { projectDuration, type Project } from '#lib/types.ts';

	let project = $state<Project>();
	let exportDialog = $state<ExportDialog>();
	let compositionDialog = $state<CompositionDialog>();
	let time = $state(0); // playhead, in seconds
	let playing = $state(false);
	let selectedId = $state<string>(); // selected clip

	onMount(async () => {
		project = await loadProject(page.params.uuid!);
		if (!project) return goto(resolve('/open'));
		// The timeline always shows a fixed set of lanes.
		while (project.tracks.length < 5) project.tracks.push({ id: crypto.randomUUID(), clips: [] });
		resetHistory(project);
	});

	/** Ctrl+Z undoes, Ctrl+Shift+Z or Ctrl+Y redoes. */
	function onkeydown(e: KeyboardEvent) {
		if (!project || !(e.ctrlKey || e.metaKey) || (e.target as HTMLElement).closest?.('textarea, input[type=text]')) return;
		const key = e.key.toLowerCase();
		if (key !== 'z' && key !== 'y') return;
		e.preventDefault();

		const snapshot = key === 'y' || e.shiftKey ? redo() : undo();
		if (!snapshot) return;
		Object.assign(project, JSON.parse(snapshot));
		saveProject(project, { record: false });
	}
</script>

<svelte:head><title>{project?.name ?? 'Editor'}</title></svelte:head>
<svelte:window {onkeydown} />

{#if project}
	<div class="grid h-screen grid-cols-1 grid-rows-[auto_1fr_22rem]">
		<header class="flex items-center gap-4 border-b border-line bg-surface px-4 py-2">
			<a href={resolve('/open')} class="text-muted hover:text-fg">← Projects</a>
			<h1 class="font-medium">{project.name}</h1>
			<button
				class="rounded-md border border-line bg-raised px-3 py-1 text-xs hover:bg-line"
				onclick={() => compositionDialog?.open()}
			>
				Composition: {project.width}×{project.height} · {project.fps} fps
			</button>
			<button
				class="ml-auto rounded-md bg-accent px-4 py-1.5 text-sm font-medium text-white hover:bg-accent-hover disabled:opacity-40"
				disabled={projectDuration(project) === 0}
				onclick={() => exportDialog?.open()}
			>
				Export
			</button>
		</header>

		<div class="grid min-h-0 grid-cols-[18rem_minmax(0,1fr)_20rem]">
			<aside class="min-h-0 overflow-y-auto border-r border-line bg-surface">
				<MediaBrowser {project} />
			</aside>
			<section class="min-h-0 bg-bg">
				<Preview {project} bind:time bind:playing />
			</section>
			<aside class="min-h-0 border-l border-line bg-surface">
				<EffectControls {project} {selectedId} bind:time />
			</aside>
		</div>

		<footer class="min-h-0 border-t border-line bg-surface">
			<Timeline {project} bind:time bind:selectedId />
		</footer>

		<ExportDialog bind:this={exportDialog} {project} />
		<CompositionDialog bind:this={compositionDialog} {project} />
	</div>
{/if}
