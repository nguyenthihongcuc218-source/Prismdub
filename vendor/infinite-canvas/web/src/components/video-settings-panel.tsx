"use client";

import { type CSSProperties, type ReactNode } from "react";
import { Input, Switch } from "antd";

import { chipStyle, ImageSettingsTheme } from "@/components/image-settings-panel";
import { CHIP_MOTION_CLASS, ThemedSlidingSegmented } from "@/components/sliding-segmented";
import { boolConfig, isSeedanceFastOrMiniModel, isSeedanceVideoConfig, normalizeSeedanceDuration, normalizeSeedanceRatio, normalizeSeedanceResolution, seedancePixelLabel, seedanceRatioOptions, seedanceResolutionOptions } from "@/lib/seedance-video";
import { type CanvasTheme } from "@/lib/canvas-theme";
import { COGVIDEOX3_DURATIONS, isCogVideoX3Model, modelKey, normalizeCogVideoX3Duration, supportsVideoAudioGeneration } from "@/lib/video-model-capabilities";
import { grokVideoModeOptions, isAPIMartKlingV26Config, isAPIMartKlingV3Config, isKIEGrokVideoModel, isKIEKlingV3Config, klingV26DurationOptions, klingV26ModeOptions, klingV26RatioOptions, klingV3DurationOptions, klingV3ModeOptions, normalizeKlingV26Duration, normalizeKlingV26Ratio, normalizeKlingV3Duration } from "@/services/api/protocols/kling-models";
import { channelProtocolForConfig, type AiConfig } from "@/stores/use-config-store";

export { isAPIMartKlingV26Config, isAPIMartKlingV3Config, isAPIMartKlingMotionControlConfig, isKIEKlingV3Config, kieKlingOmniVariant, isKIEKlingMotionControlConfig, isKIEGrokVideoModel } from "@/services/api/protocols/kling-models";

export const videoResolutionOptions = [
    { value: "720", label: "720p" },
    { value: "480", label: "480p" },
    { value: "1080", label: "1080p" },
    { value: "2k", label: "2K" },
    { value: "4k", label: "4K" },
];
const sizeOptions = [
    { value: "1280x720", label: "16:9", width: 1280, height: 720 },
    { value: "720x1280", label: "9:16", width: 720, height: 1280 },
    { value: "1024x1024", label: "1:1", width: 1024, height: 1024 },
    { value: "1792x1024", label: "16:9", width: 1792, height: 1024 },
    { value: "1024x1792", label: "9:16", width: 1024, height: 1792 },
    { value: "auto", label: "auto", width: 0, height: 0 },
];

const secondOptions = [6, 10, 12, 16, 20];

type VideoSettingsPanelProps = {
    config: AiConfig;
    modelName?: string;
    onConfigChange: (key: "vquality" | "size" | "videoSeconds" | "videoMode" | "videoNegativePrompt" | "videoGenerateAudio" | "videoWatermark", value: string) => void;
    theme: CanvasTheme;
    showTitle?: boolean;
    className?: string;
    hideNegativePrompt?: boolean;
    visualOnly?: boolean;
};

