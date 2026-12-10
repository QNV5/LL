import { useLayoutEffect, useState } from "react";
import { PluginPageView } from "@infinite-canvas/workbench/components/plugins/plugin-contributions";
import { createBrowserRouter, matchPath, Route, Routes, useLocation } from "react-router-dom";

import UserLayout from "@infinite-canvas/workbench/layouts/user-layout";
import AssetsPage from "@infinite-canvas/workbench/pages/assets";
import CanvasPage from "@infinite-canvas/workbench/pages/canvas";
import CanvasProjectPage from "@infinite-canvas/workbench/pages/canvas/project";
import CreatePage from "@infinite-canvas/workbench/pages/create";
import CreateHistoryPage from "@infinite-canvas/workbench/pages/create/history";
import NotFound from "@infinite-canvas/workbench/pages/not-found";
import PromptsPage from "@infinite-canvas/workbench/pages/prompts";

function WorkspaceRoutes() {
    const location = useLocation();
    const isEditor = Boolean(matchPath("/canvas/:id", location.pathname));
    const isCreate = Boolean(matchPath("/create", location.pathname));
    const [editorLocation, setEditorLocation] = useState<typeof location>();
    const [createLocation, setCreateLocation] = useState<typeof location>();

    useLayoutEffect(() => {
        if (isEditor) setEditorLocation(location);
        if (isCreate) setCreateLocation(location);
    }, [isEditor, isCreate, location]);

    // Keep the active editor and creation session mounted behind other tools.
    // Their router location stays tied to the work that started their requests.
    return <>
        {(isEditor || editorLocation) && <div hidden={!isEditor} className="h-full">
            <Routes location={isEditor ? location : editorLocation}>
                <Route path="/canvas/:id" element={<CanvasProjectPage />} />
            </Routes>
        </div>}
        {(isCreate || createLocation) && <div hidden={!isCreate} className="h-full">
            <Routes location={isCreate ? location : createLocation}>
                <Route path="/create" element={<CreatePage active={isCreate} />} />
            </Routes>
        </div>}
        {!isEditor && !isCreate && <Routes>
            <Route path="/extensions/:pageId" element={<PluginPageView />} />
            <Route path="/create/history" element={<CreateHistoryPage />} />
            <Route path="/assets" element={<AssetsPage />} />
            <Route path="/prompts" element={<PromptsPage />} />
            <Route path="/canvas" element={<CanvasPage />} />
            <Route path="*" element={<NotFound />} />
        </Routes>}
    </>;
}

export const router = createBrowserRouter([
    { path: "/*", element: <UserLayout><WorkspaceRoutes /></UserLayout> },
]);
