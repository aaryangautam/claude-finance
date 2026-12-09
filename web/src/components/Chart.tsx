import { useEffect, useRef, useState } from "react";
import * as echarts from "echarts/core";
import { BarChart, LineChart, PieChart, SankeyChart, ScatterChart } from "echarts/charts";
import { GridComponent, LegendComponent, MarkLineComponent, TooltipComponent } from "echarts/components";
import { SVGRenderer } from "echarts/renderers";
import type { EChartsCoreOption } from "echarts/core";

echarts.use([BarChart, LineChart, PieChart, SankeyChart, ScatterChart, GridComponent, LegendComponent, MarkLineComponent, TooltipComponent, SVGRenderer]);

export type Colors = {
  text: string; muted: string; line: string; panel: string; accent: string; good: string; warn: string; bad: string; series: string[];
};

function readColors(): Colors {
  const s = getComputedStyle(document.documentElement);
  const v = (n: string) => s.getPropertyValue(n).trim();
  const dark = s.getPropertyValue("color-scheme").includes("dark");
  return {
    text: v("--text"), muted: v("--muted"), line: v("--line"), panel: v("--panel"), accent: v("--accent"),
    good: v("--good"), warn: v("--warn"), bad: v("--bad"),
    series: dark
      ? ["#7c9cf0", "#5cc98a", "#e0a64a", "#c58af0", "#f07a6e", "#5fc6d0", "#d6c35a", "#9a9a94"]
      : ["#2f5fd0", "#1d7a46", "#a3620a", "#7a3fc2", "#b42318", "#11808c", "#8a7a12", "#6b6b66"],
  };
}

/** Re-reads the theme's colors whenever light/dark changes, so charts follow the toggle. */
export function useColors(): Colors {
  const [c, setC] = useState(readColors);
  useEffect(() => {
    const update = () => setC(readColors());
    const mo = new MutationObserver(update);
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    const mq = matchMedia("(prefers-color-scheme: dark)");
    mq.addEventListener("change", update);
    return () => { mo.disconnect(); mq.removeEventListener("change", update); };
  }, []);
  return c;
}

export const fmtUsd = (n: number) => `${n < 0 ? "-" : ""}$${Math.abs(Math.round(n)).toLocaleString("en-US")}`;

type ClickParams = { name?: string; dataType?: string; data?: unknown; seriesName?: string };

export default function Chart({ option, height = 320, onClick }: {
  option: EChartsCoreOption; height?: number; onClick?: (p: ClickParams) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const inst = useRef<echarts.ECharts | null>(null);
  const click = useRef(onClick);
  click.current = onClick;

  useEffect(() => {
    if (!ref.current) return;
    const chart = echarts.init(ref.current, undefined, { renderer: "svg" });
    inst.current = chart;
    chart.on("click", (p) => click.current?.(p as ClickParams));
    const ro = new ResizeObserver(() => chart.resize());
    ro.observe(ref.current);
    return () => { ro.disconnect(); chart.dispose(); inst.current = null; };
  }, []);
  useEffect(() => { inst.current?.setOption(option, true); }, [option]);

  return <div ref={ref} style={{ width: "100%", height, cursor: onClick ? "pointer" : undefined }} />;
}
