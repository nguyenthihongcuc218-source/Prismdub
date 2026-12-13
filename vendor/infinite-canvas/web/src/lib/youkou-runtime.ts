import { nanoid } from "nanoid";

import { isYoukouBaseUrl, YOUKOU_DEFAULT_BASE_URL } from "@/lib/youkou-host";
import { localChannelForActiveModel, type AiConfig, type LocalModelChannel } from "@/stores/use-config-store";

export const YOUKOU_CATALOG_KEY = "yanyi-youkou-catalog";
export const MAX_PROMPT_CHARS = 5_000_000;
const UNSYNC = "未同步";

export type YoukouModelRow = {
    id: string;
    display_name?: string;
    vendor_name?: string;
    endpoints?: string[];
    kinds?: string[];
    kind?: string;
    task_path?: string;
    available?: boolean;
    unavailable_reason?: string;
    ratio_values?: string[];
    resolution_values?: string[];
    size_values?: string[];
    duration_values?: string[];
    n_values?: string[];
    max_images?: string;
    max_videos?: string;
    max_audios?: string;
    parameters?: Record<string, unknown>;
    capabilities?: unknown;
};

export type YanyiProviderBridge = {
    id?: string;
    protocol?: string;
    name?: string;
    baseUrl?: string;
    apiKey?: string;
    imageModel?: string;
    videoModel?: string;
    textModel?: string;
    models?: string[];
    imageModels?: string[];
    videoModels?: string[];
    textModels?: string[];
    confirmed?: boolean;
    catalog?: YoukouModelRow[];
};

export type YoukouBridge = {
    ok?: boolean;
    provider?: string;
    baseUrl?: string;
    apiKey?: string;
    imageModel?: string;
    videoModel?: string;
    textModel?: string;
    models?: string[];
    imageModels?: string[];
    videoModels?: string[];
    textModels?: string[];
    confirmed?: boolean;
    catalog?: YoukouModelRow[];
    catalog_version?: string;
    pricing_version?: string;
    theme?: "light" | "dark";
    providers?: YanyiProviderBridge[];
};

type YoukouTaskResult = {
    payload: Record<string, unknown>;
    urls: string[];
    taskId: string;
    requestId: string;
};

function catalogStore(): YoukouModelRow[] {
    try {
        const raw = sessionStorage.getItem(YOUKOU_CATALOG_KEY);
        if (!raw) return [];
        const parsed = JSON.parse(raw) as YoukouModelRow[];
        return Array.isArray(parsed) ? parsed : [];
    } catch {
        return [];
    }
}

export function saveYoukouCatalog(rows: YoukouModelRow[]) {
    sessionStorage.setItem(YOUKOU_CATALOG_KEY, JSON.stringify(rows || []));
}

export function isYoukouConfig(config: AiConfig) {
    const channel = localChannelForActiveModel(config);
    if (channel) return channel.protocol === "youkou" || isYoukouBaseUrl(channel.baseUrl || "");
    const channels = config.localChannels || [];
    if (channels.some((item) => item.protocol === "apimart" || /apimart\.ai/i.test(item.baseUrl || ""))) return false;
    return isYoukouBaseUrl(config.baseUrl || "");
}

export function youkouModel(config: AiConfig, modelId = ""): YoukouModelRow {
    const token = (modelId || config.model || config.imageModel || config.videoModel || "").trim();
    if (!token) throw new Error("请先在画布设置里从目录确认模型");
    const row = catalogStore().find((item) => item.id === token);
    if (!row) throw new Error("当前目录没有这个模型");
    if (!row.available) throw new Error(row.unavailable_reason || "该模型不可用");
    return row;
}

export function assertYoukouPrompt(prompt: string) {
    const text = String(prompt || "");
    if (text.length > MAX_PROMPT_CHARS) throw new Error(`提示词超过 ${MAX_PROMPT_CHARS} 个字符，已拦截`);
    return text;
}

