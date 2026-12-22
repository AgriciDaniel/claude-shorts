import { useCurrentFrame, useVideoConfig, spring, interpolate } from "remotion";
import { STARTS_NO_SPACE } from "../hooks/useCaptionPages";
import { FONT_FAMILY } from "../styles/fonts";
import { HOOK_TOP, TEXT_SIDE, TEXT_WIDTH } from "../styles/safeZone";
import { measureWith, type Font } from "../styles/measure";

interface HookOverlayProps {
  line1: string;
  line2: string;
  /** A dark plate behind the text, for screen recordings with small text of their own. */
  plate: boolean;
}

const PLATE_SIDE = 28;

const LINE1: Font = { fontFamily: FONT_FAMILY.montserrat, fontSize: 48, fontWeight: 800 };
const LINE2: Font = { fontFamily: FONT_FAMILY.inter, fontSize: 32, fontWeight: 700 };

/** The font size at which a text takes at most this many rows and no word is wider than the text area. */
const fitSize = (text: string, font: Font, rows: number): number => {
  const measure = measureWith(font);
  const widest = Math.max(1, ...text.split(/\s+/).filter((w) => !STARTS_NO_SPACE.test(w)).map(measure));
  // Rows are never quite full, because words move to the next one whole.
  const room = Math.min(1, TEXT_WIDTH / widest, (0.85 * rows * TEXT_WIDTH) / Math.max(1, measure(text)));
  return Math.floor(font.fontSize * room);
};

/**
 * Hook text overlay shown in the first 3.5 seconds.
 * Line 1: Large white text (main hook)
 * Line 2: Smaller cyan text (subtitle/context)
 *
 * Animation: Spring pop-in at 0.3s, fade-out at 3.0s
 */
export const HookOverlay: React.FC<HookOverlayProps> = ({ line1, line2, plate }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const currentTimeSec = frame / fps;

  // Only show between 0.3s and 3.5s
  if (currentTimeSec < 0.3 || currentTimeSec > 3.5) return null;

  const enterFrame = Math.max(0, frame - Math.floor(0.3 * fps));

  // Pop-in spring
  const scale = spring({
    frame: enterFrame,
    fps,
    config: { mass: 1, damping: 14, stiffness: 200 },
  });

  // Fade-out starting at 3.0s
  const opacity = interpolate(
    currentTimeSec,
    [3.0, 3.5],
    [1, 0],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
  );

  return (
    <div
      style={{
        position: "absolute",
        top: HOOK_TOP,
        left: TEXT_SIDE - PLATE_SIDE,
        right: TEXT_SIDE - PLATE_SIDE,
        width: "fit-content",
        margin: "0 auto",
        padding: plate ? `16px ${PLATE_SIDE}px 20px` : `0 ${PLATE_SIDE}px`,
        borderRadius: 20,
        backgroundColor: plate ? "rgba(0, 0, 0, 0.72)" : "transparent",
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: 8,
        opacity,
        transform: `scale(${scale})`,
        // The pop-in grows downwards, so it never enters the area the apps cover.
        transformOrigin: "top center",
        overflowWrap: "anywhere",
        textWrap: "balance",
      }}
    >
      {line1 && (
        <div
          dir="auto"
          style={{
            ...LINE1,
            fontSize: fitSize(line1, LINE1, 3),
            color: "white",
            textShadow: "3px 3px 0 black, -3px -3px 0 black, 3px -3px 0 black, -3px 3px 0 black",
            textAlign: "center",
            lineHeight: 1.2,
          }}
        >
          {line1}
        </div>
      )}
      {line2 && (
        <div
          dir="auto"
          style={{
            ...LINE2,
            fontSize: fitSize(line2, LINE2, 2),
            color: "#00BFFF",
            textShadow: "2px 2px 0 black, -2px -2px 0 black, 2px -2px 0 black, -2px 2px 0 black",
            textAlign: "center",
            lineHeight: 1.3,
          }}
        >
          {line2}
        </div>
      )}
    </div>
  );
};
