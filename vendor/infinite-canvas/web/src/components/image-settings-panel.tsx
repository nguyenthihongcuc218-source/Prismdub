"use client";

import { type CSSProperties, type ReactNode } from "react";
import { ConfigProvider } from "antd";

import { CHIP_MOTION_CLASS, ThemedSlidingSegmented } from "@/components/sliding-segmented";
import { type CanvasTheme } from "@/lib/canvas-theme";
import type { AiConfig } from "@/stores/use-config-store";

const qualityOptions = [
    { value: "auto", label: "自动" },
    { value: "high", label: "高" },
    { value: "medium", label: "中" },
    { value: "low", label: "低" },
];
const DIMENSION_STEP = 16;

const aspectOptions = [
    { value: "16:9", label: "16:9", width: 1920, height: 1080, icon: "landscape" },
    { value: "9:16", label: "9:16", width: 1080, height: 1920, icon: "portrait" },
    { value: "1:1", label: "1:1", width: 1024, height: 1024, icon: "square" },
    { value: "3:2", label: "3:2", width: 1536, height: 1024, icon: "landscape" },
    { value: "2:3", label: "2:3", width: 1024, height: 1536, icon: "portrait" },
    { value: "4:3", label: "4:3", width: 1024, height: 768, icon: "landscape" },
    { value: "3:4", label: "3:4", width: 768, height: 1024, icon: "portrait" },
    { value: "21:9", label: "21:9", width: 1568, height: 672, icon: "landscape" },
    { value: "auto", label: "auto", width: 0, height: 0, icon: "auto" },
    { value: "1:1-2k", label: "1:1 · 2K", size: "2048x2048", width: 2048, height: 2048, icon: "square" },
    { value: "16:9-2k", label: "16:9 · 2K", size: "2048x1152", width: 2048, height: 1152, icon: "landscape" },
    { value: "9:16-2k", label: "9:16 · 2K", size: "1152x2048", width: 1152, height: 2048, icon: "portrait" },
    { value: "21:9-2k", label: "21:9 · 2K", size: "3136x1344", width: 3136, height: 1344, icon: "landscape" },
    { value: "16:9-4k", label: "16:9 · 4K", size: "3840x2160", width: 3840, height: 2160, icon: "landscape" },
    { value: "9:16-4k", label: "9:16 · 4K", size: "2160x3840", width: 2160, height: 3840, icon: "portrait" },
    { value: "21:9-4k", label: "21:9 · 4K", size: "6272x2688", width: 6272, height: 2688, icon: "landscape" },
];

export const imageSizeOptions = aspectOptions.map((item) => ({
    value: item.size || item.value,
    label: item.label,
}));

type ImageSettingsPanelProps = {
    config: AiConfig;
    onConfigChange: (key: "quality" | "size" | "count", value: string) => void;
    theme: CanvasTheme;
    showTitle?: boolean;
    showQuality?: boolean;
    showSize?: boolean;
    showCount?: boolean;
    className?: string;
    maxCount?: number;
};

const baseAspectOptions = aspectOptions.filter((item) => item.value === "auto" || !item.value.includes("-"));
const resolutionTiers = [
    { id: "1k", label: "1K" },
    { id: "2k", label: "2K" },
    { id: "4k", label: "4K" },
] as const;

