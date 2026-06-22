// Three mount strategies + Shadow DOM isolation.
//
// Why Shadow DOM: third-party pages have arbitrary CSS that will
// stomp on plain class selectors. Shadow DOM scopes our styles to
// the widget root only.
//
// Why no Tailwind: the in-app ChatPanel uses raw CSS classes (e.g.
// .chw-root) that we hand-define inside the shadow root below.

import { createRoot, type Root } from "react-dom/client";
import { ChatPanel } from "./ChatPanel";
import { MessageCircle } from "./icons";
import { WidgetClient } from "./api";
import { getVisitorId } from "./visitor";
import type { MountOptions } from "./types";

const WIDGET_CSS = `
  .chw-host-floating { position: fixed; bottom: 20px; right: 20px; z-index: 2147483647; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", sans-serif; }
  .chw-host-inline { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", sans-serif; }
  .chw-host-mobile { position: fixed; inset: 0; z-index: 2147483647; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", sans-serif; }
  .chw-bubble { width: 56px; height: 56px; border-radius: 50%; background: #2563eb; color: white; border: none; box-shadow: 0 4px 12px rgba(0,0,0,0.15); display: flex; align-items: center; justify-content: center; cursor: pointer; }
  .chw-bubble:hover { background: #1d4ed8; }
  .chw-panel-floating { position: fixed; bottom: 84px; right: 20px; width: 380px; height: 560px; max-height: calc(100vh - 110px); background: white; border-radius: 12px; box-shadow: 0 8px 32px rgba(0,0,0,0.18); overflow: hidden; display: flex; flex-direction: column; z-index: 2147483647; }
  .chw-panel-inline { width: 100%; height: 100%; min-height: 400px; display: flex; flex-direction: column; }
  .chw-panel-mobile { position: fixed; inset: 0; background: white; display: flex; flex-direction: column; }
`;

interface MountedHandle {
  unmount: () => void;
}

export function mount(opts: MountOptions): MountedHandle {
  const apiBase = (opts.apiBase ?? window.location.origin).replace(/\/+$/, "");
  const client = new WidgetClient({
    apiBase,
    token: opts.token,
    visitorId: getVisitorId(),
  });
  // Build marker — surfaces in browser console so cache-vs-fresh triage
  // is one glance away. Bump when widget runtime behavior changes.
  // eslint-disable-next-line no-console
  console.info("[chat-widget] build=2026-06-22-typewriter");

  const host = document.createElement("div");
  host.className = `chw-host-${opts.mount ?? "floating"}`;
  document.body.appendChild(host);

  const shadow = host.attachShadow({ mode: "open" });
  const style = document.createElement("style");
  style.textContent = WIDGET_CSS;
  shadow.appendChild(style);

  const root = document.createElement("div");
  // Mount into the shadow root so React renders inside it.
  shadow.appendChild(root);

  let reactRoot: Root | null = null;
  let mode: "bubble" | "panel" = opts.initialOpen ? "panel" : "bubble";

  function render() {
    if (!reactRoot) reactRoot = createRoot(root);
    reactRoot.render(
      mode === "bubble"
        ? <Bubble onClick={() => { mode = "panel"; render(); }} />
        : <Panel client={client} greeting={opts.greeting} onClose={() => {
            if (opts.mount === "mobile") {
              // Mobile mode: closing the panel hides the whole host.
              unmount();
            } else {
              mode = "bubble"; render();
            }
          }} />,
    );
  }
  render();

  function unmount() {
    reactRoot?.unmount();
    host.remove();
  }
  return { unmount };
}

function Bubble({ onClick }: { onClick: () => void }) {
  return (
    <button className="chw-bubble" onClick={onClick} aria-label="打开聊天">
      <MessageCircle />
    </button>
  );
}

function Panel({
  client, greeting, onClose,
}: {
  client: WidgetClient;
  greeting?: string;
  onClose: () => void;
}) {
  return (
    <div className="chw-panel-floating">
      <div className="flex-1 overflow-hidden">
        {/* The actual chat UI — it manages its own scrolling region. */}
        <div style={{ height: "100%" }}>
          <ChatPanel client={client} greeting={greeting} onClose={onClose} />
        </div>
      </div>
    </div>
  );
}