export function VideoSettingsPanel({ config, modelName, onConfigChange, theme, showTitle = true, className = "w-[320px] space-y-4 rounded-2xl px-1 py-0.5", hideNegativePrompt = false, visualOnly = false }: VideoSettingsPanelProps) {
    if (isAPIMartKlingV26Config(config, modelName || config.model || config.videoModel) || isAPIMartKlingV3Config(config, modelName || config.model || config.videoModel) || isKIEKlingV3Config(config, modelName || config.model || config.videoModel)) {
        return <KlingV26VideoSettingsPanel config={config} modelName={modelName} onConfigChange={onConfigChange} theme={theme} showTitle={showTitle} className={className} hideNegativePrompt={hideNegativePrompt} visualOnly={visualOnly} />;
    }
    if (isSeedanceVideoConfig(config)) {
        return <SeedanceVideoSettingsPanel config={config} modelName={modelName} onConfigChange={onConfigChange} theme={theme} showTitle={showTitle} className={className} visualOnly={visualOnly} />;
    }

    const model = modelName || config.model || config.videoModel;
    const grokMode = config.videoMode === "fun" || config.videoMode === "spicy" ? config.videoMode : "normal";
    const cogVideoX3 = isCogVideoX3Model(model);
    const seconds = cogVideoX3 ? normalizeCogVideoX3Duration(config.videoSeconds) : config.videoSeconds || "6";
    const size = normalizeVideoSizeValue(config.size);
    const dimensions = readSizeDimensions(size);
    const resolution = normalizeVideoResolutionValue(config.vquality);
    const audioGenerationEnabled = supportsVideoAudioGeneration(model, channelProtocolForConfig({ ...config, model, videoModel: model }));
    const generateAudio = boolConfig(config.videoGenerateAudio, false);
    const updateResolution = (value: string) => {
        const nextResolution = normalizeVideoResolutionValue(value);
        onConfigChange("vquality", nextResolution);
        onConfigChange("size", videoSizeForResolution(nextResolution, config.size));
    };
    const updateDimension = (key: "width" | "height", value: number | null) => {
        const next = Math.max(1, Math.floor(value || dimensions[key] || 720));
        const width = key === "width" ? next : dimensions.width;
        const height = key === "height" ? next : dimensions.height;
        const pixels = width * height;
        const nearestResolution = ["480", "720", "1080", "2k", "4k"].reduce((nearest, candidate) => {
            const [candidateWidth, candidateHeight] = seedancePixelLabel(candidate, "16:9").split("x").map(Number);
            const [nearestWidth, nearestHeight] = seedancePixelLabel(nearest, "16:9").split("x").map(Number);
            return Math.abs(candidateWidth * candidateHeight - pixels) < Math.abs(nearestWidth * nearestHeight - pixels)
                ? candidate
                : nearest;
        });
        onConfigChange("size", `${width}x${height}`);
        onConfigChange("vquality", nearestResolution);
    };

    return (
        <ImageSettingsTheme theme={theme}>
            <div className={className} style={{ color: theme.node.text }} onMouseDown={(event) => event.stopPropagation()}>
                {showTitle ? <div className="text-base font-semibold">视频设置</div> : null}
                {!visualOnly && isKIEGrokVideoModel(config, model) ? (
                    <SettingGroup title="模式" color={theme.node.muted}>
                        <ThemedSlidingSegmented
                            theme={theme}
                            value={grokMode}
                            options={grokVideoModeOptions.map((item) => ({ value: item.value, label: item.title }))}
                            onChange={(value) => onConfigChange("videoMode", value)}
                        />
                    </SettingGroup>
                ) : null}
                <SettingGroup title="清晰度" color={theme.node.muted}>
                    <ThemedSlidingSegmented
                        theme={theme}
                        value={resolution}
                        options={videoResolutionOptions.slice(0, 3)}
                        onChange={updateResolution}
                    />
                </SettingGroup>
                <SettingGroup title="尺寸" color={theme.node.muted}>
                    <RatioGrid
                        options={seedanceRatioOptions}
                        value={normalizeSeedanceRatio(config.size)}
                        theme={theme}
                        onChange={(value) =>
                            onConfigChange(
                                "size",
                                value === "adaptive" ? "auto" : seedancePixelLabel(resolution, value),
                            )
                        }
                    />
                    <details className="pt-0.5">
                        <summary className="cursor-pointer select-none text-[11px] opacity-50">自定义像素</summary>
                        <div className="mt-2 grid grid-cols-[1fr_auto_1fr] items-center gap-2">
                            <DimensionInput prefix="W" value={dimensions.width} disabled={size === "auto"} theme={theme} onChange={(value) => updateDimension("width", value)} />
                            <span className="text-xs opacity-40">×</span>
                            <DimensionInput prefix="H" value={dimensions.height} disabled={size === "auto"} theme={theme} onChange={(value) => updateDimension("height", value)} />
                        </div>
                    </details>
                </SettingGroup>
                {!visualOnly ? (
                    <>
                        <SettingGroup title="时长" color={theme.node.muted}>
                            <div className="flex items-center gap-1.5">
                                <ThemedSlidingSegmented
                                    theme={theme}
                                    className="min-w-0 flex-1"
                                    value={seconds}
                                    options={(cogVideoX3 ? COGVIDEOX3_DURATIONS : secondOptions).map((value) => ({ value: String(value), label: `${value}s` }))}
                                    onChange={(value) => onConfigChange("videoSeconds", value)}
                                />
                                {cogVideoX3 ? null : <NumberInput value={seconds} min={1} max={30} theme={theme} onChange={(value) => onConfigChange("videoSeconds", value)} />}
                            </div>
                        </SettingGroup>
                        {audioGenerationEnabled ? <AudioGenerationSetting checked={generateAudio} theme={theme} onChange={(checked) => onConfigChange("videoGenerateAudio", String(checked))} /> : null}
                    </>
                ) : null}
            </div>
        </ImageSettingsTheme>
    );
}

