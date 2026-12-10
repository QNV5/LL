// Hidden workspaces stay connected so their running requests and editors survive tab changes.
export function showCanvasFrame(content, workspace, owner, ownerId) {
  const url = ownerId ? "/canvas?" + new URLSearchParams({ owner, ownerId }) : "";
  content.hidden = Boolean(url);
  workspace.hidden = !url;
  for (const frame of workspace.children) frame.hidden = frame.getAttribute("src") !== url;
  if (!url || [...workspace.children].some(frame => !frame.hidden)) return;

  const frame = document.createElement("iframe");
  frame.className = "workspace-canvas";
  frame.title = owner === "group" ? "项目组画布" : "项目画布";
  frame.src = url;
  workspace.append(frame);
}
