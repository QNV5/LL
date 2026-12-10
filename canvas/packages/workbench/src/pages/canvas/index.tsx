import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Button } from "@infinite-canvas/plugin-sdk/ui/button";
import { Download, FileUp, LoaderCircle, Plus } from "lucide-react";
import { toast } from "sonner";

import { ArchivePublishError, importProjectArchive } from "@workbench/lib/canvas/work-archive";
import { CanvasDeleteProjectsDialog } from "@workbench/components/canvas/canvas-delete-projects-dialog";
import { CanvasProjectCard } from "@workbench/components/canvas/canvas-project-card";
import { useCanvasStore } from "@workbench/stores/canvas/use-canvas-store";
import { useCanvasUiStore } from "@workbench/stores/canvas/use-canvas-ui-store";
import { useProjectExport } from "@workbench/hooks/use-project-export";
import { useCanvasProjectActions } from "@workbench/hooks/use-canvas-project-actions";
import { workbenchMessageOptions } from "@workbench/components/ui/sonner";
import { ownerKey, readArchiveOwner } from "@workbench/lib/canvas/archive-owner";
import "./canvas-library.css";

export default function CanvasPage() {
    const exportProjects = useProjectExport();

    const [searchParams] = useSearchParams();
    const { scope, createProject, creating } = useCanvasProjectActions(`canvas-library:${searchParams.toString()}`);
    const inputRef = useRef<HTMLInputElement>(null);
    const hydrated = useCanvasStore((state) => state.hydrated);
    const archiveOwner = useMemo(() => readArchiveOwner(searchParams), [searchParams]);
    const invalidOwner = !archiveOwner && (searchParams.has("owner") || searchParams.has("ownerId"));
    const allProjects = useCanvasStore((state) => state.projects);
    const projects = useMemo(() => allProjects.filter(project => ownerKey(project.archiveOwner) === ownerKey(archiveOwner)), [allProjects, archiveOwner]);
    const visibleIds = useCanvasUiStore((state) => state.selectedProjectIds);
    const selectedIds = visibleIds.filter(id => projects.some(project => project.id === id));
    const legacy = searchParams.get("legacy") === "1";
    const [ownerInfo, setOwnerInfo] = useState<{ key: string; name: string }>();
    useEffect(() => {
        if (!archiveOwner) return;
        const controller = new AbortController();
        const path = archiveOwner.kind === "project" ? "/api/projects" : "/api/groups";
        const key = ownerKey(archiveOwner);
        void fetch(path, { signal: controller.signal })
            .then(async response => response.ok ? await response.json() as { id: string; name: string }[] : [])
            .then(rows => { if (!controller.signal.aborted) setOwnerInfo({ key, name: rows.find(row => row.id === archiveOwner.id)?.name || "" }); })
            .catch(() => { if (!controller.signal.aborted) setOwnerInfo({ key, name: "" }); });
        return () => controller.abort();
    }, [archiveOwner]);
    const ownerLoading = Boolean(archiveOwner && ownerInfo?.key !== ownerKey(archiveOwner));
    const ownerUnavailable = invalidOwner || Boolean(archiveOwner && !ownerLoading && !ownerInfo?.name);
    const setDeleteIds = useCanvasUiStore((state) => state.setDeleteProjectIds);

    const createCanvas = async () => {
        if (!archiveOwner || !scope || scope.signal.aborted || ownerLoading || ownerUnavailable) return;
        const titles = new Set(projects.map(project => project.title));
        let number = projects.length + 1;
        while (titles.has(`画布 ${number}`)) number += 1;
        const id = await createProject(`画布 ${number}`, archiveOwner);
        if (id && !scope.signal.aborted) toast.success("已新建画布", workbenchMessageOptions.success);
    };
    const importCanvas = async (file?: File) => {
        if (!archiveOwner || !file || !scope || scope.signal.aborted) return;
        try {
            const ids = await importProjectArchive(file, scope.signal, archiveOwner);
            if (!scope.signal.aborted) toast.success(`已导入 ${ids.length} 个画布`, workbenchMessageOptions.success);
        } catch (error) {
            if (!scope.signal.aborted) toast.error(error instanceof ArchivePublishError ? error.message : "导入失败，请选择包含完整文件的画布作品包。", workbenchMessageOptions.error);
        } finally {
            if (inputRef.current) inputRef.current.value = "";
        }
    };

    if (!archiveOwner && !invalidOwner && !legacy) return <main className="p-6">
        <a className="underline" href="/projects.html" target="_top">选择项目</a>
    </main>;

    if (ownerLoading || ownerUnavailable) return <main className="p-6" role="status">
        {ownerLoading ? "正在读取归属…" : <>找不到该项目或项目组。 <a className="underline" href="/projects.html">返回项目</a></>}
    </main>;

    return (
        <main className="canvas-library generation-workspace-controls h-full overflow-auto bg-background text-stone-950 dark:text-stone-100">
            <div className="mx-auto flex w-full max-w-6xl flex-col gap-5 p-4 sm:p-6">
                <header className="flex flex-wrap items-center justify-between gap-3 border-b border-stone-200 pb-4 dark:border-stone-800">
                    <div>
                        <h1 className="text-xl font-semibold">{archiveOwner ? "画布" : "旧画布"}</h1>
                        {archiveOwner && <p className="mt-1 text-sm text-muted-foreground">{ownerInfo?.name}</p>}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                        {selectedIds.length ? (
                            <>
                                <Button variant="outline" disabled={!hydrated} onClick={() => void exportProjects(projects.filter((project) => selectedIds.includes(project.id)), `画布-${selectedIds.length}`)}>
                                    <Download className="size-4" />下载选中
                                </Button>
                                <Button variant="outline" disabled={!hydrated} onClick={() => setDeleteIds(selectedIds)}>
                                    删除选中
                                </Button>
                            </>
                        ) : null}
                        {projects.length ? (
                            <Button variant="outline" disabled={!hydrated} onClick={() => setDeleteIds(projects.map((project) => project.id))}>
                                删除全部
                            </Button>
                        ) : null}
                        {archiveOwner && <>
                        <Button variant="outline" disabled={!hydrated} onClick={() => inputRef.current?.click()}>
                            <FileUp className="size-4" />导入画布
                        </Button>
                        <Button disabled={!hydrated || creating} aria-busy={creating} onClick={createCanvas}>
                            {creating ? <LoaderCircle className="size-4 animate-spin" /> : <Plus className="size-4" />}新建画布
                        </Button>
                        </>}
                    </div>
                </header>

                {!hydrated ? (
                    <section className="flex min-h-[360px] items-center justify-center border-y border-stone-200 text-sm text-stone-500 dark:border-stone-800">正在加载画布...</section>
                ) : projects.length ? (
                    <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
                        {projects.map((project) => (
                            <CanvasProjectCard key={project.id} project={project} />
                        ))}
                    </div>
                ) : (
                    <p className="rounded-lg border border-dashed p-8 text-center text-sm text-muted-foreground">还没有画布</p>
                )}
            </div>

            <input ref={inputRef} type="file" accept="application/zip,.zip" className="hidden" onChange={(event) => void importCanvas(event.target.files?.[0])} />
            <CanvasDeleteProjectsDialog />
        </main>
    );
}
