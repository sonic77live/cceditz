import { delMany, entries, get, set } from 'idb-keyval';
import { newProject, type Project } from './types';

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

export const loadProject = (id: string) => get<Project>(projectKey(id));

export async function saveProject(project: Project) {
	// Reactive proxies can't be structured-cloned, so copy to plain JSON first.
	const plain = JSON.parse(JSON.stringify(project));
	await set(projectKey(project.id), { ...plain, updatedAt: Date.now() });
}

export async function createProject(name: string) {
	const project = newProject(name);
	await saveProject(project);
	return project;
}

export async function deleteProject(project: Project) {
	await delMany([projectKey(project.id), ...project.assets.map((a) => assetKey(a.id))]);
}
