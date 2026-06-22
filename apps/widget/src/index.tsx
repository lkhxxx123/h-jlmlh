// Entry point. Vite IIFE-bundles this as `window.ChatWidget`. Hosts
// invoke it via:
//   <script src=".../chat-widget.js"></script>
//   <script>ChatWidget.mount({ token: "tk_xxx", mount: "floating" });</script>

import { mount } from "./mount";
import type { MountOptions } from "./types";

declare global {
  interface Window {
    ChatWidget: {
      mount: (opts: MountOptions) => { unmount: () => void };
    };
  }
}

window.ChatWidget = { mount };

export { mount };
export type { MountOptions };