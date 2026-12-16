import { useEffect, useState } from "react";
import type { CanvasProject } from "@workbench/stores/canvas/use-canvas-store";

function Media({kind, storageKey}: {kind: string; storageKey: string}) {
    const [url, setUrl] = useState("");
    useEffect(() => {
        const controller = new AbortController();
        let src = "";
        void fetch("/api/canvas-storage/" + (kind === "image" ? "images/" : "media/") + encodeURIComponent(storageKey), {signal: controller.signal})
            .then(response => response.ok ? response.blob() : null)
            .then(blob => { if (blob && !controller.signal.aborted) setUrl(src = URL.createObjectURL(blob)); })
            .catch(() => {});
        return () => { controller.abort(); if (src) URL.revokeObjectURL(src); };
    }, [kind, storageKey]);
    if (!url) return <small>未加载媒体</small>;
    if (kind === "image") return <img alt="" src={url} className="max-h-full max-w-full object-contain" />;
    return kind === "audio" ? <audio controls src={url} /> : <video controls src={url} className="max-h-full max-w-full" />;
}

// Never mount an editing session or resume pending generation for an archived owner.
export function ArchivedCanvas({project, back}: {project: CanvasProject; back: () => void}) {
    const [zoom, setZoom] = useState(1);
    const {nodes, connections} = project;
    const x = Math.min(0, ...nodes.map(n => n.position.x)) - 24;
    const y = Math.min(0, ...nodes.map(n => n.position.y)) - 24;
    const width = Math.max(1, ...nodes.map(n => n.position.x + n.width)) - x + 24;
    const height = Math.max(1, ...nodes.map(n => n.position.y + n.height)) - y + 24;
    const byId = new Map(nodes.map(n => [n.id, n]));
    return <main className="flex h-full flex-col bg-background text-foreground">
        <header className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b p-3">
            <button className="shrink-0" onClick={back}>返回画布列表</button>
            <strong className="min-w-0 flex-1 basis-48 break-words">{project.title} · 已归档，只读</strong>
            <div className="ml-auto flex items-center gap-2">
                <button className="rounded-md border px-3 py-1" onClick={() => setZoom(Math.max(0.1,zoom/1.25))}>缩小</button>
                <output className="min-w-12 text-center tabular-nums">{Math.round(zoom*100)}%</output>
                <button className="rounded-md border px-3 py-1" onClick={() => setZoom(Math.min(3,zoom*1.25))}>放大</button>
            </div>
        </header>
        <div className="flex-1 overflow-auto">
            <div className="relative" style={{width,height,zoom}}>
                <svg width={width} height={height} className="absolute">
                    {connections.map(c => {
                        const a = byId.get(c.fromNodeId), b = byId.get(c.toNodeId);
                        return a && b && <line key={c.id} stroke="currentColor" x1={a.position.x-x+a.width/2} x2={b.position.x-x+b.width/2} y1={a.position.y-y+a.height/2} y2={b.position.y-y+b.height/2} />;
                    })}
                </svg>
                {nodes.map(n => {
                    const m = n.metadata;
                    return <article key={n.id} className={"absolute overflow-auto rounded-xl border p-3 " + (n.type === "group" ? "pointer-events-none" : "bg-background")}
                        style={{left:n.position.x-x,top:n.position.y-y,width:n.width,height:n.height}}>
                        <strong>{n.title}</strong>
                        {m?.storageKey && <Media kind={m.mediaKind || n.type} storageKey={m.storageKey} />}
                        {m?.images?.map(i => i.storageKey && <Media key={i.id} kind="image" storageKey={i.storageKey} />)}
                        <p className="whitespace-pre-wrap">{m?.texts?.map(t => t.content).join("\n") || (!m?.storageKey && m?.content) || m?.prompt}</p>
                    </article>;
                })}
            </div>
        </div>
    </main>;
}
