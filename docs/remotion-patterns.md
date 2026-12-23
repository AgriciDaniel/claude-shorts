# How the Remotion part works

For contributors. Users and Claude do not need this file. It describes `remotion/` with Remotion 4.0.551.
All Remotion packages must have the same exact version: https://www.remotion.dev/docs/version-mismatch.

## One bundle, one browser, many segments

`render.mjs` calls `bundle()` once and `openBrowser()` once. For each segment it calls `selectComposition()`
and then `renderMedia()` with the same `inputProps`.

* `selectComposition()` runs `calculateMetadata` in `Root.tsx`, which sets the length and frame rate of
  that segment. Do not skip it and do not build the composition object by hand.
* The browser belongs to `remotion/`. Remotion looks for it below the current folder, so `render.mjs` changes
  to its own folder first. Else it would download a second one into the user's project.
* Remotion leaves its bundle and copies of the clips in the temp folder. `render.mjs` gives it a folder of its own
  there and removes it at the end, also after Ctrl+C.
* The bundler keeps a cache of about 250 MB in `node_modules/.cache`, so the next render starts seconds sooner. The
  tests set `SHORTS_NO_BUNDLE_CACHE=1` and write nothing there.
* A segment is written to `short_NN.mp4.part.mp4` and gets its name when it is whole.
* `colorSpace: "bt709"` is set because the default of 4.x leaves the file without a color tag.

## Clips come over HTTP

Remotion does not load `file://` paths. `serveClips()` in `clips.mjs` opens a server on 127.0.0.1 with a random port,
only while rendering. It has a fixed list of the clips of this run and answers 404 to every other name. Do
not build a file path from the request. `staticFile()` is only for files in `public/`, such as the fonts.

## Crop

`VideoFrame.tsx` scales the source with CSS so that `crop.w` fills 1080 px, and moves it so that the crop is
visible. No second encoding is needed.

* `cropKeyframes` moves the crop sideways, for screen recordings.
* A crop that does not fill 1920 px in height is placed `FRAMED_TOP` from the top, with black around it.
* Sizes are those a viewer sees, after the rotation note of a phone video.
* `OffthreadVideo` is on purpose: it reads H.265 and needs no CORS headers. For new projects Remotion
  recommends `<Video>` from `@remotion/media`: https://www.remotion.dev/docs/offthreadvideo.

## Captions

`useCaptionPages.ts` turns words into pages with `createTikTokStyleCaptions()` and then fits them to the width.

* That function starts a new page only at a word with a leading space, so each word gets one before the call. Without
  it, all words share one page.
* `durationMs` of a page lasts until the next page begins, also through a pause. We use the end of the last
  word plus 300 ms instead.
* Widths are measured in the browser, so rendering waits until the fonts are loaded (`useFontsReady`).
* A page that is too wide gets a slightly smaller font, else it becomes two pages (`fit`).
* `CaptionBlock.tsx` sets the line breaks. The browser must not add its own.

## Movement

| Where | Setting | Effect |
|---|---|---|
| Bold | spring, mass 1, damping 12, stiffness 200 | From 0, up to 23 percent too large for a moment |
| Bounce | spring, mass 1, damping 8, stiffness 180 | From 70 to about 110 to 100 percent |
| Clean | `interpolate` over 0.2 seconds | Fade |
| Hook | spring, mass 1, damping 14, stiffness 200 | Grows downwards, away from the covered top |

Give times in seconds and multiply by `fps`: the frame rate follows the source (`frameRate.ts`).

## Where numbers live

* Positions and margins: `src/styles/safeZone.ts`, nowhere else.
* Colors: `src/styles/theme.ts`. Fonts: `src/styles/fonts.ts`.
* The form of the props: `src/types.ts`.

Look at a change with Remotion Studio: `cd remotion && npm run preview`. It also listens on your local network, so
stop it when you are done, and do not use it in a network you do not trust.