function endpointPath(row: YoukouModelRow, ...needles: string[]) {
    const endpoints = (row.endpoints || []).map((item) => String(item || ""));
    const blob = endpoints.join(" ").toLowerCase();
    for (const needle of needles) {
        if (!blob.includes(needle.toLowerCase())) continue;
        const match = endpoints.find((item) => item.toLowerCase().includes(needle.toLowerCase())) || needle;
        const path = match.startsWith("/") ? match : `/${match}`;
        return path.replace(/^\/v1(?=\/)/, "");
    }
    throw new Error("该模型目录未声明此 endpoint，已拦截");
}

function allowedOrThrow(value: string, allowed: string[] | undefined, label: string) {
    const list = (allowed || []).map((item) => String(item));
    if (!list.length) throw new Error(`${label}未同步，已停止提交`);
    const text = String(value || "").trim();
    if (text && list.includes(text)) return text;
    if (!text && list.length === 1) return list[0];
    if (text) throw new Error(`${label}不在目录允许范围：${text}。允许：${list.join(" / ")}`);
    throw new Error(`请选择目录中的${label}。允许：${list.join(" / ")}`);
}

function limitOrThrow(label: string, count: number, raw?: string) {
    const text = String(raw || "").trim();
    if (!text || text === UNSYNC) {
        if (count > 0) throw new Error(`${label}上限未同步，已停止提交`);
        return;
    }
    const limit = Number(text);
    if (!Number.isFinite(limit)) throw new Error(`${label}上限未同步，已停止提交`);
    if (count > limit) throw new Error(`${label}数量超过目录上限 ${limit}`);
}

function youkouHeaders(config: AiConfig, extra?: Record<string, string>) {
    const channel = localChannelForActiveModel(config);
    const apiKey = (channel?.apiKey || config.apiKey || "").trim();
    if (!apiKey) throw new Error("请先在画布设置里填密钥");
    return {
        Authorization: `Bearer ${apiKey}`,
        ...extra,
    };
}

function youkouUrl(config: AiConfig, path: string) {
    const channel = localChannelForActiveModel(config);
    const base = (channel?.baseUrl || config.baseUrl || YOUKOU_DEFAULT_BASE_URL).replace(/\/+$/, "");
    let next = path.startsWith("/") ? path : `/${path}`;
    if (next.startsWith("/v1/") && base.endsWith("/v1")) next = next.slice(3);
    return `${base}${next}`;
}

function readError(payload: unknown, fallback: string) {
    if (!payload || typeof payload !== "object") return fallback;
    const row = payload as Record<string, unknown>;
    const err = row.error;
    if (err && typeof err === "object") {
        const message = (err as Record<string, unknown>).message;
        if (typeof message === "string" && message.trim()) return message;
    }
    for (const key of ["message", "msg", "error"]) {
        const value = row[key];
        if (typeof value === "string" && value.trim()) return value;
    }
    return fallback;
}

function requestId(payload: unknown) {
    if (!payload || typeof payload !== "object") return "";
    const row = payload as Record<string, unknown>;
    for (const key of ["request_id", "requestId"]) {
        if (typeof row[key] === "string" && row[key]) return String(row[key]);
    }
    const err = row.error;
    if (err && typeof err === "object" && typeof (err as Record<string, unknown>).request_id === "string") {
        return String((err as Record<string, unknown>).request_id);
    }
    return "";
}

function taskId(payload: unknown): string {
    if (!payload || typeof payload !== "object") return "";
    const row = payload as Record<string, unknown>;
    for (const key of ["task_id", "id"]) {
        if (typeof row[key] === "string" && String(row[key]).trim()) return String(row[key]).trim();
    }
    const data = row.data;
    if (data && typeof data === "object" && !Array.isArray(data)) {
        const nested = data as Record<string, unknown>;
        for (const key of ["task_id", "id"]) {
            if (typeof nested[key] === "string" && String(nested[key]).trim()) return String(nested[key]).trim();
        }
    }
    return "";
}