export function ImageSettingsPanel({ config, onConfigChange, theme, showTitle = true, showQuality = true, showSize = true, showCount = true, className = "w-[320px] space-y-4 rounded-2xl px-1 py-0.5", maxCount = 15 }: ImageSettingsPanelProps) {
    const quality = config.quality || "auto";
    const count = Math.max(1, Math.min(maxCount, Math.floor(Math.abs(Number(config.count)) || 1)));
    const activeSize = config.size || "auto";
    const selectedAspect = matchAspectOption(activeSize);
    const selectedBase = aspectBaseValue(selectedAspect?.value || "auto");
    const selectedTier = sizeResolutionTier(activeSize, selectedAspect);
    const dimensions = readSizeDimensions(activeSize, selectedAspect || aspectOptions[0]);
    const selectAspect = (value: string) => onConfigChange("size", sizeForAspect(value, value === "auto" ? "1k" : selectedTier));
    const selectTier = (tier: (typeof resolutionTiers)[number]["id"]) => {
        if (selectedBase === "auto") return;
        onConfigChange("size", sizeForAspect(selectedBase, tier));
    };
    const updateDimension = (key: "width" | "height", value: number | null) => {
        const next = Math.max(1, Math.floor(value || dimensions[key] || 1024));
        const width = key === "width" ? next : dimensions.width;
        const height = key === "height" ? next : dimensions.height;
        onConfigChange("size", `${alignDimension(width, true)}x${alignDimension(height, true)}`);
    };

    return (
        <ImageSettingsTheme theme={theme}>
            <div
                className={className}
                style={{ color: theme.node.text }}
                onMouseDown={(event) => {
                    event.stopPropagation();
                    if (event.target instanceof HTMLInputElement) return;
                    if (document.activeElement instanceof HTMLInputElement && event.currentTarget.contains(document.activeElement)) document.activeElement.blur();
                }}
            >
                {showTitle ? <div className="text-base font-semibold">图像设置</div> : null}
                {showQuality ? (
                    <div className="space-y-1.5">
                        <SettingTitle color={theme.node.muted}>质量</SettingTitle>
                        <ThemedSlidingSegmented
                            theme={theme}
                            value={quality}
                            options={qualityOptions}
                            onChange={(value) => onConfigChange("quality", value)}
                        />
                    </div>
                ) : null}
                {showSize ? (
                    <div className="space-y-1.5">
                        <div className="flex items-center justify-between gap-2">
                            <SettingTitle color={theme.node.muted}>尺寸</SettingTitle>
                            {selectedBase === "auto" ? null : (
                                <ThemedSlidingSegmented
                                    theme={theme}
                                    size="sm"
                                    className="w-[132px]"
                                    value={selectedTier}
                                    options={resolutionTiers.map((item) => ({ value: item.id, label: item.label }))}
                                    onChange={selectTier}
                                />
                            )}
                        </div>
                        <div className="grid grid-cols-3 gap-1.5">
                            {baseAspectOptions.map((item) => {
                                const selected = selectedBase === item.value;
                                return (
                                    <button
                                        key={item.value}
                                        type="button"
                                        className={`flex h-8 cursor-pointer items-center justify-center gap-1 rounded-lg px-1 text-[11px] font-medium ${CHIP_MOTION_CLASS}`}
                                        style={chipStyle(selected, theme)}
                                        onMouseDown={(event) => event.stopPropagation()}
                                        onClick={() => selectAspect(item.value)}
                                    >
                                        <AspectIcon type={item.icon} width={item.width} height={item.height} color={theme.node.text} />
                                        <span>{item.label}</span>
                                    </button>
                                );
                            })}
                        </div>
                        <details className="pt-0.5">
                            <summary className="cursor-pointer select-none text-[11px] opacity-50">自定义像素</summary>
                            <div className="mt-2 grid grid-cols-[1fr_auto_1fr] items-center gap-2">
                                <DimensionInput prefix="W" value={dimensions.width} disabled={activeSize === "auto"} theme={theme} alignToStep onChange={(value) => updateDimension("width", value)} />
                                <span className="text-xs opacity-40">×</span>
                                <DimensionInput prefix="H" value={dimensions.height} disabled={activeSize === "auto"} theme={theme} alignToStep onChange={(value) => updateDimension("height", value)} />
                            </div>
                        </details>
                    </div>
                ) : null}
                {showCount ? (
                    <div className="flex items-center justify-between gap-3">
                        <SettingTitle color={theme.node.muted}>张数</SettingTitle>
                        <Stepper value={count} min={1} max={maxCount} theme={theme} onChange={(value) => onConfigChange("count", String(value))} />
                    </div>
                ) : null}
            </div>
        </ImageSettingsTheme>
    );
}

export function ImageSettingsTheme({ theme, children }: { theme: CanvasTheme; children: ReactNode }) {
    return (
        <ConfigProvider
            theme={{
                token: { colorBgContainer: theme.toolbar.panel, colorBgElevated: theme.toolbar.panel, colorBorder: theme.node.stroke, colorPrimary: theme.node.activeStroke, colorText: theme.node.text, colorTextLightSolid: theme.node.panel },
                components: { Button: { defaultBg: theme.toolbar.panel, defaultBorderColor: theme.node.stroke, defaultColor: theme.node.text } },
            }}
        >
            {children}
        </ConfigProvider>
    );
}

export function imageQualityLabel(value: string) {
    return ({ auto: "自动", high: "高", medium: "中", low: "低" } as Record<string, string>)[value] || value;
}

export function imageSizeLabel(size: string) {
    return aspectOptions.find((item) => (item.size || item.value) === size || item.value === size)?.label || size;
}

function DimensionInput({ prefix, value, disabled, theme, alignToStep, onChange }: { prefix: string; value: number; disabled: boolean; theme: CanvasTheme; alignToStep: boolean; onChange: (value: number | null) => void }) {
    const commit = (input: HTMLInputElement) => {
        const next = alignDimension(Math.max(1, Math.floor(Number(input.value) || value || 1024)), alignToStep);
        input.value = String(next);
        onChange(next);
    };

    return (
        <label className="flex h-8 overflow-hidden rounded-lg text-xs" style={{ background: theme.node.fill, color: theme.node.text, opacity: disabled ? 0.55 : 1, boxShadow: `inset 0 0 0 1px ${theme.node.stroke}` }}>
            <span className="grid w-7 place-items-center" style={{ color: theme.node.muted }}>
                {prefix}
            </span>
            <input
                type="number"
                min={1}
                disabled={disabled}
                className="min-w-0 flex-1 bg-transparent px-1.5 outline-none [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                defaultValue={value || ""}
                key={`${prefix}-${value}`}
                onBlur={(event) => commit(event.currentTarget)}
                onKeyDown={(event) => {
                    if (event.key === "Enter") event.currentTarget.blur();
                }}
                onMouseDown={(event) => event.stopPropagation()}
            />
        </label>
    );
}