function KlingV26VideoSettingsPanel({ config, modelName, onConfigChange, theme, showTitle, className, hideNegativePrompt, visualOnly }: VideoSettingsPanelProps) {
    const isV3 = isAPIMartKlingV3Config(config, modelName || config.model || config.videoModel) || isKIEKlingV3Config(config, modelName || config.model || config.videoModel);
    const mode = isV3 && config.videoMode === "4k" ? "4k" : config.videoMode === "pro" ? "pro" : "std";
    const ratio = normalizeKlingV26Ratio(config.size);
    const duration = isV3 ? normalizeKlingV3Duration(config.videoSeconds) : normalizeKlingV26Duration(config.videoSeconds);
    const generateAudio = boolConfig(config.videoGenerateAudio, false);

    return (
        <ImageSettingsTheme theme={theme}>
            <div className={className} style={{ color: theme.node.text }} onMouseDown={(event) => event.stopPropagation()}>
                {showTitle ? <div className="text-base font-semibold">视频设置</div> : null}
                {hideNegativePrompt || visualOnly ? null : (
                    <SettingGroup title="负面提示词" color={theme.node.muted}>
                        <Input.TextArea
                            value={config.videoNegativePrompt || ""}
                            placeholder="描述不希望出现在视频中的内容"
                            autoSize={{ minRows: 2, maxRows: 4 }}
                            className="rounded-xl placeholder:!text-[var(--canvas-placeholder)] placeholder:!opacity-55"
                            style={{ background: theme.node.fill, borderColor: theme.node.stroke, color: theme.node.text, WebkitTextFillColor: theme.node.text, "--canvas-placeholder": theme.node.placeholder } as CSSProperties}
                            onMouseDown={(event) => event.stopPropagation()}
                            onChange={(event) => onConfigChange("videoNegativePrompt", event.target.value)}
                        />
                    </SettingGroup>
                )}
                <SettingGroup title="模式" color={theme.node.muted}>
                    <ThemedSlidingSegmented
                        theme={theme}
                        value={mode}
                        options={(isV3 ? klingV3ModeOptions : klingV26ModeOptions).map((item) => ({ value: item.value, label: item.title }))}
                        onChange={(value) => onConfigChange("videoMode", value)}
                    />
                </SettingGroup>
                <SettingGroup title="尺寸" color={theme.node.muted}>
                    <ThemedSlidingSegmented
                        theme={theme}
                        value={ratio}
                        options={klingV26RatioOptions.map((item) => ({ value: item.value, label: item.label }))}
                        onChange={(value) => onConfigChange("size", value === "1:1" ? "1024x1024" : value)}
                    />
                </SettingGroup>
                {!visualOnly ? (
                    <>
                        <SettingGroup title="时长" color={theme.node.muted}>
                            <div className="flex items-center gap-1.5">
                                <ThemedSlidingSegmented
                                    theme={theme}
                                    className="min-w-0 flex-1"
                                    value={String(duration)}
                                    options={(isV3 ? klingV3DurationOptions : klingV26DurationOptions).map((value) => ({ value: String(value), label: `${value}s` }))}
                                    onChange={(value) => onConfigChange("videoSeconds", value)}
                                />
                                {isV3 ? <NumberInput value={config.videoSeconds} min={3} max={15} theme={theme} onChange={(value) => onConfigChange("videoSeconds", value)} /> : null}
                            </div>
                        </SettingGroup>
                        <AudioGenerationSetting checked={generateAudio} hint={isV3 ? undefined : "仅 1080P 且单张参考图可用"} theme={theme} onChange={(checked) => onConfigChange("videoGenerateAudio", String(checked))} />
                    </>
                ) : null}
            </div>
        </ImageSettingsTheme>
    );
}

