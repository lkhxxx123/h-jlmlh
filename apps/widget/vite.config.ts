import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  // React's UMD wrapper decides between dev/prod builds at runtime via
  // `process.env.NODE_ENV === "production"`. In a browser there's no
  // `process` global — Vite's default replacement handles some cases
  // but misses the inline reference inside the bundled React copy.
  // Forcing it to the string "production" here drops the dead branch
  // AND removes the `process is not defined` runtime error.
  define: {
    "process.env.NODE_ENV": '"production"',
  },
  build: {
    lib: {
      entry: "src/index.tsx",
      formats: ["iife"],
      name: "ChatWidget",
      fileName: () => "chat-widget.js",
    },
    outDir: "dist",
    // Inline everything into the IIFE so the bundle works standalone
    // from any third-party <script src>. No externals allowed.
    rollupOptions: {
      external: [],
    },
  },
});