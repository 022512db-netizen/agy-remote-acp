import React from "react";
import { Composition } from "remotion";
import { AgyStoryVideo, TOTAL_FRAMES, VIDEO_FPS, VIDEO_HEIGHT, VIDEO_WIDTH } from "./AgyStoryVideo";

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="AgyStoryVideo"
      component={AgyStoryVideo}
      durationInFrames={TOTAL_FRAMES}
      fps={VIDEO_FPS}
      width={VIDEO_WIDTH}
      height={VIDEO_HEIGHT}
    />
  );
};
