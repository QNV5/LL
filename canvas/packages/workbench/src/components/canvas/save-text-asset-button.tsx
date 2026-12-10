import { useState } from "react";
import { FolderPlus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@infinite-canvas/plugin-sdk/ui/button";
import { saveTextAsset } from "@workbench/stores/use-asset-store";

export function SaveTextAssetButton({ content, resultId }: { content: string; resultId: string }) {
    const [saving, setSaving] = useState(false);
    async function save() {
        setSaving(true);
        try {
            await saveTextAsset(content.trim().split("\n")[0].slice(0, 48), content, "对话", resultId);
            toast.success("已加入素材库");
        } catch {
            toast.error("文本暂时无法保存，请重试。");
        } finally {
            setSaving(false);
        }
    }
    return <Button type="button" variant="outline" size="xs" disabled={saving} onClick={() => void save()}>
        <FolderPlus className="size-3.5" />加入素材库
    </Button>;
}
