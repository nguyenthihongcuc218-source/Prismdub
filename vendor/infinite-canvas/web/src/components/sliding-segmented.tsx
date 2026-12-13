"use client";

import { type CSSProperties, type ReactNode } from "react";

import { type CanvasTheme } from "@/lib/canvas-theme";

export const CHIP_MOTION_CLASS = "transition-[background-color,box-shadow,transform,color,-webkit-text-fill-color] duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] active:scale-[0.97]";

export function optionChipClass(active: boolean) {
    return [
        `h-8 rounded-lg px-2 text-xs font-medium ${CHIP_MOTION_CLASS}`,
        active
            ? "bg-stone-100 text-stone-900 shadow-[inset_0_0_0_1px_#d6d3d1] [-webkit-text-fill-color:#1c1917] dark:bg-stone-800 dark:text-stone-100 dark:shadow-[inset_0_0_0_1px_#44403c] dark:[-webkit-text-fill-color:#f5f5f4]"
            : "bg-transparent text-stone-700 shadow-[inset_0_0_0_1px_#e7e5e4] hover:bg-stone-50 [-webkit-text-fill-color:#44403c] dark:text-stone-200 dark:shadow-[inset_0_0_0_1px_#44403c] dark:hover:bg-stone-800/80 dark:[-webkit-text-fill-color:#e7e5e4]",
    ].join(" ");
}

type SegmentOption<T extends string> = { value: T; label: ReactNode };

export function SlidingSegmented<T extends string>({
    options,
    value,
    onChange,
    size = "md",
    className = "",
    trackStyle,
    thumbStyle,
    textColor,
}: {
    options: readonly SegmentOption<T>[] | SegmentOption<T>[];
    value: T;
    onChange: (value: T) => void;
    size?: "sm" | "md";
    className?: string;
    trackStyle?: CSSProperties;
    thumbStyle?: CSSProperties;
    textColor?: string;
}) {
    const index = Math.max(0, options.findIndex((item) => item.value === value));
    const count = Math.max(1, options.length);

    return (
        <div
            className={`relative grid bg-stone-100 dark:bg-stone-800/80 ${size === "sm" ? "rounded-lg p-0.5" : "rounded-[10px] p-0.5"} ${className}`}
            style={{ gridTemplateColumns: `repeat(${count}, minmax(0, 1fr))`, ...trackStyle }}
        >
            <div
                aria-hidden
                className="pointer-events-none absolute top-0.5 bottom-0.5 rounded-md bg-white shadow-[0_1px_2px_rgba(28,25,23,0.10)] transition-transform duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] dark:bg-stone-700"
                style={{
                    width: `calc((100% - 4px) / ${count})`,
                    left: 2,
                    transform: `translateX(${index * 100}%)`,
                    ...thumbStyle,
                }}
            />
            {options.map((item) => {
                const selected = item.value === value;
                return (
                    <button
                        key={item.value}
                        type="button"
                        className={`${size === "sm" ? "h-6 text-[11px]" : "h-8 text-xs"} relative z-[1] rounded-md px-1.5 font-medium transition-[color,opacity,-webkit-text-fill-color] duration-200`}
                        style={{
                            color: textColor || "currentColor",
                            WebkitTextFillColor: textColor || "currentColor",
                            opacity: selected ? 1 : 0.5,
                        }}
                        onMouseDown={(event) => event.stopPropagation()}
                        onClick={() => onChange(item.value)}
                    >
                        {item.label}
                    </button>
                );
            })}
        </div>
    );
}

export function ThemedSlidingSegmented<T extends string>({
    theme,
    ...props
}: {
    theme: CanvasTheme;
    options: readonly SegmentOption<T>[] | SegmentOption<T>[];
    value: T;
    onChange: (value: T) => void;
    size?: "sm" | "md";
    className?: string;
}) {
    return (
        <SlidingSegmented
            {...props}
            textColor={theme.node.text}
            trackStyle={{ background: theme.node.fill, boxShadow: `inset 0 0 0 1px ${theme.node.stroke}` }}
            thumbStyle={{ background: theme.node.panel, boxShadow: "0 1px 2px rgba(28,25,23,0.10)" }}
        />
    );
}
