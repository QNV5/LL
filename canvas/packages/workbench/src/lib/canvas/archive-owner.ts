import type { ArchiveOwner } from "@infinite-canvas/shared/canvas/schema/canvas";

export function readArchiveOwner(params: URLSearchParams): ArchiveOwner | undefined {
    const kind = params.get("owner");
    const id = params.get("ownerId");
    if ((kind === "project" || kind === "group") && id && /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(id)) {
        return { kind, id: id.toLowerCase() };
    }
}

export function ownerKey(owner?: ArchiveOwner) {
    return owner ? `${owner.kind}:${owner.id}` : "";
}

export function canvasOwnerPath(owner?: ArchiveOwner, canvasId?: string) {
    const path = canvasId ? `/canvas/${encodeURIComponent(canvasId)}` : "/canvas";
    return owner ? `${path}?${new URLSearchParams({ owner: owner.kind, ownerId: owner.id })}` : path;
}

export function canvasListPath(owner?: ArchiveOwner) {
    return owner ? canvasOwnerPath(owner) : "/canvas?legacy=1";
}

export function archiveOwnerPath(owner: ArchiveOwner) {
    return owner.kind === "project" ? `/archive.html#${owner.id}/canvas` : `/groups.html?group=${owner.id}#canvas`;
}
