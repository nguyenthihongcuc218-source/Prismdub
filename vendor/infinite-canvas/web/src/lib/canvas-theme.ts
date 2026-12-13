export type CanvasColorTheme = "light" | "dark";
export type CanvasBackgroundMode = "dots" | "lines" | "blank";

export const canvasThemes = {
    light: {
        canvas: {
            background: "#fafaf8",
            dot: "rgba(19,19,21,.22)",
            line: "rgba(19,19,21,.10)",
            selectionStroke: "#131315",
            selectionFill: "rgba(19,19,21,.06)",
        },
        node: {
            label: "#5c5c62",
            fill: "#f3f3ef",
            panel: "#ffffff",
            stroke: "#e6e6e1",
            activeStroke: "#131315",
            placeholder: "#8a8a90",
            text: "#131315",
            muted: "#6b6b70",
            faint: "#a8a8ae",
        },
        toolbar: {
            panel: "rgba(250,250,248,.96)",
            border: "#e6e6e1",
            item: "#5c5c62",
            itemHover: "#f3f3ef",
            activeBg: "#131315",
            activeText: "#fafaf8",
        },
    },
    dark: {
        canvas: {
            background: "#181715",
            dot: "rgba(245,245,244,.24)",
            line: "rgba(245,245,244,.10)",
            selectionStroke: "#fafaf9",
            selectionFill: "rgba(250,250,249,.10)",
        },
        node: {
            label: "#d6d3d1",
            fill: "#292524",
            panel: "#1f1d1a",
            stroke: "#44403c",
            activeStroke: "#fafaf9",
            placeholder: "#a8a29e",
            text: "#f5f5f4",
            muted: "#d6d3d1",
            faint: "#78716c",
        },
        toolbar: {
            panel: "rgba(31,29,26,.96)",
            border: "#44403c",
            item: "#d6d3d1",
            itemHover: "#292524",
            activeBg: "#3a3631",
            activeText: "#f5f5f4",
        },
    },
} as const;

export type CanvasTheme = (typeof canvasThemes)[CanvasColorTheme];
