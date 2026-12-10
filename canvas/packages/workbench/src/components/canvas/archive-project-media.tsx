import type { CanvasAssetInput } from "@infinite-canvas/plugin-sdk";
import type { ArchiveOwner } from "@infinite-canvas/shared/canvas/schema/canvas";
import { useEffect, useState } from "react";
import { Button } from "@infinite-canvas/plugin-sdk/ui/button";
import { CanvasDialog } from "./canvas-dialog";

type Project = { id: string; name: string; archived: boolean };
type TextAsset = Extract<CanvasAssetInput, { kind: "text" }>;
type Character = { id: string; name: string; wardrobe?: string[] } & Record<string, unknown>;
type Story = { id: string; name: string; summary: string; content: string; character_ids: string[] };
type MediaAsset = { kind: "media"; id: string; name: string; title: string; mime: string; url: string };
type ArchiveAsset = MediaAsset | (TextAsset & { id: string; category: "characters" | "stories" });
const categories = { media: "媒体", characters: "角色", stories: "剧情" } as const;
type Category = keyof typeof categories;

const characterFields = {
    aliases: "别名", disambiguation: "消歧说明", gender: "性别", age: "年龄",
    birthday: "生日", species: "种族 / 物种", occupation: "职业 / 身份", faction: "阵营",
    tags: "标签", appearance: "外貌特征", personality: "性格与动机",
    abilities: "能力与限制", background: "背景经历", arc: "角色弧光", plot: "涉及剧情",
};

function characterAsset(row: Character): ArchiveAsset {
    const sections = Object.entries(characterFields).flatMap(([key, label]) => {
        const value = row[key];
        const text = (Array.isArray(value) ? value.join("、") : typeof value === "string" ? value : "").trim();
        return text ? [`## ${label}\n\n${text}`] : [];
    });
    if (row.wardrobe?.length) sections.push("## 衣物\n\n" + row.wardrobe.map(item => `- ${item}`).join("\n"));
    return { kind: "text", category: "characters", id: row.id, title: row.name, content: [`# ${row.name}`, ...sections].join("\n\n") };
}

function storyAsset(row: Story, names: Map<string, string>): ArchiveAsset {
    const characters = row.character_ids.map(id => names.get(id)).filter(Boolean).join("、");
    const sections = [
        row.summary && `## 摘要\n\n${row.summary}`,
        characters && `## 涉及角色\n\n${characters}`,
        row.content && `## 正文\n\n${row.content}`,
    ].filter(Boolean);
    return { kind: "text", category: "stories", id: row.id, title: row.name, content: [`# ${row.name}`, ...sections].join("\n\n") };
}

type Output = { title: string; name: string; kind: "image" | "video"; read: (signal: AbortSignal) => Promise<Blob> };
type Props = { close: () => void; signal?: AbortSignal; owner?: ArchiveOwner } & (
    { output: Output; insert?: never } |
    { output?: never; insert: (asset: File | TextAsset, signal: AbortSignal) => Promise<void> }
);

async function archiveFetch(path: string, options: RequestInit) {
    const response = await fetch(path, options);
    if (!response.ok) {
        const error = await response.json().catch(() => null);
        throw new Error(error?.message || error?.error || `档案库请求失败（${response.status}）`);
    }
    return response;
}