function SeedanceVideoSettingsPanel({ config, modelName, onConfigChange, theme, showTitle, className, visualOnly }: VideoSettingsPanelProps) {
    const model = modelName || config.model || config.videoModel;
    const resolution = normalizeSeedanceResolution(config.vquality, model);
    const ratio = normalizeSeedanceRatio(config.size);
    const maxSeconds = modelKey(model).includes("seedance-2-5") ? 30 : 15;
    const duration = normalizeSeedanceDuration(config.videoSeconds, maxSeconds);
    const watermark = boolConfig(config.videoWatermark, false);
    const audioGenerationEnabled = supportsVideoAudioGeneration(model, channelProtocolForConfig({ ...config, model, videoModel: model }));
    const generateAudio = boolConfig(config.videoGenerateAudio, false);

    return (
        <ImageSettingsTheme theme={theme}>
            <div className={className} style={{ color: theme.node.text }} onMouseDown={(event) => event.stopPropagation()}>
                {showTitle ? <div className="text-base font-semibold">视频设置</div> : null}
                <SettingGroup title="清晰度" color={theme.node.muted}>
                    <ChipRow>
                        {seedanceResolutionOptions.map((item) => {
                            const disabled = item.value === "1080p" && isSeedanceFastOrMiniModel(model);
                            return (
                                <OptionPill key={item.value} selected={resolution === item.value} disabled={disabled} theme={theme} onClick={() => onConfigChange("vquality", item.value)}>
                                    {item.label}
                                </OptionPill>
                            );
                        })}
                    </ChipRow>
                    {isSeedanceFastOrMiniModel(model) ? <div className="text-[11px] leading-4 opacity-50">fast / mini 不支持 1080p</div> : null}
                </SettingGroup>
                <SettingGroup title="尺寸" color={theme.node.muted}>
                    <RatioGrid options={seedanceRatioOptions} value={ratio} theme={theme} onChange={(value) => onConfigChange("size", value)} />
                </SettingGroup>
                {!visualOnly ? (
                    <>
                        <SettingGroup title="时长" color={theme.node.muted}>
                            <ChipRow>
                                {[-1, 4, 6, 8, 10, 15].filter((value) => value <= maxSeconds).map((value) => (
                                    <OptionPill key={value} selected={duration === value} theme={theme} onClick={() => onConfigChange("videoSeconds", String(value))}>
                                        {value === -1 ? "智能" : `${value}s`}
                                    </OptionPill>
                                ))}
                                <NumberInput value={config.videoSeconds} min={-1} max={maxSeconds} theme={theme} onChange={(value) => onConfigChange("videoSeconds", value)} />
                            </ChipRow>
                        </SettingGroup>
                        {audioGenerationEnabled ? <AudioGenerationSetting checked={generateAudio} theme={theme} onChange={(checked) => onConfigChange("videoGenerateAudio", String(checked))} /> : null}
                        <SwitchRow label="添加水印" checked={watermark} muted={theme.node.muted} theme={theme} onChange={(checked) => onConfigChange("videoWatermark", String(checked))} />
                    </>
                ) : null}
            </div>
        </ImageSettingsTheme>
    );
}

