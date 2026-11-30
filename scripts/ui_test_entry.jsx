// 仅用于 jsdom 走查脚本：挂真实页面组件，并把全局 DOM/fetch 换成 jsdom 的。
// 放在 scripts/ 而非 src/，确保它不会进生产构建。
import React from "react";
import { createRoot } from "react-dom/client";
import Syncs from "../frontend/src/pages/Syncs";
import Steps from "../frontend/src/pages/Steps";
import Slews from "../frontend/src/pages/Slews";
import Align from "../frontend/src/pages/Align";

const PAGES = { Syncs, Steps, Slews, Align };

export function mount(window, node, name) {
  const Comp = PAGES[name];
  if (!Comp) throw new Error(`未知页面 ${name}`);
  globalThis.window = window;
  globalThis.document = window.document;
  globalThis.Event = window.Event;
  globalThis.MouseEvent = window.MouseEvent;
  window.fetch = globalThis.fetch;
  const root = createRoot(node);
  root.render(React.createElement(Comp));
  return root;
}