function collectUrls(value: unknown, depth = 0): string[] {
    if (depth > 8 || value == null) return [];
    if (typeof value === "string" && /^https?:\/\//i.test(value)) return [value];
    if (Array.isArray(value)) return value.flatMap((item) => collectUrls(item, depth + 1));
    if (typeof value !== "object") return [];
    const row = value as Record<string, unknown>;
    const urls: string[] = [];
    for (const key of ["result_url", "url", "image_url", "video_url"]) {
        if (typeof row[key] === "string" && /^https?:\/\//i.test(row[key])) urls.push(String(row[key]));
    }
    for (const key of ["data", "result", "results", "output", "images", "videos"]) {
        if (key in row) urls.push(...collectUrls(row[key], depth + 1));
    }
    return [...new Set(urls)];
}

function idempotencyKey(body: unknown) {
    const signature = JSON.stringify(body);
    const storeKey = `youkou-idem:${signature.length}:${simpleHash(signature)}`;
    const existing = sessionStorage.getItem(storeKey);
    if (existing) return existing;
    const key = crypto.randomUUID();
    sessionStorage.setItem(storeKey, key);
    return key;
}

function simpleHash(value: string) {
    let hash = 0;
    for (let index = 0; index < value.length; index += 1) hash = (hash * 31 + value.charCodeAt(index)) | 0;
    return String(hash);
}

async function readPayload(response: Response) {
    const text = await response.text();
    if (!text) return {};
    try {
        return JSON.parse(text) as Record<string, unknown>;
    } catch {
        return { message: text.slice(0, 500) };
    }
}

async function youkouRequest(config: AiConfig, path: string, init: RequestInit = {}) {
    const response = await fetch(youkouUrl(config, path), init);
    const payload = await readPayload(response);
    if (response.status === 501) throw new Error(readError(payload, "该 OpenAI 资源未实现（501）"));
    if (response.status === 401 || response.status === 403) throw new Error(readError(payload, `鉴权失败（${response.status}）`));
    if (!response.ok) {
        const err = payload.error && typeof payload.error === "object" ? payload.error as Record<string, unknown> : {};
        if (!err.retryable) throw new Error(readError(payload, `上游请求失败（${response.status}）`));
        throw new Error(readError(payload, `上游请求失败（${response.status}）`));
    }
    return payload;
}

async function blobFromReference(reference: { dataUrl?: string; url?: string; type?: string; name?: string }) {
    const source = reference.dataUrl || reference.url || "";
    if (!source) throw new Error("参考素材为空");
    if (/^https?:\/\//i.test(source) && !source.startsWith("blob:")) return source;
    const response = await fetch(source);
    if (!response.ok) throw new Error(`参考素材读取失败：${response.status}`);
    return new File([await response.blob()], reference.name || "reference", { type: reference.type || response.headers.get("content-type") || "application/octet-stream" });
}

async function uploadYoukouFile(config: AiConfig, file: File) {
    const body = new FormData();
    body.append("file", file);
    const payload = await youkouRequest(config, "/media/uploads", {
        method: "POST",
        headers: youkouHeaders(config),
        body,
    });
    const url = String(payload.url || (payload.data && typeof payload.data === "object" ? (payload.data as Record<string, unknown>).url : "") || "");
    if (!url) throw new Error("上传未返回 url");
    return url;
}

async function resolveMedia(config: AiConfig, items: Array<{ dataUrl?: string; url?: string; type?: string; name?: string }>) {
    const urls: string[] = [];
    for (const item of items) {
        const resolved = await blobFromReference(item);
        urls.push(typeof resolved === "string" ? resolved : await uploadYoukouFile(config, resolved));
    }
    return urls;
}

async function pollYoukouTask(config: AiConfig, row: YoukouModelRow, id: string) {
    let template = String(row.task_path || "");
    if (!template || template === UNSYNC) {
        if ((row.kinds || []).includes("video") || row.kind === "video") template = "/videos/{task_id}";
        else if ((row.kinds || []).includes("image") || row.kind === "image") template = "/images/{task_id}";
        else throw new Error("目录未提供可轮询的 task_path");
    }
    const path = template.replace("{task_id}", id).replace("{id}", id);
    for (;;) {
        const payload = await youkouRequest(config, path.replace(/^\/v1(?=\/)/, ""), {
            method: "GET",
            headers: youkouHeaders(config),
        });
        const status = String(payload.status || payload.state || "").toLowerCase();
        if (["completed", "success", "succeeded"].includes(status)) return payload;
        if (["failed", "cancelled", "canceled", "error"].includes(status)) {
            const err = payload.error && typeof payload.error === "object" ? payload.error as Record<string, unknown> : {};
            throw new Error(String(err.message || readError(payload, "任务失败")));
        }
        const wait = Number(payload.next_poll_after_seconds);
        await new Promise((resolve) => window.setTimeout(resolve, Math.max(1000, Math.min(Number.isFinite(wait) ? wait * 1000 : 5000, 15000))));
    }
}

async function urlToDataUrl(config: AiConfig, url: string) {
    const response = await fetch(url, { headers: youkouHeaders(config) });
    if (!response.ok) {
        const open = await fetch(url);
        if (!open.ok) throw new Error(`结果下载失败：${response.status}`);
        const blob = await open.blob();
        return blobToDataUrl(blob);
    }
    return blobToDataUrl(await response.blob());
}

function blobToDataUrl(blob: Blob) {
    return new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ""));
        reader.onerror = () => reject(new Error("结果读取失败"));
        reader.readAsDataURL(blob);
    });
}

