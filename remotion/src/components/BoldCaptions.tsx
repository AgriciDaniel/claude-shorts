import { spring } from "remotion";
import { CaptionBlock, useCurrentPage } from "./CaptionBlock";
import type { PageOptions } from "../hooks/useCaptionPages";
import { FONT_FAMILY } from "../styles/fonts";
import { BOLD_THEME } from "../styles/theme";
import type { Caption } from "../types";

const OPTIONS: PageOptions = {
  combineMs: 800,
  fontSize: 72,
  fontFamily: FONT_FAMILY.montserrat,
  fontWeight: 800,
  upperCase: true,
};

/**
 * Bold-style captions: ALL CAPS, pop-in spring animation,
 * yellow highlight on the currently active word.
 *
 * Font: Montserrat Bold
 * Words per page: 2-3 (800ms combine window)
 * Animation: Pop-in spring {mass:1, damping:12, stiffness:200}
 */
export const BoldCaptions: React.FC<{ captions: Caption[] }> = ({ captions }) => {
  const current = useCurrentPage(captions, OPTIONS);
  if (!current) return null;
  const { page, timeMs, fps, localFrame } = current;

  const scale = spring({
    frame: localFrame,
    fps,
    config: { mass: 1, damping: 12, stiffness: 200 },
  });
  const shadow = BOLD_THEME.shadowColor;

  return (
    <CaptionBlock
      page={page}
      options={OPTIONS}
      style={{ transform: `scale(${scale})` }}
      color={(token) =>
        timeMs >= token.fromMs && timeMs < token.toMs ? BOLD_THEME.activeColor : BOLD_THEME.textColor
      }
      textShadow={`3px 3px 0 ${shadow}, -3px -3px 0 ${shadow}, 3px -3px 0 ${shadow}, -3px 3px 0 ${shadow}`}
      lineHeight={1.2}
    />
  );
};