function Stepper({ value, min, max, theme, onChange }: { value: number; min: number; max: number; theme: CanvasTheme; onChange: (value: number) => void }) {
    return (
        <div className="flex items-center gap-1" style={{ color: theme.node.text }}>
            <button
                type="button"
                className="grid size-7 place-items-center rounded-lg text-base leading-none transition hover:opacity-80 disabled:opacity-35"
                style={{ boxShadow: `inset 0 0 0 1px ${theme.node.stroke}` }}
                disabled={value <= min}
                onMouseDown={(event) => event.stopPropagation()}
                onClick={() => onChange(Math.max(min, value - 1))}
            >
                −
            </button>
            <span className="min-w-6 text-center text-sm font-medium">{value}</span>
            <button
                type="button"
                className="grid size-7 place-items-center rounded-lg text-base leading-none transition hover:opacity-80 disabled:opacity-35"
                style={{ boxShadow: `inset 0 0 0 1px ${theme.node.stroke}` }}
                disabled={value >= max}
                onMouseDown={(event) => event.stopPropagation()}
                onClick={() => onChange(Math.min(max, value + 1))}
            >
                +
            </button>
        </div>
    );
}

function AspectIcon({ type, width, height, color }: { type: string; width: number; height: number; color: string }) {
    if (type === "auto") return null;
    const ratio = width / Math.max(1, height);
    const boxWidth = ratio >= 1 ? 12 : Math.max(6, 12 * ratio);
    const boxHeight = ratio >= 1 ? Math.max(6, 12 / ratio) : 12;
    return (
        <span className="grid h-3 w-3.5 place-items-center">
            <span className="border" style={{ width: boxWidth, height: boxHeight, borderColor: color }} />
        </span>
    );
}

function SettingTitle({ children, color }: { children: string; color: string }) {
    return (
        <div className="text-[13px] font-medium" style={{ color }}>
            {children}
        </div>
    );
}

export function chipStyle(selected: boolean, theme: CanvasTheme, options?: { muted?: boolean }): CSSProperties {
    const color = selected || !options?.muted ? theme.node.text : theme.node.muted;
    return {
        background: selected ? theme.node.fill : "transparent",
        color,
        WebkitTextFillColor: color,
        boxShadow: `inset 0 0 0 1px ${theme.node.stroke}`,
    };
}

function aspectBaseValue(value: string) {
    return value.replace(/-2k$/, "").replace(/-4k$/, "");
}

function matchAspectOption(size: string) {
    const exact = aspectOptions.find((item) => (item.size || item.value) === size || item.value === size);
    if (exact) return exact;
    const dimensions = readSizeDimensions(size, { width: 0, height: 0 });
    if (!dimensions.width || !dimensions.height) return aspectOptions.find((item) => item.value === "auto");
    const ratio = dimensions.width / dimensions.height;
    return baseAspectOptions
        .filter((item) => item.width && item.height)
        .reduce((closest, item) => {
            const current = Math.abs(item.width / item.height - ratio);
            const best = Math.abs(closest.width / Math.max(1, closest.height) - ratio);
            return current < best ? item : closest;
        });
}

function sizeResolutionTier(size: string, option?: (typeof aspectOptions)[number]) {
    if (option?.value.endsWith("-4k")) return "4k";
    if (option?.value.endsWith("-2k")) return "2k";
    const dimensions = readSizeDimensions(size, { width: 1024, height: 1024 });
    const long = Math.max(dimensions.width, dimensions.height);
    if (long >= 3000) return "4k";
    if (long >= 2000) return "2k";
    return "1k";
}

function sizeForAspect(baseValue: string, tier: "1k" | "2k" | "4k") {
    if (baseValue === "auto") return "auto";
    const tagged = tier === "1k" ? baseValue : `${baseValue}-${tier}`;
    const taggedOption = aspectOptions.find((item) => item.value === tagged);
    if (taggedOption) return taggedOption.size || taggedOption.value;
    const baseOption = aspectOptions.find((item) => item.value === baseValue);
    if (!baseOption?.width || !baseOption.height) return baseValue;
    const long = Math.max(baseOption.width, baseOption.height);
    const target = tier === "4k" ? 3840 : tier === "2k" ? 2048 : long;
    const scale = target / long;
    return `${alignDimension(Math.round(baseOption.width * scale), true)}x${alignDimension(Math.round(baseOption.height * scale), true)}`;
}

function readSizeDimensions(size: string, fallback: { width: number; height: number }) {
    const match = size?.match(/^(\d+)x(\d+)$/);
    return {
        width: match ? Number(match[1]) : fallback.width,
        height: match ? Number(match[2]) : fallback.height,
    };
}

function alignDimension(value: number, enabled: boolean) {
    return enabled ? Math.ceil(value / DIMENSION_STEP) * DIMENSION_STEP : value;
}

export function imageFormatLabel(format: string) {
    const map: Record<string, string> = { png: "PNG", jpeg: "JPEG", webp: "WebP" };
    return map[format] || format;
}
