export const YOUKOU_HOST = "youkou.cc";
export const YOUKOU_DEFAULT_BASE_URL = "https://youkou.cc/v1";

export function isYoukouBaseUrl(value = "") {
    const text = String(value || "").trim();
    if (!text) return false;
    try {
        const url = text.includes("://") ? text : `https://${text}`;
        return new URL(url).hostname.replace(/^www\./i, "").toLowerCase() === YOUKOU_HOST;
    } catch {
        return /(?:^|[/.])youkou\.cc(?:[:/]|$)/i.test(text);
    }
}
