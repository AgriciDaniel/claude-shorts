#!/usr/bin/env node
/**
 * Render every segment of a run with captions, hook text and progress bar.
 *
 * Bundles the Remotion project once, opens one Chrome, then renders one segment
 * after the other. HELP below lists the options.
 *
 * Result as JSON on stdout, progress and errors as JSON lines on stderr.
 * Exit codes: 0 every segment was rendered, 1 something failed, 2 usage.
 */
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";
import { captionsFor, centerCrop, probeClip, run, serveClips } from "./clips.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SCRIPTS = path.join(HERE, "..", "scripts");
const SETUP = `bash "${path.resolve(HERE, "..", "setup.sh")}"`;
const STYLES = ["bold", "bounce", "clean"];

const HELP = `Usage: node render.mjs --run RUN_DIR [--style STYLE]
       node render.mjs --segments FILE --reframe FILE --captions FILE --clips-dir DIR --output-dir DIR [--style STYLE]

  --run DIR         run folder; fills in all paths and writes render/short_NN.mp4
  --style NAME      bold, bounce or clean (default: "style" in the segments file)
  --segments FILE   segments JSON, when there is no run folder
  --reframe FILE    crops from compute_reframe.py; a clip without one gets the middle
  --captions FILE   transcript JSON with "captions"
  --clips-dir DIR   folder with clip_NN.mp4
  --output-dir DIR  where the shorts go
  --help            show this text

Exit codes: 0 every segment was rendered, 1 something failed, 2 usage.`;

const say = (data) => console.error(JSON.stringify(data));

/** An error whose text is meant for the user. */
class Stop extends Error {
  constructor(message, code = 1) {
    super(message);
    this.code = code;
  }
}
const usage = (message) => new Stop(`${message}. See: node render.mjs --help`, 2);

function readArgs() {
  const names = ["run", "style", "segments", "reframe", "captions", "clips-dir", "output-dir"];
  let args;
  try {
    ({ values: args } = parseArgs({
      options: { help: { type: "boolean" }, ...Object.fromEntries(names.map((n) => [n, { type: "string" }])) },
    }));
  } catch (err) {
    throw usage(err.message.split("\n")[0].replace(/\.$/, ""));
  }
  if (args.help) return args;
  for (const [name, value] of Object.entries(args)) {
    if (value === "") throw usage(`--${name} needs a value`);
  }
  const files = names.slice(2);
  if (args.run) {
    const extra = files.filter((n) => args[n]);
    if (extra.length) throw usage(`--run already knows all paths. Leave out --${extra.join(", --")}`);
  } else {
    const missing = files.filter((n) => !args[n]);
    if (missing.length) throw usage(`Give --run RUN_DIR, or also give --${missing.join(", --")}`);
  }
  if (args.style) checkStyle(args.style, "--style");
  return args;
}

function checkStyle(style, where) {
  if (!STYLES.includes(style)) throw usage(`${where}: unknown style ${JSON.stringify(style)}. Use ${STYLES.join(", ")}`);
  return style;
}

/** Absolute paths, so that a later change of folder does not matter. */
async function findPaths(args) {
  if (!args.run) {
    return {
      segments: path.resolve(args.segments),
      reframe: path.resolve(args.reframe),
      captions: path.resolve(args.captions),
      clips: path.resolve(args["clips-dir"]),
      output: path.resolve(args["output-dir"]),
    };
  }
  let found;
  try {
    const { stdout } = await run("bash",
      [path.join(SCRIPTS, "py.sh"), path.join(SCRIPTS, "shorts_run.py"), "show", path.resolve(args.run)], { timeout: 60_000 });
    found = JSON.parse(stdout);
  } catch (err) {
    const text = (err.stderr || err.message).trim();
    let message = text;
    try {
      message = JSON.parse(text).error;
    } catch {
      // py.sh itself writes plain text.
    }
    throw new Stop(message);
  }
  const cleaned = fs.existsSync(found.transcript_cleaned);
  if (!cleaned) say({ note: "transcript_cleaned.json is not there, so the captions come from transcript.json as it was heard" });
  return {
    segments: found.snapped,
    reframe: found.reframe,
    captions: cleaned ? found.transcript_cleaned : found.transcript,
    clips: found.clips,
    output: found.render,
    input: found.input,
  };
}

function readJson(file, madeBy) {
  let text;
  try {
    text = fs.readFileSync(file, "utf-8");
  } catch (err) {
    throw new Stop(err.code === "ENOENT" ? `${file} is not there yet. Run ${madeBy} first` : `Cannot read ${file}: ${err.message}`);
  }
  try {
    const data = JSON.parse(text);
    if (data && typeof data === "object") return data;
  } catch {
    // Same message as for a file that holds only a number or a text.
  }
  throw new Stop(`${file} is not usable JSON. Run ${madeBy} again`);
}

