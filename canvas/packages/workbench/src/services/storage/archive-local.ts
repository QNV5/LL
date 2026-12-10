import type { StorageCollection } from "@infinite-canvas/shared/storage";
import { StorageError } from "@infinite-canvas/shared/storage-data";

const root = "/api/canvas-storage";

export class CanvasStorageStartupError extends Error {
    constructor(message: string, cause?: unknown) { super(message, { cause }); }
}

export async function checkLocalCanvasStorage() {
    let response: Response;
    try {
        response = await fetch(`${root}/migration`, { cache: "no-store" });
    } catch (error) {
        throw new CanvasStorageStartupError("无法连接本地档案服务，请启动服务后重试。", error);
    }
    if (response.status === 404 || response.status === 405 || response.headers.get("Content-Type")?.includes("text/html")) {
        throw new CanvasStorageStartupError("当前服务缺少画布存储接口。请退出旧进程，从覆盖更新后的目录重新启动，再刷新页面。");
    }
    if (!response.ok) throw new CanvasStorageStartupError("画布存储暂时不可用，请检查本地服务日志和数据目录权限。");
}

async function request(path: string, init?: RequestInit) {
    const response = await fetch(path, init);
    if (!response.ok) throw new StorageError("STORAGE_UNAVAILABLE");
    return response;
}

export function localCanvasCollection(name: string, binary = false): StorageCollection & {
    migrate(key: string, value: unknown): Promise<void>;
} {
    const endpoint = `${root}/${encodeURIComponent(name)}`;
    const item = (key: string) => `${endpoint}/${encodeURIComponent(key)}`;
    async function write(key: string, value: unknown, migrate = false) {
        await request(item(key) + (migrate ? "?migrate=1" : ""), {
            method: "POST",
            headers: { "Content-Type": binary ? (value as Blob).type || "application/octet-stream" : "application/json" },
            body: binary ? value as Blob : JSON.stringify(value),
        });
    }
    async function list(): Promise<[string, unknown][]> {
        const rows = await (await request(endpoint)).json();
        return binary ? rows.map((key: string) => [key, undefined]) : rows;
    }
    async function getItem<T>(key: string): Promise<T | null> {
        if (!binary) return (await request(item(key))).json();
        const response = await fetch(item(key));
        if (response.status === 404) return null;
        if (!response.ok) throw new StorageError("STORAGE_UNAVAILABLE");
        return await response.blob() as T;
    }
    async function removeItem(key: string) {
        await request(item(key), { method: "DELETE" });
    }
    return {
        getItem,
        async setItem(key, value) { await write(key, value); return value; },
        async migrate(key, value) { await write(key, value, true); },
        removeItem,
        async iterate<T, R>(iterator: (value: T, key: string, index: number) => R) {
            let index = 0;
            for (const [key, row] of await list()) {
                const value = binary ? await getItem<T>(key) : row as T;
                if (value === null) continue;
                const result = iterator(value, key, ++index);
                if (result !== undefined) return result;
            }
        },
        async clear() {
            for (const [key] of await list()) await removeItem(key);
        },
    };
}

export async function migrateCanvasStorage(local: StorageAdapterSources, browser: Record<keyof StorageAdapterSources | "works", StorageCollection>, pluginFiles: (owner: string) => StorageCollection) {
    const state = localCanvasCollection("migration");
    let client = localStorage.getItem("archive-canvas-migration-client");
    if (!client) {
        client = crypto.randomUUID();
        localStorage.setItem("archive-canvas-migration-client", client);
    }
    if (await state.getItem(client)) return;

    async function copy(source: StorageCollection, destination: ReturnType<typeof localCanvasCollection>) {
        const keys: string[] = [];
        await source.iterate((_, key) => { keys.push(key); });
        for (const key of keys) {
            const value = await source.getItem(key);
            if (value !== null) await destination.migrate(key, value);
        }
    }
    await copy(browser.images, local.images);
    await copy(browser.media, local.media);
    const owners = new Set<string>();
    for (const source of [browser.projects, browser.works]) {
        await source.iterate<{ pluginDomains?: { resources: { owner: string }[] }[] }, void>(row => {
            for (const domain of row.pluginDomains ?? []) for (const resource of domain.resources) owners.add(resource.owner);
        });
    }
    for (const owner of owners) await copy(pluginFiles(owner), localCanvasCollection(`plugin-files:${owner}`, true));
    await copy(browser.projects, local.projects);
    await copy(browser.chats, local.chats);
    await state.setItem(client, true);
}

type StorageAdapterSources = Record<"projects" | "chats" | "images" | "media", ReturnType<typeof localCanvasCollection>>;
