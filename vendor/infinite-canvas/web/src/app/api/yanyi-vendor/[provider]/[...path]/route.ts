import { readFile } from "node:fs/promises";
import type { NextRequest } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const maxDuration = 300;

type RouteContext = {
    params: Promise<{ provider: string; path?: string[] }>;
};

type ProviderRow = {
    id?: string;
    protocol?: string;
    baseUrl?: string;
    apiKey?: string;
};

function isLocalRequest(request: NextRequest) {
    const host = (request.headers.get("host") || "").split(":")[0].toLowerCase();
    return host === "127.0.0.1" || host === "localhost";
}

function joinVendor(realBase: string, restPath: string) {
    const base = String(realBase || "").trim();
    if (!base) throw new Error("missing vendor base");
    const real = new URL(base.includes("://") ? base : `https://${base}`);
    const rest = String(restPath || "").replace(/^\/+/, "");
    const realParts = real.pathname.replace(/\/+$/, "").split("/").filter(Boolean);
    const restParts = rest.split("/").filter(Boolean);
    const prefix = realParts.join("/").toLowerCase();
    const head = restParts.slice(0, realParts.length).join("/").toLowerCase();
    if (realParts.length && prefix && head === prefix) {
        real.pathname = `/${restParts.join("/")}`;
    } else {
        real.pathname = `/${[...realParts, ...restParts].join("/")}`;
    }
    return real.toString();
}

async function loadProvider(id: string) {
    const file = process.env.YANYI_BRIDGE_FILE || "";
    if (!file) return null;
    const data = JSON.parse(await readFile(file, "utf8")) as Record<string, unknown>;
    const providers = Array.isArray(data.providers) ? (data.providers as ProviderRow[]) : [];
    const token = String(id || "").toLowerCase();
    const row = providers.find((item) => String(item.id || "").toLowerCase() === token)
        || providers.find((item) => String(item.protocol || "").toLowerCase() === token)
        || (token === "primary" || token === String(data.provider || "").toLowerCase()
            ? { id: token, baseUrl: String(data.baseUrl || ""), apiKey: String(data.apiKey || "") }
            : null);
    if (!row) {
        return {
            baseUrl: String(data.baseUrl || ""),
            apiKey: String(data.apiKey || ""),
        };
    }
    return {
        baseUrl: String(row.baseUrl || data.baseUrl || ""),
        apiKey: String(row.apiKey || data.apiKey || ""),
    };
}

async function proxy(request: NextRequest, context: RouteContext) {
    if (!isLocalRequest(request)) {
        return Response.json({ error: "forbidden" }, { status: 403 });
    }
    const { provider, path } = await context.params;
    const creds = await loadProvider(provider);
    if (!creds?.baseUrl || !creds.apiKey) {
        return Response.json({ error: "vendor not configured" }, { status: 502 });
    }
    const rest = (path || []).map(encodeURIComponent).join("/");
    let target = joinVendor(creds.baseUrl, rest);
    if (request.nextUrl.search) target += request.nextUrl.search;
    const headers = new Headers(request.headers);
    headers.delete("host");
    headers.delete("content-length");
    headers.delete("connection");
    headers.set("Authorization", `Bearer ${creds.apiKey}`);
    if (headers.has("x-goog-api-key")) headers.set("x-goog-api-key", creds.apiKey);
    const hasBody = request.method !== "GET" && request.method !== "HEAD";
    try {
        const response = await fetch(target, {
            method: request.method,
            headers,
            body: hasBody ? request.body : undefined,
            duplex: hasBody ? "half" : undefined,
            redirect: "manual",
        } as RequestInit & { duplex?: "half" });
        const out = new Headers(response.headers);
        out.delete("content-length");
        out.delete("content-encoding");
        out.delete("transfer-encoding");
        return new Response(response.body, {
            status: response.status,
            statusText: response.statusText,
            headers: out,
        });
    } catch (error) {
        console.error("yanyi vendor proxy failed", target, error);
        return Response.json({ error: "上游连接失败" }, { status: 502 });
    }
}

export const GET = proxy;
export const HEAD = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;
export const OPTIONS = proxy;