/** Refuse before anything is written: a render never replaces the source, or without --run any file. */
function checkOutputs(outputs, input) {
  const id = (file) => {
    const { dev, ino } = fs.statSync(file, { bigint: true });
    return `${dev}:${ino}`;
  };
  for (const file of outputs.flatMap((output) => [output, `${output}.part.mp4`])) {
    if (!fs.lstatSync(file, { throwIfNoEntry: false })) continue;
    if (!input) throw new Stop(`${file} is there already. Nothing was rendered. Use another --output-dir, or move that file away`);
    if (fs.existsSync(file) && fs.existsSync(input) && id(file) === id(input)) {
      throw new Stop(`${file} is the source video. Nothing was rendered. Start again with: shorts_run.py new`);
    }
  }
}

/** Everything a segment needs, or an error that says why it cannot be rendered. */
async function prepare(segment, name, clip, reframe, captions, needsReframe) {
  const { start, end } = segment;
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) {
    throw new Error('"start" and "end" must be seconds, with the end after the start. Run snap_boundaries.py again');
  }
  if (!fs.existsSync(clip)) throw new Error(`${clip} is not there. Run extract_clips.py first`);

  // Reading every clip here gives a plain message for a broken one, before the browser starts.
  const probed = await probeClip(clip);

  const size = /^(\d+)x(\d+)$/.exec(reframe.source_resolution ?? "")?.slice(1).map(Number)
    ?? [probed.width, probed.height];
  let { crop } = reframe;
  if (needsReframe && !(crop && reframe.source_resolution)) {
    throw new Error(`reframe.json has no crop for ${name}. Run compute_reframe.py first`);
  }
  if (!crop) {
    crop = centerCrop(...size);
    say({ warning: `No crop for ${name}, so the middle of the picture is used` });
  }
  return {
    sourceWidth: size[0],
    sourceHeight: size[1],
    sourceFps: reframe.source_fps || probed.fps,
    crop,
    cropKeyframes: reframe.crop_keyframes ?? [],
    captions: captionsFor(captions, start, end),
    hookLine1: String(segment.hook_line1 ?? ""),
    hookLine2: String(segment.hook_line2 ?? ""),
    showProgressBar: true,
    durationInSeconds: end - start,
  };
}

/** Load Remotion, and its browser if that is missing. Both live in this folder. */
async function loadRemotion() {
  let remotion;
  try {
    remotion = { ...(await import("@remotion/bundler")), ...(await import("@remotion/renderer")) };
  } catch (err) {
    if (err.code !== "ERR_MODULE_NOT_FOUND") throw err;
    throw new Stop(`The Remotion packages are missing. Run: ${SETUP}`);
  }
  let told = false;
  try {
    await remotion.ensureBrowser({
      logLevel: "error",
      onBrowserDownload: () => ({
        version: null,
        onProgress: ({ alreadyAvailable, totalSizeInBytes }) => {
          if (told || alreadyAvailable) return;
          told = true;
          const size = totalSizeInBytes ? ` (${Math.round(totalSizeInBytes / 1e6)} MB)` : "";
          say({ note: `Downloading the browser that Remotion renders with${size}, once, into ${HERE}` });
        },
      }),
    });
  } catch (err) {
    throw new Stop(`The browser for rendering could not be downloaded (${err.message}). Check the internet connection, then run: ${SETUP}`);
  }
  return remotion;
}

/** Remove a file or folder. A program that was ended a moment ago may still write there, so look and try again. */
function remove(file) {
  for (let attempt = 1; attempt <= 40; attempt++) {
    try {
      fs.rmSync(file, { recursive: true, force: true });
    } catch (err) {
      if (attempt === 40) say({ warning: `Could not remove ${file}: ${err.message}` });
    }
    if (!fs.existsSync(file)) return;
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 50);
  }
}

