import type { CSSProperties } from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import { useCaptionPages, type CaptionPage, type CaptionToken, type PageOptions } from "../hooks/useCaptionPages";
import { CAPTION_BOTTOM } from "../styles/safeZone";
import type { Caption } from "../types";

/** The page on screen now, its number, and the frames since it appeared. */
export const useCurrentPage = (captions: Caption[], options: PageOptions) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const timeMs = (frame / fps) * 1000;
  const pages = useCaptionPages(captions, options);
  const index = pages.findIndex((p) => timeMs >= p.startMs && timeMs < p.endMs);
  if (index < 0) return null;
  const page = pages[index];
  return { page, index, timeMs, fps, localFrame: frame - Math.floor((page.startMs / 1000) * fps) };
};

interface CaptionBlockProps {
  page: CaptionPage;
  options: PageOptions;
  /** Look of the whole page, such as opacity or scale. */
  style: CSSProperties;
  color: (token: CaptionToken) => string;
  textShadow: string;
  lineHeight: number;
}

/** One caption page. The line breaks are already decided, so the browser must not add any. */
export const CaptionBlock: React.FC<CaptionBlockProps> = ({ page, options, style, color, textShadow, lineHeight }) => (
  <div
    // "auto" puts the words of Arabic and Hebrew in their right order.
    dir="auto"
    style={{
      position: "absolute",
      bottom: CAPTION_BOTTOM,
      left: 0,
      right: 0,
      textAlign: "center",
      whiteSpace: "pre",
      fontFamily: options.fontFamily,
      fontWeight: options.fontWeight,
      fontSize: page.fontSize,
      lineHeight,
      textShadow,
      ...style,
    }}
  >
    {page.lines.map((line, i) => (
      <div key={i}>
        {line.map((token, j) => (
          <span key={j} style={{ color: color(token) }}>
            {(j > 0 && token.gap ? " " : "") + token.text}
          </span>
        ))}
      </div>
    ))}
  </div>
);
