// Undo / redo: a list of project snapshots (JSON strings). Every save of the project adds one.
// Only the editor uses it; call resetHistory() when a project is opened.

const LIMIT = 200;

let snapshots: string[] = [];
let index = -1; // the snapshot that matches the current project
let lastKey: string | undefined;
let lastTime = 0;

export function resetHistory(project: unknown) {
	snapshots = [JSON.stringify(project)];
	index = 0;
	lastKey = undefined;
}

/**
 * Remembers a new state. Saves with the same `mergeKey` less than a second apart (typing in a
 * number field, dragging a color picker) replace each other, so they undo as one step.
 */
export function record(json: string, mergeKey?: string) {
	if (json === snapshots[index]) return;
	snapshots.length = index + 1; // a new change drops the redo steps
	const now = Date.now();
	if (mergeKey && mergeKey === lastKey && now - lastTime < 1000 && index > 0) {
		snapshots[index] = json;
	} else {
		snapshots.push(json);
		index++;
		if (snapshots.length > LIMIT) {
			snapshots.shift();
			index--;
		}
	}
	lastKey = mergeKey;
	lastTime = now;
}

/** The previous state, or undefined if there is none. */
export function undo() {
	lastKey = undefined;
	return index > 0 ? snapshots[--index] : undefined;
}

/** The next state, or undefined if there is none. */
export function redo() {
	lastKey = undefined;
	return index < snapshots.length - 1 ? snapshots[++index] : undefined;
}
