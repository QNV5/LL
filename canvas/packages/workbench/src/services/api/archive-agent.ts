import { scopedEndpoint } from "./archive-worldview";
import type { RunPluginArgs } from "./model-plugin";
import { runTextAgent } from "./text-agent";

const endpoint = "/api/canvas-agent";
type ArchiveAgentModel = { model: string; configured: boolean; format: "chat" | "responses" };

export async function getArchiveAgentModel(signal?: AbortSignal): Promise<ArchiveAgentModel> {
    const response = await fetch(endpoint, { signal });
    if (!response.ok) throw new Error("ARCHIVE_AGENT_CONFIG_FAILED");
    return response.json();
}

export async function runArchiveAgent(model: ArchiveAgentModel, args: Omit<RunPluginArgs, "config" | "script" | "capability">) {
    if (!model.configured) throw new Error("ARCHIVE_AGENT_UNCONFIGURED");
    const url = scopedEndpoint(endpoint);
    return runTextAgent(model.format === "chat" ? "chat-completions" : "responses", {
        ...args,
        capability: "text",
        script: "",
        config: {
            model: model.model,
            baseUrl: location.origin,
            apiKey: "managed-by-archive",
            reasoningEffort: "auto",
            systemPrompt: "",
        },
    }, {}, (_url, init) => fetch(url, {
        method: "POST",
        body: init?.body,
        signal: init?.signal ?? args.signal,
        headers: { "Content-Type": "application/json", "X-Archive-Agent-Format": model.format },
    }));
}
