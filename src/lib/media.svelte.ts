import { get } from 'idb-keyval';
import { assetKey } from './storage.ts';
import type { Asset } from './types.ts';

/** Object URLs of the stored media files, by asset id. Shared by the media browser and the preview. */
export const urls = $state<Record<string, string>>({});

/** The asset currently being dragged out of the media browser (the drag API hides it until drop). */
export const drag = $state<{ assetId?: string }>({});

export async function loadUrls(assets: Asset[]) {
	for (const asset of assets) {
		if (urls[asset.id]) continue;
		const blob = await get<Blob>(assetKey(asset.id));
		if (blob) urls[asset.id] = URL.createObjectURL(blob);
	}
}