async function renderAll(jobs, results, failed) {
  const { bundle, openBrowser, renderMedia, selectComposition } = await loadRemotion();
  // Remotion leaves its bundle and copies of the clips in the temp folder. In a folder
  // of their own they can all be removed at the end.
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), "shorts-render-"));
  for (const name of ["TMPDIR", "TEMP", "TMP"]) process.env[name] = temp;
  const leftovers = new Set([temp]);
  const clean = () => leftovers.forEach(remove);
  process.on("exit", clean);
  // Without these, a stopped program leaves its files: Node does not run "exit" for a signal.
  for (const [signal, code] of [["SIGINT", 130], ["SIGTERM", 143], ["SIGHUP", 129]]) {
    process.once(signal, () => process.exit(code));
  }

  let server, browser;
  try {
    say({ action: "bundle", status: "starting" });
    // The bundler's cache in node_modules/.cache makes the next render start seconds sooner. The tests go without it.
    const serveUrl = await bundle({
      entryPoint: path.join(HERE, "src/index.ts"),
      enableCaching: !process.env.SHORTS_NO_BUNDLE_CACHE,
    });
    server = await serveClips(new Map(jobs.map((job) => [job.clipName, job.clip])));
    browser = await openBrowser("chrome", { logLevel: "error" });
    // After Ctrl+C, Remotion ends the browser in an "exit" listener of its own. Ours must come
    // after it: a browser that still writes makes the removal stop halfway.
    process.off("exit", clean);
    process.on("exit", clean);

    for (const { segment, clipName, output, inputProps } of jobs) {
      const props = { ...inputProps, clipSrc: `${server.url}/${clipName}` };
      const options = { serveUrl, inputProps: props, puppeteerInstance: browser, logLevel: "error" };
      // The name says that it is unfinished; only a whole file gets the real name.
      const part = `${output}.part.mp4`;
      leftovers.add(part);
      const duration = Number(props.durationInSeconds.toFixed(2));
      say({ action: "render", segment, status: "starting", duration_sec: duration });

      // A second try, because the browser sometimes fails once under load.
      for (let attempt = 1; attempt <= 2; attempt++) {
        try {
          const began = Date.now();
          fs.rmSync(part, { force: true });
          // selectComposition gives the length and frame rate of this segment.
          const composition = await selectComposition({ ...options, id: "ShortVideo" });
          await renderMedia({ ...options, composition, codec: "h264", crf: 18, colorSpace: "bt709", outputLocation: part });
          fs.renameSync(part, output);
          const result = {
            segment,
            output,
            duration_sec: duration,
            fps: composition.fps,
            render_time_sec: Number(((Date.now() - began) / 1000).toFixed(1)),
            file_size_mb: Number((fs.statSync(output).size / 1024 / 1024).toFixed(1)),
          };
          results.push(result);
          say({ action: "render", status: "complete", ...result });
          break;
        } catch (err) {
          const error = `${err.message.split("\n")[0]}. Render again; if it fails again, cut the clip again first`;
          say({ action: "render", segment, status: attempt === 1 ? "trying again" : "failed", error });
          if (attempt === 2) failed.push({ segment, error });
        }
      }
    }
  } finally {
    await browser?.close({ silent: true });
    server?.close();
    clean();
  }
}

async function main() {
  const args = readArgs();
  if (args.help) {
    console.log(HELP);
    return 0;
  }
  const paths = await findPaths(args);
  const { segments, style: savedStyle } = readJson(paths.segments, "snap_boundaries.py");
  const clips = readJson(paths.reframe, "compute_reframe.py").clips ?? {};
  const { captions } = readJson(paths.captions, "transcribe.py");
  if (!Array.isArray(segments) || !segments.length) {
    throw new Stop(`${paths.segments} names no segments. Approve at least one segment first`);
  }
  if (!Array.isArray(captions)) throw new Stop(`${paths.captions} has no "captions". Run transcribe.py again`);
  const words = captions.filter((c) => typeof c?.text === "string" && Number.isFinite(c.startMs) && Number.isFinite(c.endMs));

  let style = args.style;
  if (!style && savedStyle) style = checkStyle(savedStyle, paths.segments);
  if (!style && args.run) throw usage(`Give --style, because the segments file has none. Use ${STYLES.join(", ")}`);
  style ??= "bold";

  const ids = segments.map((segment, i) => segment?.id ?? i + 1);
  if (!ids.every((id) => Number.isInteger(id) && id >= 0) || new Set(ids).size < ids.length) {
    throw new Stop(`The segment ids in ${paths.segments} must be different whole numbers. Correct them, then try again`);
  }

  const outputOf = (id) => path.join(paths.output, `short_${String(id).padStart(2, "0")}.mp4`);
  checkOutputs(ids.map(outputOf), paths.input);
  fs.mkdirSync(paths.output, { recursive: true });
  const jobs = [];
  const results = [];
  const failed = [];
  for (const [i, segment] of ids.entries()) {
    const number = String(segment).padStart(2, "0");
    const clipName = `clip_${number}.mp4`;
    const clip = path.join(paths.clips, clipName);
    const output = outputOf(segment);
    // Export takes what is in a run, so a render from before must not stand in for a failed one.
    if (args.run) fs.rmSync(output, { force: true });
    try {
      const props = await prepare(segments[i] ?? {}, clipName, clip, clips[clipName] ?? {}, words, Boolean(args.run));
      jobs.push({ segment, clipName, clip, output, inputProps: { ...props, captionStyle: style } });
    } catch (err) {
      failed.push({ segment, error: err.message });
      say({ action: "render", segment, status: "failed", error: err.message });
    }
  }

  // Remotion keeps its browser in the folder it is started from. That must be the
  // skill's own folder and not the user's project.
  process.chdir(HERE);
  if (jobs.length) await renderAll(jobs, results, failed);

  console.log(JSON.stringify({
    action: "render",
    style,
    output_dir: paths.output,
    total_segments: segments.length,
    segments_rendered: results.length,
    segments_failed: failed.length,
    results,
    failed,
  }, null, 2));
  return failed.length ? 1 : 0;
}

main().then((code) => {
  process.exitCode = code;
}, (err) => {
  say({ error: err.message, ...(err instanceof Stop ? {} : { stack: err.stack }) });
  process.exitCode = err instanceof Stop ? err.code : 1;
});