async function downloadYoukouContent(config: AiConfig, taskIdValue: string) {
    const response = await fetch(youkouUrl(config, `/videos/${encodeURIComponent(taskIdValue)}/content`), {
        headers: youkouHeaders(config),
    });
    if (!response.ok) throw new Error(`认证内容下载失败：${response.status}`);
    const blob = await response.blob();
    return URL.createObjectURL(blob);
}

export async function requestYoukouImages(config: AiConfig, prompt: string, references: Array<{ dataUrl?: string; url?: string; type?: string; name?: string }>, params: { n?: number; size?: string }) {
    const text = assertYoukouPrompt(prompt);
    if (!text.trim()) throw new Error("先写提示词");
    const row = youkouModel(config, config.model || config.imageModel);
    const edit = references.length > 0;
    const path = endpointPath(row, edit ? "images/edits" : "images/generations");
    const images = await resolveMedia(config, references);
    limitOrThrow("参考图", images.length, row.max_images);
    if (edit && !images.length) throw new Error("图片编辑需要参考图");
    const body: Record<string, unknown> = {
        model: row.id,
        prompt: text,
        images,
        n: row.n_values?.length ? Number(allowedOrThrow(String(params.n || 1), row.n_values, "输出数量")) : Math.max(1, Number(params.n || 1)),
    };
        if (row.size_values?.length) body.size = allowedOrThrow(config.size || "", row.size_values, "尺寸");
    else if (params.size) throw new Error("尺寸未同步，已停止提交");
    const payload = await youkouRequest(config, path, {
        method: "POST",
        headers: { ...youkouHeaders(config, { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey(body) }) },
        body: JSON.stringify(body),
    });
    let urls = collectUrls(payload);
    const id = taskId(payload);
    if (!urls.length && id) urls = collectUrls(await pollYoukouTask(config, row, id));
    if (!urls.length) throw new Error("图片任务完成但没有 result_url");
    const imagesOut = [];
    for (const url of urls) {
        imagesOut.push({ id: nanoid(), dataUrl: await urlToDataUrl(config, url) });
    }
    return imagesOut;
}

