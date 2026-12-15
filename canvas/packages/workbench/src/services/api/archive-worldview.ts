import { readArchiveOwner } from "@workbench/lib/canvas/archive-owner";

export function scopedEndpoint(path: string) {
    const owner = readArchiveOwner(new URLSearchParams(location.search));
    return owner ? path + "?" + new URLSearchParams({ owner: owner.kind, ownerId: owner.id }) : path;
}

// Browser-side model channels bypass the archive's text and image proxies.
export async function archiveBackground(signal?: AbortSignal): Promise<string> {
    const path = "/api/canvas-worldview";
    const url = scopedEndpoint(path);
    if (url === path) return "";
    const response = await fetch(url, { signal });
    if (!response.ok) throw new Error("读取画布所属作品的世界观失败，请刷新画布");
    return (await response.json()).background;
}
