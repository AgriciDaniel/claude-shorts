import { Composition } from "remotion";
import { ShortVideo } from "./ShortVideo";
import { outputFps } from "./frameRate";
import { FRAME_HEIGHT, FRAME_WIDTH } from "./styles/safeZone";
import { ShortVideoPropsSchema } from "./types";

export const Root: React.FC = () => {
  return (
    <>
      <Composition
        id="ShortVideo"
        component={ShortVideo}
        width={FRAME_WIDTH}
        height={FRAME_HEIGHT}
        fps={30}
        durationInFrames={30 * 30}
        schema={ShortVideoPropsSchema}
        defaultProps={{
          clipSrc: "",
          sourceWidth: 1920,
          sourceHeight: 1080,
          crop: { x: 0, y: 0, w: 607, h: 1080 },
          cropKeyframes: [],
          captions: [],
          captionStyle: "bold" as const,
          hookLine1: "",
          hookLine2: "",
          showProgressBar: true,
          durationInSeconds: 30,
          sourceFps: 30,
        }}
        calculateMetadata={({ props }) => {
          const fps = outputFps(props.sourceFps);
          return {
            // The small number keeps 90.0000001 at 90 frames.
            durationInFrames: Math.max(1, Math.ceil(props.durationInSeconds * fps - 0.001)),
            fps,
          };
        }}
      />
    </>
  );
};