export function videoResolutionLabel(value: string) {
    const resolution = normalizeVideoResolutionValue(value);
    return resolution.toLowerCase().endsWith("k") ? resolution : `${resolution}p`;
}

export function videoSizeLabel(value: string) {
    const ratio = normalizeSeedanceRatio(value);
    if (value === "adaptive" || value === "auto") return "auto";
    if (ratio === value) return seedanceRatioOptions.find((item) => item.value === ratio)?.label || ratio;
    const presetRatio = seedanceRatioOptions.find((item) =>
        item.value !== "adaptive" && videoResolutionOptions.some((resolution) => seedancePixelLabel(resolution.value, item.value) === value),
    );
    if (presetRatio) return presetRatio.label;
    const size = normalizeVideoSizeValue(value);
    return sizeOptions.find((item) => item.value === size)?.label || size;
}

export function videoSecondsLabel(value: string) {
    if (String(value).trim() === "-1") return "智能";
    return `${value || "6"}s`;
}

export function normalizeVideoSizeValue(value: string) {
    if (value === "auto") return "auto";
    if (/^\d+x\d+$/.test(value || "")) return value;
    return ["9:16", "2:3", "3:4"].includes(value) ? "720x1280" : "1280x720";
}

export function normalizeVideoResolutionValue(value: string) {
    if (value === "480p" || value === "low") return "480";
    if (value === "720p" || value === "auto" || value === "high" || value === "medium") return "720";
    return value.replace(/p$/i, "") || "720";
}

export function videoSizeForResolution(resolution: string, size: string) {
    const ratio = normalizeSeedanceRatio(size);
    if (ratio === "adaptive") return "auto";
    const normalizedResolution = normalizeVideoResolutionValue(resolution);
    if (!videoResolutionOptions.some((item) => item.value === normalizedResolution.toLowerCase())) return normalizeVideoSizeValue(size);
    return seedancePixelLabel(normalizedResolution, ratio);
}

export function videoSizeOptions(resolution: string) {
    const normalizedResolution = normalizeVideoResolutionValue(resolution);
    return seedanceRatioOptions.map((item) => {
        const value = item.value === "adaptive" ? "auto" : seedancePixelLabel(normalizedResolution, item.value);
        return { value, label: item.label };
    });
}

function ChipRow({ children }: { children: ReactNode }) {
    return <div className="flex flex-wrap gap-1.5">{children}</div>;
}

function RatioGrid({
    options,
    value,
    theme,
    columns = 4,
    onChange,
}: {
    options: readonly { value: string; label: string }[];
    value: string;
    theme: CanvasTheme;
    columns?: 3 | 4;
    onChange: (value: string) => void;
}) {
    return (
        <div className={columns === 3 ? "grid grid-cols-3 gap-1.5" : "grid grid-cols-4 gap-1.5"}>
            {options.map((item) => {
                const selected = value === item.value;
                const preview = ratioPreview(item.value);
                return (
                    <button
                        key={item.value}
                        type="button"
                        className={`flex h-8 cursor-pointer items-center justify-center gap-1 rounded-lg px-1 text-[11px] font-medium ${CHIP_MOTION_CLASS}`}
                        style={chipStyle(selected, theme)}
                        onMouseDown={(event) => event.stopPropagation()}
                        onClick={() => onChange(item.value)}
                    >
                        <SizePreview width={preview.width} height={preview.height} color={theme.node.text} />
                        <span>{item.label}</span>
                    </button>
                );
            })}
        </div>
    );
}

function OptionPill({ selected, disabled = false, theme, onClick, children }: { selected: boolean; disabled?: boolean; theme: CanvasTheme; onClick: () => void; children: ReactNode }) {
    return (
        <button
            type="button"
            disabled={disabled}
            className={`h-8 min-w-11 cursor-pointer rounded-lg px-2.5 text-xs font-medium ${CHIP_MOTION_CLASS} disabled:cursor-not-allowed disabled:opacity-35 disabled:active:scale-100`}
            style={chipStyle(selected, theme)}
            onMouseDown={(event) => event.stopPropagation()}
            onClick={onClick}
        >
            {children}
        </button>
    );
}

