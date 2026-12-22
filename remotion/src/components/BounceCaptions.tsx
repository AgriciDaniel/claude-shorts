import { spring } from "remotion";
import { CaptionBlock, useCurrentPage } from "./CaptionBlock";
import type { PageOptions } from "../hooks/useCaptionPages";
import { FONT_FAMILY } from "../styles/fonts";
import { BOUNCE_THEME } from "../styles/theme";
import type { Caption } from "../types";

const OPTIONS: PageOptions = {
  combineMs: 600,
  fontSize: 84,
  fontFamily: FONT_FAMILY.bangers,
  fontWeight: 400,
  upperCase: true,
};

/**
 * Bounce-style captions: Bouncy scale spring, rotating bright colors,
 * 1-2 words per page for maximum impact.
 *
 * Font: Bangers (Google Fonts, OFL)
 * Words per page: 1-2 (600ms combine window)
 * Animation: Scale spring 70% → 110% → 100% {mass:1, damping:8}
 */
export const BounceCaptions: React.FC<{ captions: Caption[] }> = ({ captions }) => {
  const current = useCurrentPage(captions, OPTIONS);
  if (!current) return null;
  const { page, index, fps, localFrame } = current;

  // Bouncy scale spring: starts at 0.7, overshoots to about 1.1, settles at 1.0
  const rawScale = spring({
    frame: localFrame,
    fps,
    config: { mass: 1, damping: 8, stiffness: 180 },
  });

  // Rotating color per page
  const color = BOUNCE_THEME.rotatingColors[index % BOUNCE_THEME.rotatingColors.length];
  const shadow = BOUNCE_THEME.shadowColor;

  return (
    <CaptionBlock
      page={page}
      options={OPTIONS}
      style={{ transform: `scale(${0.7 + rawScale * 0.3})` }}
      color={() => color}
      textShadow={`4px 4px 0 ${shadow}, -4px -4px 0 ${shadow}, 4px -4px 0 ${shadow}, -4px 4px 0 ${shadow}`}
      lineHeight={1.1}
    />
  );
};
