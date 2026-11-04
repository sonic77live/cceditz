<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { createProject, deleteProject, listProjects, saveProject } from '#lib/storage.ts';
	import type { Project } from '#lib/types.ts';

	let projects = $state<Project[]>([]);
	let dialog: HTMLDialogElement;
	let name = $state('');

	const refresh = async () => (projects = await listProjects());
	onMount(refresh);

	async function create() {
		const project = await createProject(name.trim());
		await goto(resolve('/edit/[uuid]', { uuid: project.id }));
	}

	async function rename(project: Project) {
		const next = prompt('Rename project', project.name)?.trim();
		if (!next) return;
		await saveProject({ ...project, name: next });
		await refresh();
	}

	async function remove(project: Project) {
		if (!confirm(`Delete "${project.name}"?`)) return;
		await deleteProject(project);
		await refresh();
	}

	const btn = 'rounded-md border border-line bg-raised px-3 py-1.5 text-sm hover:bg-line';
	const primary = 'rounded-md bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-hover';
</script>

<svelte:head><title>Projects</title></svelte:head>

<main class="mx-auto max-w-3xl px-6 py-12">
	<header class="mb-8 flex items-center justify-between">
		<h1 class="text-3xl font-semibold">Projects</h1>
		<button
			class={primary}
			onclick={() => {
				name = '';
				dialog.showModal();
			}}
		>
			+ New project
		</button>
	</header>

	<ul class="grid gap-3">
		{#each projects as project (project.id)}
			<li class="flex items-center gap-3 rounded-xl border border-line bg-surface p-4">
				<a class="min-w-0 flex-1" href={resolve('/edit/[uuid]', { uuid: project.id })}>
					<p class="truncate font-medium">{project.name}</p>
					<p class="text-sm text-muted">Edited {new Date(project.updatedAt).toLocaleString()}</p>
				</a>
				<button class={btn} onclick={() => rename(project)}>Rename</button>
				<button class={btn} onclick={() => remove(project)}>Delete</button>
			</li>
		{:else}
			<li class="rounded-xl border border-dashed border-line py-16 text-center text-muted">
				No projects yet.
			</li>
		{/each}
	</ul>
</main>

<dialog
	bind:this={dialog}
	class="m-auto w-full max-w-sm rounded-xl border border-line bg-surface p-6 text-fg backdrop:bg-black/60"
>
	<form
		class="grid gap-4"
		onsubmit={(e) => {
			e.preventDefault();
			create();
		}}
	>
		<h2 class="text-lg font-semibold">Project name</h2>
		<input
			class="rounded-md border border-line bg-bg px-3 py-2 outline-none focus:border-accent"
			bind:value={name}
			maxlength="100"
		/>
		<div class="flex justify-end gap-2">
			<button type="button" class={btn} onclick={() => dialog.close()}>Cancel</button>
			<button class={primary} disabled={!name.trim()}>Create</button>
		</div>
	</form>
</dialog>
