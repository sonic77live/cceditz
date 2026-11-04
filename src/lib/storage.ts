import { delMany, entries, get, set } from 'idb-keyval';
import { alignProject } from './frames';
import { record } from './history';
import { defaultTransform, newProject, type Project } from './types';

// Projects live under "project:<id>", media files under "asset:<id>".
// Browser only: call from onMount or event handlers, not during SSR.

const projectKey = (id: string) => `project:${id}`;
export const assetKey = (id: string) => `asset:${id}`;

export async function listProjects(): Promise<Project[]> {
	const all = await entries<string, Project>();
	return all
		.filter(([key]) => String(key).startsWith('project:'))
		.map(([, project]) => project)
		.filter((project) => project?.id && project.assets) // skip records from older formats
		.sort((a, b) => b.updatedAt - a.updatedAt);
}

export async function loadProject(id: string) {
	const project = await get<Project>(projectKey(id));
	if (project) {
		project.background ??= '#000000';
		alignProject(project);
	}
	// Older projects stored plain numbers as transform; reset them to the animatable format.
	for (const track of project?.tracks ?? []) {
		for (const clip of track.clips) {
			if (typeof clip.transform?.x !== 'object') clip.transform = defaultTransform();
			// Keys saved before they had ids.
			for (const prop of Object.values(clip.transform)) for (const key of prop.keys) key.id ??= crypto.randomUUID();
		}
	}
	return project;
}

/**
 * Saves the project and, unless `record` is false, adds it to the undo history.
 * Saves with the same `mergeKey` in quick succession become one undo step.
 */
export async function saveProject(
	project: Project,
	{ record: addToHistory = true, mergeKey }: { record?: boolean; mergeKey?: string } = {}
) {
	// Reactive proxies can't be structured-cloned, so copy to plain JSON first.
	const json = JSON.stringify(project);
	if (addToHistory) record(json, mergeKey);
	await set(projectKey(project.id), { ...JSON.parse(json), updatedAt: Date.now() });
}

export async function createProject(name: string) {
	const project = newProject(name);
	await saveProject(project);
	return project;
}

export async function deleteProject(project: Project) {
	await delMany([projectKey(project.id), ...project.assets.map((a) => assetKey(a.id))]);
}
