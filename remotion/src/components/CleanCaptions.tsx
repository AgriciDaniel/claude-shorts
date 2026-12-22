import { interpolate } from "remotion";
import { CaptionBlock, useCurrentPage } from "./CaptionBlock";
import type { PageOptions } from "../hooks/useCaptionPages";
import { FONT_FAMILY } from "../styles/fonts";
import { CLEAN_THEME } from "../styles/theme";
import type { Caption } from "../types";

const OPTIONS: PageOptions = {
  combineMs: 1500,
  fontSize: 56,
  fontFamily: FONT_FAMILY.inter,
  fontWeight: 700,
  upperCase: false,
};

/**
 * Clean-style captions: Minimal fade-in, white text with subtle shadow,
 * 3-5 words per page for readability.
 *
 * Font: Inter Bold
 * Words per page: 3-5 (1500ms combine window)
 * Animation: Fade-in opacity 0 → 1 over 0.2 seconds
 */
export const CleanCaptions: React.FC<{ captions: Caption[] }> = ({ captions }) => {
  const current = useCurrentPage(captions, OPTIONS);
  if (!current) return null;
  const { page, timeMs, fps, localFrame } = current;

  const opacity = interpolate(localFrame / fps, [0, 0.2], [0, 1], {
    extrapolateRight: "clamp",
  });

  return (
    <CaptionBlock
      page={page}
      options={OPTIONS}
      style={{ opacity }}
      color={(token) =>
        timeMs >= token.fromMs && timeMs < token.toMs ? CLEAN_THEME.activeColor : CLEAN_THEME.textColor
      }
      textShadow={`2px 2px 8px ${CLEAN_THEME.shadowColor}`}
      lineHeight={1.3}
    />
  );
};
