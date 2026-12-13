import type { StorageValue } from "zustand/middleware";

type CanvasPersistState = { projects: unknown[] };

export async function readYanyiProjects(): Promise<StorageValue<CanvasPersistState> | null> {
    try {
        const response = await fetch("/api/yanyi-projects", { cache: "no-store" });
        if (!response.ok) return null;
        const data = (await response.json()) as { ok?: boolean; state?: CanvasPersistState; version?: number };
        if (!data?.ok || !Array.isArray(data.state?.projects)) return null;
        return { state: { projects: data.state.projects }, version: Number(data.version) || 0 };
    } catch {
        return null;
    }
}

export async function writeYanyiProjects(value: StorageValue<CanvasPersistState>) {
    try {
        await fetch("/api/yanyi-projects", {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                state: { projects: value.state?.projects || [] },
                version: value.version || 0,
            }),
            keepalive: true,
        });
    } catch {
        // 砚译未接入时忽略。
    }
}
