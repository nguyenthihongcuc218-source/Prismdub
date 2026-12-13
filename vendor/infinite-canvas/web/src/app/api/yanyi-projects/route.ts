import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import type { NextRequest } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

function isLocalRequest(request: NextRequest) {
    const host = (request.headers.get("host") || "").split(":")[0].toLowerCase();
    const forwarded = (request.headers.get("x-forwarded-for") || "").split(",")[0].trim();
    const ip = forwarded || host;
    return host === "127.0.0.1" || host === "localhost" || ip === "127.0.0.1" || ip === "::1" || ip === "localhost";
}

function projectsFile() {
    const file = process.env.YANYI_BRIDGE_FILE || "";
    if (!file) return "";
    return path.join(path.dirname(file), "canvas-projects.json");
}

export async function GET(request: NextRequest) {
    if (!isLocalRequest(request)) {
        return Response.json({ ok: false }, { status: 403 });
    }
    const file = projectsFile();
    if (!file) return Response.json({ ok: false });
    try {
        const raw = await readFile(file, "utf8");
        const data = JSON.parse(raw) as { state?: { projects?: unknown[] }; version?: number };
        const projects = Array.isArray(data?.state?.projects) ? data.state.projects : [];
        return Response.json({ ok: true, state: { projects }, version: Number(data?.version) || 0 });
    } catch {
        return Response.json({ ok: true, state: { projects: [] }, version: 0 });
    }
}

export async function PUT(request: NextRequest) {
    if (!isLocalRequest(request)) {
        return Response.json({ ok: false }, { status: 403 });
    }
    const file = projectsFile();
    if (!file) return Response.json({ ok: false });
    try {
        const body = (await request.json()) as { state?: { projects?: unknown[] }; version?: number };
        const projects = Array.isArray(body?.state?.projects) ? body.state.projects : [];
        await mkdir(path.dirname(file), { recursive: true });
        await writeFile(
            file,
            JSON.stringify({ state: { projects }, version: Number(body?.version) || 0 }, null, 2),
            "utf8",
        );
        return Response.json({ ok: true });
    } catch {
        return Response.json({ ok: false }, { status: 500 });
    }
}