export async function createYoukouVideoRequest(config: AiConfig, prompt: string, input: {
    references?: Array<{ dataUrl?: string; url?: string; type?: string; name?: string }>;
    videoReferences?: Array<{ dataUrl?: string; url?: string; type?: string; name?: string }>;
    audioReferences?: Array<{ dataUrl?: string; url?: string; type?: string; name?: string }>;
}) {
    const text = assertYoukouPrompt(prompt);
    if (!text.trim()) throw new Error("先写提示词");
    const row = youkouModel(config, config.model || config.videoModel);
    const path = endpointPath(row, "/videos", "videos");
    const images = await resolveMedia(config, input.references || []);
    const videos = await resolveMedia(config, input.videoReferences || []);
    const audios = await resolveMedia(config, input.audioReferences || []);
    limitOrThrow("参考图", images.length, row.max_images);
    limitOrThrow("参考视频", videos.length, row.max_videos);
    limitOrThrow("参考音频", audios.length, row.max_audios);
    const body: Record<string, unknown> = {
        model: row.id,
        prompt: text,
        images,
        videos,
        audios,
    };
    if (row.duration_values?.length) body.duration = allowedOrThrow(config.videoSeconds || "", row.duration_values, "时长");
    else if (config.videoSeconds) throw new Error("时长未同步，已停止提交");
    if (row.ratio_values?.length) body.ratio = allowedOrThrow(config.size || "", row.ratio_values, "宽高比");
    else if (config.size) throw new Error("宽高比未同步，已停止提交");
    const key = idempotencyKey(body);
    const payload = await youkouRequest(config, path, {
        method: "POST",
        headers: { ...youkouHeaders(config, { "Content-Type": "application/json", "Idempotency-Key": key }) },
        body: JSON.stringify(body),
    });
    const id = taskId(payload);
    if (!id) throw new Error("视频接口没有返回 task_id");
    return { row, body, taskId: id, requestId: requestId(payload), payload };
}

export async function pollYoukouVideo(config: AiConfig, task: { taskId: string; row?: YoukouModelRow }) {
    const row = task.row || youkouModel(config, config.model || config.videoModel);
    const payload = await pollYoukouTask(config, row, task.taskId);
    let urls = collectUrls(payload);
    let url = urls[0] || "";
    if (!url) url = await downloadYoukouContent(config, task.taskId);
    if (!url) throw new Error("视频任务完成但没有 result_url");
    return {
        id: task.taskId,
        task_id: task.taskId,
        status: "completed",
        video_url: url,
        url,
        model: row.id,
        request_id: requestId(payload),
    };
}