export function ArchiveProjectMedia({ close, insert, output, signal, owner }: Props) {
    const [controller] = useState(() => new AbortController());
    const active = signal ? AbortSignal.any([signal, controller.signal]) : controller.signal;
    const [projects, setProjects] = useState<Project[]>([]);
    const [project, setProject] = useState("");
    const [assets, setAssets] = useState<ArchiveAsset[]>([]);
    const [category, setCategory] = useState<Category>("media");
    const [search, setSearch] = useState("");
    const [error, setError] = useState("");
    const [loading, setLoading] = useState(true);
    const [busy, setBusy] = useState(false);
    const [saved, setSaved] = useState(false);

    useEffect(() => {
        const request = new AbortController();
        const pending = signal ? AbortSignal.any([signal, request.signal]) : request.signal;
        const projectList = archiveFetch("/api/projects", { signal: pending }).then(response => response.json() as Promise<Project[]>);
        const allowedIds = owner?.kind === "group"
            ? archiveFetch(`/api/groups/${encodeURIComponent(owner.id)}`, { signal: pending })
                .then(response => response.json())
                .then(group => Object.keys(group.works))
            : Promise.resolve(owner ? [owner.id] : undefined);
        void Promise.all([projectList, allowedIds])
            .then(([rows, ids]) => {
                if (pending.aborted) return;
                const available = rows.filter(row => (!ids || ids.includes(row.id)) && (!output || !row.archived));
                setProjects(available);
                setProject(available[0]?.id || "");
            })
            .catch(err => { if (!pending.aborted) setError(err.message); })
            .finally(() => { if (!pending.aborted) setLoading(false); });
        return () => request.abort();
    }, [signal, output, owner]);

    const projectPath = `/api/projects/${encodeURIComponent(project)}`;
    const path = `${projectPath}/assets`;
    useEffect(() => {
        setAssets([]);
        if (output || !project) return;
        const request = new AbortController();
        const pending = signal ? AbortSignal.any([signal, request.signal]) : request.signal;
        setLoading(true);
        setError("");
        const read = async <T,>(route: string): Promise<T> =>
            (await archiveFetch(`${projectPath}/${route}`, { signal: pending })).json();
        const load = async (): Promise<ArchiveAsset[]> => {
            if (category === "media") {
                const rows = await read<Omit<MediaAsset, "kind">[]>("assets");
                return rows.filter(row => /^(image|video|audio)\//.test(row.mime)).map(row => ({ ...row, kind: "media" }));
            }
            const characters = read<Character[]>("characters");
            if (category === "characters") return (await characters).map(characterAsset);
            const [stories, cast] = await Promise.all([read<Story[]>("stories"), characters]);
            const names = new Map(cast.map(row => [row.id, row.name]));
            return stories.map(row => storyAsset(row, names));
        };
        void load()
            .then(rows => { if (!pending.aborted) setAssets(rows); })
            .catch(err => { if (!pending.aborted) setError(err.message); })
            .finally(() => { if (!pending.aborted) setLoading(false); });
        return () => request.abort();
    }, [category, projectPath, project, output, signal]);

    const dismiss = () => { controller.abort(); close(); };
    async function run(asset?: ArchiveAsset) {
        if (!project || busy || loading || saved) return;
        setError("");
        setBusy(true);
        try {
            if (output) {
                const blob = await output.read(active);
                const extension = ({ "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp",
                    "image/gif": "gif", "video/mp4": "mp4", "video/webm": "webm", "video/quicktime": "mov"
                } as Record<string, string>)[blob.type.toLowerCase().split(";")[0]];
                const query = new URLSearchParams({
                    name: extension ? `${output.name}.${extension}` : output.name,
                    title: output.title.trim().slice(0, 250) || output.name,
                    category: output.kind === "video" ? "animation" : "cg",
                });
                await archiveFetch(`${path}?${query}`, { method: "POST", body: blob, signal: active });
                setSaved(true);
            } else if (asset) {
                if (asset.kind === "text") {
                    await insert({ kind: "text", title: asset.title, content: asset.content }, active);
                } else {
                    const blob = await (await archiveFetch(asset.url, { signal: active })).blob();
                    await insert(new File([blob], asset.name, { type: asset.mime }), active);
                }
                dismiss();
            }
        } catch (err) {
            if (!active.aborted) setError(err instanceof Error ? err.message : "操作失败");
        } finally {
            if (!active.aborted) setBusy(false);
        }
    }

    const query = search.trim().toLowerCase();
    const matches = assets.filter(asset => {
        const text = asset.kind === "text" ? asset.content : asset.name;
        return `${asset.title} ${text}`.toLowerCase().includes(query);
    });
    return <CanvasDialog title={output ? "保存到项目素材" : "插入项目素材"} open width={640}
        onClose={() => { if (!busy) dismiss(); }}>
        <div className="grid gap-4">
            <label className="grid gap-2">档案项目
                <select className="rounded border bg-background p-2" value={project} disabled={busy || saved}
                    onChange={event => { setAssets([]); setError(""); setProject(event.target.value); }}>
                    <option value="" disabled>选择项目</option>
                    {projects.map(row => <option value={row.id} key={row.id}>{row.name}{row.archived ? "（已归档）" : ""}</option>)}
                </select>
            </label>
            {error && <p role="alert" className="text-red-500">{error}</p>}
            {loading && <p role="status">正在读取…</p>}
            {!loading && !error && !projects.length && <p>暂无可用项目。<a className="underline" href="/projects.html">打开档案项目</a></p>}
            {output ? (
                saved ? <p role="status">已保存。<a className="underline" target="_top" href={`/archive.html#${encodeURIComponent(project)}/assets`}>查看项目素材</a></p>
                    : <Button disabled={!project || busy || loading} onClick={() => void run()}>{busy ? "正在保存…" : "保存"}</Button>
            ) : project && <>
                <div role="group" aria-label="素材类别" className="flex flex-wrap gap-2">
                    {Object.entries(categories).map(([key, label]) => <Button key={key} type="button" size="sm"
                        variant={key === category ? "default" : "outline"} aria-pressed={key === category}
                        disabled={busy} onClick={() => { if (key !== category) { setAssets([]); setCategory(key as Category); } }}>
                        {label}
                    </Button>)}
                </div>
                <input aria-label="搜索项目素材" placeholder="搜索项目素材" className="rounded border bg-background p-2"
                    value={search} onChange={event => setSearch(event.target.value)} />
                {!loading && !error && !matches.length && <p>没有匹配的素材。</p>}
                {busy && <p role="status">正在插入…</p>}
                <div className="grid max-h-[50vh] grid-cols-2 gap-2 overflow-auto sm:grid-cols-3">
                    {matches.map(asset => <button key={asset.id} type="button" className="grid gap-1 rounded border p-2 text-left hover:bg-muted"
                        disabled={busy || loading} onClick={() => void run(asset)}>
                        {asset.kind === "media" && asset.mime.startsWith("image/") && <img alt="" src={asset.url} loading="lazy" className="aspect-video w-full rounded object-contain" />}
                        {asset.kind === "media" && asset.mime.startsWith("video/") && <video src={asset.url} preload="none" className="aspect-video w-full rounded object-contain" />}
                        <span className="truncate" title={asset.title}>{asset.title}</span>
                    </button>)}
                </div>
            </>}
        </div>
    </CanvasDialog>;
}

export type { Output as ArchiveOutput };
