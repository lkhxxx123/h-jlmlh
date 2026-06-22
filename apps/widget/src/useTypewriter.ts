"use client";
import { useCallback, useEffect, useRef, useState } from "react";

// Fixed reveal rate, characters per second. Matches the PC side's
// typewriter cadence (``apps/web/lib/hooks/useChat.ts``) so the
// widget feels consistent with the in-app chat. Upstream sends
// deltas in bursts (~90 chars/sec); without this buffer the bubble
// renders everything at once and looks like a static reveal.
const CHARS_PER_SEC = 60;

export interface TypewriterHandle {
  /** Append a new upstream text chunk (called from the delta SSE handler). */
  append: (chunk: string) => void;
  /** Drop everything (e.g. error or abort). */
  reset: () => void;
  /**
   * Read the upstream's full accumulated text (not the animated prefix).
   * Used at turn end to persist the final content into the messages
   * state, so history reload / page refresh shows the complete answer.
   */
  getTarget: () => string;
}

/**
 * Returns a tuple ``[displayed, controls]`` where ``displayed`` is the
 * currently revealed prefix of the accumulated target text.
 *
 * The hook buffers bursty SSE deltas into a ref and reveals characters
 * at a fixed rate via ``requestAnimationFrame``. Decouples the visual
 * typewriter from the upstream delivery rate so widget chat bubbles
 * animate at the same cadence as the PC-side chat instead of snapping
 * to the full text on each chunk.
 */
export function useTypewriter(): [string, TypewriterHandle] {
  const [displayed, setDisplayed] = useState("");
  const targetRef = useRef("");
  const displayedLenRef = useRef(0);
  const rafRef = useRef<number | null>(null);

  const cancel = useCallback(() => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
  }, []);

  useEffect(() => () => cancel(), [cancel]);

  const tick = useCallback(() => {
    if (rafRef.current !== null) return;  // already running
    let lastTime = -1;
    let accrued = 0;
    const step = (now: number) => {
      if (lastTime < 0) lastTime = now;
      const dt = now - lastTime;
      lastTime = now;

      const target = targetRef.current;
      const cur = displayedLenRef.current;
      if (cur >= target.length) {
        rafRef.current = null;
        return;
      }
      accrued += (dt * CHARS_PER_SEC) / 1000;
      const reveal = Math.floor(accrued);
      accrued -= reveal;
      if (reveal > 0) {
        const nextLen = Math.min(target.length, cur + reveal);
        displayedLenRef.current = nextLen;
        setDisplayed(target.slice(0, nextLen));
      }
      rafRef.current = requestAnimationFrame(step);
    };
    rafRef.current = requestAnimationFrame(step);
  }, []);

  return [
    displayed,
    {
      append(chunk: string) {
        targetRef.current += chunk;
        tick();
      },
      reset() {
        cancel();
        targetRef.current = "";
        displayedLenRef.current = 0;
        setDisplayed("");
      },
      getTarget() {
        return targetRef.current;
      },
    },
  ];
}