import React from "react";
import { AbsoluteFill, Audio, staticFile } from "remotion";
import { linearTiming, TransitionSeries } from "@remotion/transitions";
import { fade } from "@remotion/transitions/fade";
import { Scene1Pain } from "./scenes/Scene1Pain";
import { Scene2Hope } from "./scenes/Scene2Hope";
import { Scene3Arch } from "./scenes/Scene3Arch";
import { Scene4Denoise } from "./scenes/Scene4Denoise";
import { Scene5Dashboard } from "./scenes/Scene5Dashboard";
import { Scene6Outro } from "./scenes/Scene6Outro";

export const VIDEO_WIDTH = 1920;
export const VIDEO_HEIGHT = 1080;
export const VIDEO_FPS = 30;

const TRANSITION_FRAMES = 15;
const SCENE_DURATIONS = {
  pain: 345, // 0.0s - 11.5s
  hope: 360, // 11.0s - 23.0s (aligned with 11.0s dawn chord)
  arch: 330, // 22.5s - 33.5s (aligned with 22.5s pulse beat)
  denoise: 345, // 33.0s - 44.5s (laser chime hits local 5.2s = global 38.2s)
  dashboard: 285, // 44.0s - 53.5s
  outro: 210, // 53.0s - 60.0s (aligned with Cmaj9 fadeout)
};

// 345 + 360 + 330 + 345 + 285 + 210 - 5 * 15 = 1800 frames = 60.0 seconds
export const TOTAL_FRAMES =
  SCENE_DURATIONS.pain +
  SCENE_DURATIONS.hope +
  SCENE_DURATIONS.arch +
  SCENE_DURATIONS.denoise +
  SCENE_DURATIONS.dashboard +
  SCENE_DURATIONS.outro -
  5 * TRANSITION_FRAMES;

export const AgyStoryVideo: React.FC = () => {
  return (
    <AbsoluteFill style={{ backgroundColor: "#060A14" }}>
      <Audio src={staticFile("bgm.mp3")} volume={0.92} />
      <TransitionSeries>
        <TransitionSeries.Sequence durationInFrames={SCENE_DURATIONS.pain}>
          <Scene1Pain />
        </TransitionSeries.Sequence>

        <TransitionSeries.Transition
          presentation={fade()}
          timing={linearTiming({ durationInFrames: TRANSITION_FRAMES })}
        />

        <TransitionSeries.Sequence durationInFrames={SCENE_DURATIONS.hope}>
          <Scene2Hope />
        </TransitionSeries.Sequence>

        <TransitionSeries.Transition
          presentation={fade()}
          timing={linearTiming({ durationInFrames: TRANSITION_FRAMES })}
        />

        <TransitionSeries.Sequence durationInFrames={SCENE_DURATIONS.arch}>
          <Scene3Arch />
        </TransitionSeries.Sequence>

        <TransitionSeries.Transition
          presentation={fade()}
          timing={linearTiming({ durationInFrames: TRANSITION_FRAMES })}
        />

        <TransitionSeries.Sequence durationInFrames={SCENE_DURATIONS.denoise}>
          <Scene4Denoise />
        </TransitionSeries.Sequence>

        <TransitionSeries.Transition
          presentation={fade()}
          timing={linearTiming({ durationInFrames: TRANSITION_FRAMES })}
        />

        <TransitionSeries.Sequence durationInFrames={SCENE_DURATIONS.dashboard}>
          <Scene5Dashboard />
        </TransitionSeries.Sequence>

        <TransitionSeries.Transition
          presentation={fade()}
          timing={linearTiming({ durationInFrames: TRANSITION_FRAMES })}
        />

        <TransitionSeries.Sequence durationInFrames={SCENE_DURATIONS.outro}>
          <Scene6Outro />
        </TransitionSeries.Sequence>
      </TransitionSeries>
    </AbsoluteFill>
  );
};
