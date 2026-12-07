import type { ScopeBinding } from "@infinite-canvas/plugin-sdk/runtime";
import { UserStatusActions } from "@workbench/components/layout/user-status-actions";

export function CanvasTopBar({ canvasScope, onArchivePicker }: { canvasScope: ScopeBinding; onArchivePicker: () => void }) {
    return <div className="pointer-events-none absolute left-0 right-0 top-0 z-50 flex h-16 items-center justify-between pl-1 pr-4">
        <div className="pointer-events-auto flex min-w-0 items-center gap-2">
            <UserStatusActions variant="canvas" region="canvas-leading" canvasScope={canvasScope} />
        </div>
        <div className="pointer-events-auto flex items-center gap-1.5">
            <button type="button" className="rounded-md border bg-background px-3 py-1.5 text-sm shadow-sm hover:bg-muted" onClick={onArchivePicker}>项目素材</button>
            <UserStatusActions variant="canvas" canvasScope={canvasScope} />
        </div>
    </div>;
}
