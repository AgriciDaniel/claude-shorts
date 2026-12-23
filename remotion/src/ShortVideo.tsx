import { AbsoluteFill } from "remotion";
import { isFramed, VideoFrame } from "./components/VideoFrame";
import { Captions } from "./components/Captions";
import { HookOverlay } from "./components/HookOverlay";
import { ProgressBar } from "./components/ProgressBar";
import { fontFaceCSS, useFontsReady } from "./styles/fonts";
import type { ShortVideoProps } from "./types";

export const ShortVideo: React.FC<ShortVideoProps> = ({
  clipSrc,
  sourceWidth,
  sourceHeight,
  crop,
  cropKeyframes,
  captions,
  captionStyle,
  hookLine1,
  hookLine2,
  showProgressBar,
  durationInSeconds,
}) => {
  const fontsReady = useFontsReady();

  return (
    <AbsoluteFill style={{ backgroundColor: "black" }}>
      {/* Load custom fonts for captions and hook overlay */}
      <style dangerouslySetInnerHTML={{ __html: fontFaceCSS }} />

      {/* Reframed video (cropped and scaled to fill 1080x1920) */}
      <VideoFrame
        clipSrc={clipSrc}
        sourceWidth={sourceWidth}
        sourceHeight={sourceHeight}
        crop={crop}
        cropKeyframes={cropKeyframes}
      />

      {/* Animated captions */}
      {fontsReady && <Captions captions={captions} style={captionStyle} />}

      {/* Hook text overlay (first 3.5 seconds) */}
      {fontsReady && (hookLine1 || hookLine2) && (
        <HookOverlay line1={hookLine1 ?? ""} line2={hookLine2 ?? ""} plate={isFramed(crop)} />
      )}

      {/* Progress bar at bottom */}
      {showProgressBar && (
        <ProgressBar durationInSeconds={durationInSeconds} />
      )}
    </AbsoluteFill>
  );
};
