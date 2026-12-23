import { OffthreadVideo, useCurrentFrame, useVideoConfig, interpolate } from "remotion";
import { FRAMED_TOP, FRAME_HEIGHT, FRAME_WIDTH } from "../styles/safeZone";
import type { Crop, CropKeyframe } from "../types";

/**
 * A screen recording shows more than a 9:16 crop, so it does not fill the height.
 * Two pixels less than full is rounding, not a wider crop.
 */
export const isFramed = (crop: Crop): boolean => (crop.h * FRAME_WIDTH) / crop.w < FRAME_HEIGHT - 2;

interface VideoFrameProps {
  clipSrc: string;
  sourceWidth: number;
  sourceHeight: number;
  crop: Crop;
  cropKeyframes?: CropKeyframe[];
}

/**
 * Renders the reframed video using OffthreadVideo + CSS transforms.
 *
 * Supports two modes:
 * 1. Static crop: uses crop.x directly (no keyframes)
 * 2. Animated pan: interpolates crop.x from keyframes (cursor tracking)
 *
 * Strategy: The source video is scaled and positioned so that only the
 * cropped region is visible within the 1080x1920 container. Uses
 * overflow:hidden to clip, and CSS transform to position the crop area.
 */
export const VideoFrame: React.FC<VideoFrameProps> = ({
  clipSrc,
  sourceWidth,
  sourceHeight,
  crop,
  cropKeyframes,
}) => {
  if (!clipSrc) return null;

  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const currentTime = frame / fps;

  // Scale factor: how much to scale source so crop.w fills 1080px
  const scale = FRAME_WIDTH / crop.w;

  // Determine current crop X (animated or static)
  let cropX = crop.x;
  if (cropKeyframes && cropKeyframes.length >= 2) {
    const times = cropKeyframes.map((k) => k.t);
    const xPositions = cropKeyframes.map((k) => k.x);
    cropX = interpolate(currentTime, times, xPositions, {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    });
  }

  // Scaled source dimensions
  const scaledWidth = sourceWidth * scale;
  const scaledHeight = sourceHeight * scale;

  // Offset to position the crop region at (0,0)
  const translateX = -cropX * scale;
  const translateY = -crop.y * scale;

  const framed = isFramed(crop);

  return (
    <div
      style={{
        position: "absolute",
        top: framed ? FRAMED_TOP : 0,
        left: 0,
        width: FRAME_WIDTH,
        height: framed ? crop.h * scale : FRAME_HEIGHT,
        overflow: "hidden",
      }}
    >
      <OffthreadVideo
        src={clipSrc}
        style={{
          position: "absolute",
          width: scaledWidth,
          height: scaledHeight,
          transform: `translate(${translateX}px, ${translateY}px)`,
        }}
      />
    </div>
  );
};
