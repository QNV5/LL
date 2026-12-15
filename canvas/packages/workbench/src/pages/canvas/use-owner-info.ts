import { useEffect, useState } from "react";
import type { ArchiveOwner } from "@infinite-canvas/shared/canvas/schema/canvas";
import { ownerKey } from "@workbench/lib/canvas/archive-owner";

export function useOwnerInfo(owner?: ArchiveOwner) {
    const [info, setInfo] = useState<{key: string; name: string; archived: boolean}>();
    const key = ownerKey(owner);
    const kind = owner?.kind, id = owner?.id;
    useEffect(() => {
        if (!id) return;
        const controller = new AbortController();
        let busy = false;
        async function check() {
            if (busy) return;
            busy = true;
            try {
                const response = await fetch("/api/canvas-owner/" + kind + "/" + id, {signal: controller.signal, cache: "no-store"});
                const row = response.ok ? await response.json() : null;
                if (!controller.signal.aborted) setInfo({key, name: row?.name || "", archived: Boolean(row?.archived)});
            } catch {
                if (!controller.signal.aborted) setInfo({key, name: "", archived: true});
            } finally { busy = false; }
        }
        void check();
        const timer = window.setInterval(check, 4000);
        window.addEventListener("focus", check);
        return () => {
            clearInterval(timer);
            window.removeEventListener("focus", check);
            controller.abort();
        };
    }, [key, kind, id]);
    return info?.key === key ? info : undefined;
}
