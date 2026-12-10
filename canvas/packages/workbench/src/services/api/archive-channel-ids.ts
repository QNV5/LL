export const archiveTextGroup = "archive-managed-text";
export const archiveImageGroup = "archive-managed-image";

export function isArchiveChannel(id: string) {
    return id === archiveTextGroup || id === archiveImageGroup;
}
