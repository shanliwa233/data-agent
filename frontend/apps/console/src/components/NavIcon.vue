<script setup lang="ts">
/** 内联 SVG 图标：路径与原型 `I` 表一一对应，禁止混用 emoji。 */
interface Shape {
  tag: "path" | "circle" | "rect" | "ellipse";
  attrs: Record<string, string | number>;
}

const ICONS: Record<string, Shape[]> = {
  grid: [
    { tag: "rect", attrs: { x: 3, y: 3, width: 7, height: 7 } },
    { tag: "rect", attrs: { x: 14, y: 3, width: 7, height: 7 } },
    { tag: "rect", attrs: { x: 3, y: 14, width: 7, height: 7 } },
    { tag: "rect", attrs: { x: 14, y: 14, width: 7, height: 7 } },
  ],
  chat: [{ tag: "path", attrs: { d: "M21 15a2 2 0 01-2 2H7l-4 4V5a2 2 0 012-2h14a2 2 0 012 2z" } }],
  chart: [
    { tag: "path", attrs: { d: "M3 3v18h18" } },
    { tag: "path", attrs: { d: "M18 17V9M13 17V5M8 17v-3" } },
  ],
  clock: [
    { tag: "circle", attrs: { cx: 12, cy: 12, r: 9 } },
    { tag: "path", attrs: { d: "M12 7v5l3 2" } },
  ],
  db: [
    { tag: "ellipse", attrs: { cx: 12, cy: 5, rx: 9, ry: 3 } },
    { tag: "path", attrs: { d: "M3 5v14c0 1.7 4 3 9 3s9-1.3 9-3V5M3 12c0 1.7 4 3 9 3s9-1.3 9-3" } },
  ],
  layers: [
    { tag: "path", attrs: { d: "M12 2L2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5" } },
  ],
  book: [
    { tag: "path", attrs: { d: "M4 19.5A2.5 2.5 0 016.5 17H20" } },
    { tag: "path", attrs: { d: "M6.5 2H20v20H6.5A2.5 2.5 0 014 19.5v-15A2.5 2.5 0 016.5 2z" } },
  ],
  gear: [
    { tag: "circle", attrs: { cx: 12, cy: 12, r: 3 } },
    {
      tag: "path",
      attrs: {
        d:
          "M19.4 15a1.7 1.7 0 00.3 1.9l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-2.9 1.2V21a2 2 0 11-4 0v-.1A1.7 1.7 0 007 19.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1A1.7 1.7 0 003 15a2 2 0 010-4 1.7 1.7 0 001.2-2.9L4 8a2 2 0 112.8-2.8l.1.1A1.7 1.7 0 009 4.7V4a2 2 0 114 0v.1A1.7 1.7 0 0015.9 5l.1-.1A2 2 0 1118.8 8l-.1.1A1.7 1.7 0 0021 11a2 2 0 010 4z",
      },
    },
  ],
  users: [
    { tag: "path", attrs: { d: "M17 21v-2a4 4 0 00-4-4H5a4 4 0 00-4 4v2" } },
    { tag: "circle", attrs: { cx: 9, cy: 7, r: 4 } },
    { tag: "path", attrs: { d: "M23 21v-2a4 4 0 00-3-3.9" } },
  ],
  shield: [{ tag: "path", attrs: { d: "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" } }],
  key: [
    { tag: "circle", attrs: { cx: 7.5, cy: 15.5, r: 4.5 } },
    { tag: "path", attrs: { d: "M10.7 12.3L21 2M17 6l3 3M14 9l3 3" } },
  ],
  book2: [
    {
      tag: "path",
      attrs: { d: "M2 3h6a4 4 0 014 4v14a3 3 0 00-3-3H2zM22 3h-6a4 4 0 00-4 4v14a3 3 0 013-3h7z" },
    },
  ],
  eye: [
    { tag: "path", attrs: { d: "M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" } },
    { tag: "circle", attrs: { cx: 12, cy: 12, r: 3 } },
  ],
  bolt: [{ tag: "path", attrs: { d: "M13 2L3 14h9l-1 8 10-12h-9l1-8z" } }],
  check: [{ tag: "path", attrs: { d: "M20 6L9 17l-5-5" } }],
  plus: [{ tag: "path", attrs: { d: "M12 5v14M5 12h14" } }],
  search: [
    { tag: "circle", attrs: { cx: 11, cy: 11, r: 7 } },
    { tag: "path", attrs: { d: "M21 21l-4.3-4.3" } },
  ],
  build: [{ tag: "path", attrs: { d: "M3 21h18M5 21V7l7-4 7 4v14M9 21v-6h6v6" } }],
  flow: [
    { tag: "rect", attrs: { x: 3, y: 3, width: 7, height: 7, rx: 1 } },
    { tag: "rect", attrs: { x: 14, y: 14, width: 7, height: 7, rx: 1 } },
    { tag: "path", attrs: { d: "M10 6.5h4a3 3 0 013 3V14" } },
  ],
  logout: [{ tag: "path", attrs: { d: "M9 21H5a2 2 0 01-2-2V5a2 2 0 012-2h4M16 17l5-5-5-5M21 12H9" } }],
  home: [{ tag: "path", attrs: { d: "M3 10.5L12 3l9 7.5V20a1 1 0 01-1 1h-5v-6H10v6H4a1 1 0 01-1-1z" } }],
  user: [
    { tag: "circle", attrs: { cx: 12, cy: 8, r: 4 } },
    { tag: "path", attrs: { d: "M4 21v-1a6 6 0 016-6h4a6 6 0 016 6v1" } },
  ],
  pulse: [{ tag: "path", attrs: { d: "M3 12h4l3-8 4 16 3-8h4" } }],
  term: [{ tag: "path", attrs: { d: "M4 17l6-5-6-5M12 19h8" } }],
  server: [
    { tag: "rect", attrs: { x: 3, y: 4, width: 18, height: 6.5, rx: 1.5 } },
    { tag: "rect", attrs: { x: 3, y: 13.5, width: 18, height: 6.5, rx: 1.5 } },
    { tag: "path", attrs: { d: "M7 7.2h.01M7 16.7h.01" } },
  ],
  gauge: [
    { tag: "circle", attrs: { cx: 12, cy: 12, r: 9 } },
    { tag: "path", attrs: { d: "M12 12l4-4" } },
  ],
};

withDefaults(defineProps<{ name: string; size?: number }>(), { size: 15 });
</script>

<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="1.7"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
  >
    <component
      :is="shape.tag"
      v-for="(shape, index) in ICONS[name] ?? []"
      :key="index"
      v-bind="shape.attrs"
    />
  </svg>
</template>
