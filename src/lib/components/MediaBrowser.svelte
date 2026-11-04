<script lang="ts">
	import { onMount } from 'svelte';
	import { assetKey, saveProject } from '#lib/storage.ts';
	import type { Asset, Project } from '#lib/types.ts';
	import { get, set } from 'idb-keyval';

	let { project }: { project: Project } = $props();

	let urls = $state<Record<string, string>>({});
	let dragging = $state(false);

	// Load the stored files of existing assets as object URLs.
	onMount(() => {
		for (const asset of project.assets) {
			get<Blob>(assetKey(asset.id)).then((blob) => {
				if (blob) urls[asset.id] = URL.createObjectURL(blob);
			});
		}
		return () => Object.values(urls).forEach(URL.revokeObjectURL);
	});

	/** Reads duration / size from the file itself. */
	function readMeta(file: File, url: string, kind: Asset['kind']): Promise<Partial<Asset>> {
		return new Promise((resolve) => {
			if (kind === 'image') {
				const img = new Image();
				img.onload = () => resolve({ width: img.naturalWidth, height: img.naturalHeight });
				img.onerror = () => resolve({});
				img.src = url;
				return;
			}
			const el = document.createElement(kind);
			el.preload = 'metadata';
			el.onloadedmetadata = () =>
				resolve({
					durationSec: el.duration,
					...(el instanceof HTMLVideoElement && { width: el.videoWidth, height: el.videoHeight })
				});
			el.onerror = () => resolve({});
			el.src = url;
		});
	}

	async function addFiles(files: Iterable<File>) {
		for (const file of files) {
			const kind = file.type.split('/')[0] as Asset['kind'];
			if (!['video', 'audio', 'image'].includes(kind)) continue;

			const id = crypto.randomUUID();
			const url = URL.createObjectURL(file);
			const meta = await readMeta(file, url, kind);
			await set(assetKey(id), file);

			urls[id] = url;
			project.assets.push({ id, kind, name: file.name, mimeType: file.type, ...meta });
		}
		await saveProject(project);
	}

	// Hovering a video scrubs it: the white line follows the mouse and the video shows that frame.
	let scrub = $state<{ id: string; x: number }>();

	function scrubTo(e: MouseEvent, id: string) {
		const box = e.currentTarget as HTMLElement;
		const rect = box.getBoundingClientRect();
		const x = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
		const video = box.querySelector('video');
		if (video?.duration) video.currentTime = x * video.duration;
		scrub = { id, x };
	}

	function scrubEnd(e: MouseEvent) {
		scrub = undefined;
		const video = (e.currentTarget as HTMLElement).querySelector('video');
		if (video) video.currentTime = 0;
	}
</script>

<div
	class="flex h-full flex-col gap-3 p-3 {dragging ? 'bg-accent/10' : ''}"
	role="region"
	aria-label="Media browser"
	ondragover={(e) => {
		e.preventDefault();
		dragging = true;
	}}
	ondragleave={() => (dragging = false)}
	ondrop={(e) => {
		e.preventDefault();
		dragging = false;
		addFiles(e.dataTransfer?.files ?? []);
	}}
>
	<label
		class="cursor-pointer rounded-lg border border-dashed border-line py-4 text-center text-sm text-muted hover:border-accent"
	>
		Drop files here or click to browse
		<input
			type="file"
			multiple
			accept="video/*,audio/*,image/*"
			class="hidden"
			onchange={(e) => addFiles(e.currentTarget.files ?? [])}
		/>
	</label>

	<ul class="grid grid-cols-2 gap-2 overflow-y-auto">
		{#each project.assets as asset (asset.id)}
			<li class="overflow-hidden rounded-lg bg-raised" title={asset.name}>
				<div
					role="presentation"
					class="relative grid aspect-video place-items-center bg-black"
					onmousemove={asset.kind === 'video' ? (e) => scrubTo(e, asset.id) : undefined}
					onmouseleave={scrubEnd}
				>
					{#if !urls[asset.id]}
						<span class="text-xs text-muted">Loading…</span>
					{:else if asset.kind === 'video'}
						<video src={urls[asset.id]} muted preload="auto" class="size-full object-contain"
						></video>
						{#if scrub?.id === asset.id}
							<div
								class="pointer-events-none absolute inset-y-0 w-px bg-white"
								style:left="{scrub.x * 100}%"
							></div>
						{/if}
					{:else if asset.kind === 'image'}
						<img src={urls[asset.id]} alt={asset.name} class="size-full object-contain" />
					{:else}
						<span class="text-2xl">♪</span>
					{/if}
				</div>
				<p class="truncate px-2 py-1 text-xs">{asset.name}</p>
			</li>
		{/each}
	</ul>
</div>
