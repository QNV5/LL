import { useEffect, useState } from "react";
import { Button } from "@infinite-canvas/plugin-sdk/ui/button";
import { CanvasDialog } from "./canvas-dialog";

type Project = { id: string; name: string; archived: boolean };
type Asset = { id: string; name: string; title: string; mime: string; url: string };
type Output = { title: string; name: string; kind: "image" | "video"; read: (signal: AbortSignal) => Promise<Blob> };
type Props = { close: () => void; signal?: AbortSignal } & (
    { output: Output; insert?: never } |
    { output?: never; insert: (file: File, signal: AbortSignal) => Promise<void> }
);

async function archiveFetch(path: string, options: RequestInit) {
    const response = await fetch(path, options);
    if (!response.ok) {
        const error = await response.json().catch(() => null);
        throw new Error(error?.message || error?.error || `档案库请求失败（${response.status}）`);
    }
    return response;
}

export function ArchiveProjectMedia({ close, insert, output, signal }: Props) {
    const [controller] = useState(() => new AbortController());
    const active = signal ? AbortSignal.any([signal, controller.signal]) : controller.signal;
    const [projects, setProjects] = useState<Project[]>([]);
    const [project, setProject] = useState("");
    const [assets, setAssets] = useState<Asset[]>([]);
    const [search, setSearch] = useState("");
    const [error, setError] = useState("");
    const [loading, setLoading] = useState(true);
    const [busy, setBusy] = useState(false);
    const [saved, setSaved] = useState(false);

    useEffect(() => {
        const request = new AbortController();
        const pending = signal ? AbortSignal.any([signal, request.signal]) : request.signal;
        void archiveFetch("/api/projects", { signal: pending })
            .then(response => response.json())
            .then((rows: Project[]) => {
                if (pending.aborted) return;
                const available = output ? rows.filter(row => !row.archived) : rows;
                setProjects(available);
                setProject(available[0]?.id || "");
            })
            .catch(err => { if (!pending.aborted) setError(err.message); })
            .finally(() => { if (!pending.aborted) setLoading(false); });
        return () => request.abort();
    }, [signal, output]);

    const path = `/api/projects/${encodeURIComponent(project)}/assets`;
    useEffect(() => {
        setAssets([]);
        if (output || !project) return;
        const request = new AbortController();
        const pending = signal ? AbortSignal.any([signal, request.signal]) : request.signal;
        setLoading(true);
        setError("");
        void archiveFetch(path, { signal: pending })
            .then(response => response.json())
            .then((rows: Asset[]) => {
                if (!pending.aborted) setAssets(rows.filter(row => /^(image|video|audio)\//.test(row.mime)));
            })
            .catch(err => { if (!pending.aborted) setError(err.message); })
            .finally(() => { if (!pending.aborted) setLoading(false); });
        return () => request.abort();
    }, [path, project, output, signal]);

    const dismiss = () => { controller.abort(); close(); };
    async function run(asset?: Asset) {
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
                const blob = await (await archiveFetch(asset.url, { signal: active })).blob();
                await insert(new File([blob], asset.name, { type: asset.mime }), active);
                dismiss();
            }
        } catch (err) {
            if (!active.aborted) setError(err instanceof Error ? err.message : "操作失败");
        } finally {
            if (!active.aborted) setBusy(false);
        }
    }

    const matches = assets.filter(asset => `${asset.title} ${asset.name}`.toLowerCase().includes(search.trim().toLowerCase()));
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
                saved ? <p role="status">已保存。<a className="underline" href={`/archive.html#${encodeURIComponent(project)}/assets`}>查看项目素材</a></p>
                    : <Button disabled={!project || busy || loading} onClick={() => void run()}>{busy ? "正在保存…" : "保存"}</Button>
            ) : project && <>
                <input aria-label="搜索项目素材" placeholder="搜索项目素材" className="rounded border bg-background p-2"
                    value={search} onChange={event => setSearch(event.target.value)} />
                {!loading && !error && !matches.length && <p>没有匹配的素材。</p>}
                {busy && <p role="status">正在插入…</p>}
                <div className="grid max-h-[50vh] grid-cols-2 gap-2 overflow-auto sm:grid-cols-3">
                    {matches.map(asset => <button key={asset.id} type="button" className="grid gap-1 rounded border p-2 text-left hover:bg-muted"
                        disabled={busy || loading} onClick={() => void run(asset)}>
                        {asset.mime.startsWith("image/") && <img alt="" src={asset.url} loading="lazy" className="aspect-video w-full rounded object-contain" />}
                        {asset.mime.startsWith("video/") && <video src={asset.url} preload="none" className="aspect-video w-full rounded object-contain" />}
                        <span className="truncate" title={asset.title}>{asset.title}</span>
                    </button>)}
                </div>
            </>}
        </div>
    </CanvasDialog>;
}

export type { Output as ArchiveOutput };