function SettingGroup({ title, color, children }: { title: string; color: string; children: ReactNode }) {
    return (
        <div className="space-y-1.5">
            <div className="text-[13px] font-medium" style={{ color }}>
                {title}
            </div>
            {children}
        </div>
    );
}

function DimensionInput({ prefix, value, disabled, theme, onChange }: { prefix: string; value: number; disabled: boolean; theme: CanvasTheme; onChange: (value: number | null) => void }) {
    return (
        <label className="flex h-8 overflow-hidden rounded-lg text-xs" style={{ background: theme.node.fill, color: theme.node.text, opacity: disabled ? 0.55 : 1, boxShadow: `inset 0 0 0 1px ${theme.node.stroke}` }}>
            <span className="grid w-7 place-items-center" style={{ color: theme.node.muted }}>
                {prefix}
            </span>
            <input type="number" min={1} disabled={disabled} className="min-w-0 flex-1 bg-transparent px-1.5 outline-none [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none" value={value || ""} onChange={(event) => onChange(Number(event.target.value) || null)} onMouseDown={(event) => event.stopPropagation()} />
        </label>
    );
}

function NumberInput({ value, min, max, theme, onChange }: { value: string; min: number; max: number; theme: CanvasTheme; onChange: (value: string) => void }) {
    return (
        <input
            type="number"
            min={min}
            max={max}
            className="h-8 w-14 rounded-lg bg-transparent px-2 text-center text-xs outline-none [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
            style={{ color: theme.node.text, WebkitTextFillColor: theme.node.text, boxShadow: `inset 0 0 0 1px ${theme.node.stroke}` }}
            value={value}
            onChange={(event) => onChange(event.target.value)}
            onMouseDown={(event) => event.stopPropagation()}
        />
    );
}

function SizePreview({ width, height, color }: { width: number; height: number; color: string }) {
    if (!width || !height) return null;
    const longSide = Math.max(width, height);
    const previewWidth = Math.max(7, Math.round((width / longSide) * 12));
    const previewHeight = Math.max(7, Math.round((height / longSide) * 12));
    return <span className="shrink-0 rounded-[2px] border" style={{ width: previewWidth, height: previewHeight, borderColor: color }} />;
}

function ratioPreview(ratio: string) {
    if (ratio === "9:16") return { width: 9, height: 16 };
    if (ratio === "1:1") return { width: 1, height: 1 };
    if (ratio === "4:3") return { width: 4, height: 3 };
    if (ratio === "3:4") return { width: 3, height: 4 };
    if (ratio === "21:9") return { width: 21, height: 9 };
    if (ratio === "adaptive") return { width: 0, height: 0 };
    return { width: 16, height: 9 };
}

function SwitchRow({ label, checked, theme, muted, onChange }: { label: string; checked: boolean; theme: CanvasTheme; muted?: string; onChange: (checked: boolean) => void }) {
    return (
        <div className="flex h-8 items-center justify-between gap-3">
            <span className="text-[13px] font-medium" style={{ color: muted || theme.node.text }}>
                {label}
            </span>
            <span onMouseDown={(event) => event.stopPropagation()}>
                <Switch size="small" checked={checked} onChange={onChange} />
            </span>
        </div>
    );
}

function AudioGenerationSetting({ checked, hint, theme, onChange }: { checked: boolean; hint?: string; theme: CanvasTheme; onChange: (checked: boolean) => void }) {
    return (
        <div className="space-y-1">
            <SwitchRow label="生成音频" checked={checked} muted={theme.node.muted} theme={theme} onChange={onChange} />
            {hint ? <div className="text-[11px] leading-4 opacity-50">{hint}</div> : null}
        </div>
    );
}

function readSizeDimensions(size: string) {
    if (size === "auto") return { width: 0, height: 0 };
    const match = size.match(/^(\d+)x(\d+)$/);
    return { width: Number(match?.[1]) || 1280, height: Number(match?.[2]) || 720 };
}
