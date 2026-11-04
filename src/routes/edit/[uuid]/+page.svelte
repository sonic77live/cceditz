<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import MediaBrowser from '#lib/components/MediaBrowser.svelte';
	import { loadProject } from '#lib/storage.ts';
	import type { Project } from '#lib/types.ts';

	let project = $state<Project>();

	onMount(async () => {
		project = await loadProject(page.params.uuid!);
		if (!project) await goto(resolve('/open'));
	});
</script>

<svelte:head><title>{project?.name ?? 'Editor'}</title></svelte:head>

{#if project}
	<div class="grid h-screen grid-rows-[auto_1fr_16rem]">
		<header class="flex items-center gap-4 border-b border-line bg-surface px-4 py-2">
			<a href={resolve('/open')} class="text-muted hover:text-fg">← Projects</a>
			<h1 class="font-medium">{project.name}</h1>
			<button class="ml-auto rounded-md bg-accent px-4 py-1.5 text-sm font-medium text-white">
				Export
			</button>
		</header>

		<div class="grid min-h-0 grid-cols-[18rem_1fr]">
			<aside class="min-h-0 overflow-y-auto border-r border-line bg-surface">
				<MediaBrowser {project} />
			</aside>
			<section class="grid place-items-center p-6">
				<div
					class="grid aspect-video max-h-full w-full place-items-center bg-black text-muted"
				>
					Preview
				</div>
			</section>
		</div>

		<footer class="border-t border-line bg-surface p-3 text-muted">Timeline</footer>
	</div>
{/if}