export function applyYanyiBridge(bridge: YoukouBridge, updateConfig: <K extends keyof AiConfig>(key: K, value: AiConfig[K]) => void) {
    const providers = Array.isArray(bridge.providers) && bridge.providers.length
        ? bridge.providers
        : [{
            id: bridge.provider || "",
            protocol: bridge.provider || "",
            name: bridge.provider || "画布上游",
            baseUrl: bridge.baseUrl || "",
            apiKey: bridge.apiKey || "",
            imageModel: bridge.imageModel,
            videoModel: bridge.videoModel,
            textModel: bridge.textModel,
            models: bridge.models,
            imageModels: bridge.imageModels,
            videoModels: bridge.videoModels,
            textModels: bridge.textModels,
            confirmed: bridge.confirmed,
            catalog: bridge.catalog,
        }];
    const channels: LocalModelChannel[] = [];
    let youkouCatalog: YoukouModelRow[] = [];
    for (const item of providers) {
        const protocol = String(item.protocol || "").toLowerCase();
        const baseUrl = String(item.baseUrl || "").replace(/\/+$/, "");
        const apiKey = String(item.apiKey || "");
        if (!baseUrl && !apiKey) continue;
        if (protocol === "youkou" || isYoukouBaseUrl(baseUrl)) {
            const confirmed = Boolean(item.confirmed ?? bridge.confirmed);
            const imageModels = confirmed ? (item.imageModels || []).filter(Boolean) : [];
            const videoModels = confirmed ? (item.videoModels || []).filter(Boolean) : [];
            const textModels = confirmed ? (item.textModels || []).filter(Boolean) : [];
            if (imageModels.length) channels.push({ id: "yanyi-youkou-image", protocol: "youkou", name: "youkou 生图", baseUrl: baseUrl || YOUKOU_DEFAULT_BASE_URL, apiKey, models: imageModels });
            if (videoModels.length) channels.push({ id: "yanyi-youkou-video", protocol: "youkou", name: "youkou 视频", baseUrl: baseUrl || YOUKOU_DEFAULT_BASE_URL, apiKey, models: videoModels });
            if (textModels.length) channels.push({ id: "yanyi-youkou-text", protocol: "youkou", name: "youkou 文本", baseUrl: baseUrl || YOUKOU_DEFAULT_BASE_URL, apiKey, models: textModels });
            youkouCatalog = item.catalog || bridge.catalog || [];
            continue;
        }
        if (protocol === "apimart" || /apimart\.ai/i.test(baseUrl)) {
            const models = Array.from(new Set([
                ...(item.imageModels || []),
                ...(item.videoModels || []),
                ...(item.textModels || []),
                item.imageModel || "",
                item.videoModel || "",
                item.textModel || "",
            ].filter(Boolean)));
            channels.push({
                id: "yanyi-apimart",
                protocol: "apimart",
                name: item.name || "Apimart",
                baseUrl: baseUrl || "https://api.apimart.ai/v1",
                apiKey,
                models,
            });
        }
    }
    if (!channels.length) return false;
    saveYoukouCatalog(youkouCatalog);
    const apimart = channels.find((item) => item.protocol === "apimart");
    const youkouImage = channels.find((item) => item.id === "yanyi-youkou-image");
    const youkouVideo = channels.find((item) => item.id === "yanyi-youkou-video");
    const youkouText = channels.find((item) => item.id === "yanyi-youkou-text");
    const apimartProvider = providers.find((item) => String(item.protocol || "").toLowerCase() === "apimart");
    const youkouProvider = providers.find((item) => String(item.protocol || "").toLowerCase() === "youkou" || isYoukouBaseUrl(item.baseUrl || ""));
    const imageModel = apimartProvider?.imageModel || youkouProvider?.imageModel || "";
    const videoModel = apimartProvider?.videoModel || youkouProvider?.videoModel || "";
    const textModel = apimartProvider?.textModel || youkouProvider?.textModel || "";
    const imageModels = Array.from(new Set([...(apimartProvider?.imageModels || []), ...(youkouImage?.models || [])]));
    const videoModels = Array.from(new Set([...(apimartProvider?.videoModels || []), ...(youkouVideo?.models || [])]));
    const textModels = Array.from(new Set([...(apimartProvider?.textModels || []), ...(youkouText?.models || [])]));
    updateConfig("channelMode", "local");
    updateConfig("baseUrl", channels[0]?.baseUrl || "");
    updateConfig("apiKey", channels[0]?.apiKey || "");
    updateConfig("localChannels", channels);
    updateConfig("models", Array.from(new Set(channels.flatMap((item) => item.models || []))));
    updateConfig("imageModels", imageModels);
    updateConfig("videoModels", videoModels);
    updateConfig("textModels", textModels);
    updateConfig("audioModels", []);
    updateConfig("imageModel", imageModel);
    updateConfig("videoModel", videoModel);
    updateConfig("textModel", textModel);
    updateConfig("model", imageModel || textModel || videoModel);
    updateConfig("imageChannelId", imageModel && youkouImage?.models.includes(imageModel) ? "yanyi-youkou-image" : apimart ? "yanyi-apimart" : youkouImage?.id || "");
    updateConfig("videoChannelId", videoModel && youkouVideo?.models.includes(videoModel) ? "yanyi-youkou-video" : apimart ? "yanyi-apimart" : youkouVideo?.id || "");
    updateConfig("textChannelId", textModel && youkouText?.models.includes(textModel) ? "yanyi-youkou-text" : apimart ? "yanyi-apimart" : youkouText?.id || "");
    updateConfig("activeChannelId", channels[0]?.id || "");
    return true;
}

export function applyYoukouBridge(bridge: YoukouBridge, updateConfig: <K extends keyof AiConfig>(key: K, value: AiConfig[K]) => void) {
    return applyYanyiBridge(bridge, updateConfig);
}

export type { YoukouTaskResult };
