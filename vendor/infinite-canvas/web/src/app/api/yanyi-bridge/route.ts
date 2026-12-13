import { readFile } from "node:fs/promises";
import type { NextRequest } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const MANAGED_KEY = "yanyi-managed";

function isLocalRequest(request: NextRequest) {
    const host = (request.headers.get("host") || "").split(":")[0].toLowerCase();
    const forwarded = (request.headers.get("x-forwarded-for") || "").split(",")[0].trim();
    const ip = forwarded || host;
    return host === "127.0.0.1" || host === "localhost" || ip === "127.0.0.1" || ip === "::1" || ip === "localhost";
}

function proxyBase(id: string, realBase: string) {
    const token = String(id || "vendor").replace(/[^a-zA-Z0-9_-]/g, "") || "vendor";
    const trimmed = String(realBase || "").replace(/\/+$/, "");
    const suffix = /\/v1$/i.test(trimmed) ? "/v1" : "";
    return `/api/yanyi-vendor/${token}${suffix}`;
}

function publicize(data: Record<string, unknown>) {
    const providers = Array.isArray(data.providers) ? data.providers : [];
    const provider = String(data.provider || "");
    const realBase = String(data.baseUrl || "");
    const hasKey = Boolean(String(data.apiKey || "").trim()) || providers.some((item) => item && typeof item === "object" && String((item as { apiKey?: string }).apiKey || "").trim());
    return {
        ok: true,
        provider,
        baseUrl: realBase ? proxyBase(provider || "primary", realBase) : "",
        apiKey: hasKey ? MANAGED_KEY : "",
        hasApiKey: hasKey,
        imageModel: String(data.imageModel || ""),
        videoModel: String(data.videoModel || ""),
        textModel: String(data.textModel || ""),
        models: Array.isArray(data.models) ? data.models : [],
        imageModels: Array.isArray(data.imageModels) ? data.imageModels : [],
        videoModels: Array.isArray(data.videoModels) ? data.videoModels : [],
        textModels: Array.isArray(data.textModels) ? data.textModels : [],
        providers: providers.map((raw) => {
            const item = raw && typeof raw === "object" ? (raw as Record<string, unknown>) : {};
            const id = String(item.id || item.protocol || "vendor");
            const baseUrl = String(item.baseUrl || "");
            const itemHasKey = Boolean(String(item.apiKey || "").trim());
            return {
                ...item,
                id,
                apiKey: itemHasKey ? MANAGED_KEY : "",
                baseUrl: baseUrl ? proxyBase(id, baseUrl) : "",
            };
        }),
        confirmed: Boolean(data.confirmed),
        catalog: Array.isArray(data.catalog) ? data.catalog : [],
        catalog_version: String(data.catalog_version || ""),
        pricing_version: String(data.pricing_version || ""),
        theme: data.theme === "dark" ? "dark" : "light",
    };
}

export async function GET(request: NextRequest) {
    if (!isLocalRequest(request)) {
        return Response.json({ ok: false }, { status: 403 });
    }
    const file = process.env.YANYI_BRIDGE_FILE || "";
    if (!file) {
        return Response.json({ ok: false });
    }
    try {
        const raw = await readFile(file, "utf8");
        const data = JSON.parse(raw) as Record<string, unknown>;
        return Response.json(publicize(data));
    } catch {
        return Response.json({ ok: false });
    }
}
