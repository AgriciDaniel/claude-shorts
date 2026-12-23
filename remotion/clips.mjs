/** What render.mjs needs to know about the clips: size, frame rate, words, and a server for the browser. */
import { execFile } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import { promisify } from "node:util";

export const run = promisify(execFile);

const rate = (text) => {
  const [top, bottom = "1"] = String(text ?? "").split("/");
  const value = Number(top) / Number(bottom);
  return Number.isFinite(value) && value > 0 ? value : null;
};

/** Size as a viewer sees it, and frame rate. The same rules as probe() in scripts/face_detector.py. */
export async function probeClip(file) {
  let stream;
  try {
    const { stdout } = await run("ffprobe", ["-v", "error", "-of", "json", "-show_streams", "-select_streams", "V:0", file],
      { timeout: 60_000 });
    [stream] = JSON.parse(stdout).streams;
  } catch (err) {
    throw new Error(err.code === "ENOENT"
      ? "ffprobe is not installed. Install FFmpeg, then try again"
      : `FFmpeg cannot read ${file}. Cut the clip again, then try again`);
  }
  if (!stream?.width || !stream?.height) {
    throw new Error(`${file} has no picture. Cut the clip again, then try again`);
  }
  let { width, height } = stream;
  // Phones store a portrait video as landscape plus a note to turn it.
  const turned = stream.side_data_list?.find((side) => "rotation" in side)?.rotation ?? stream.tags?.rotate ?? 0;
  if (Math.round(Number(turned) / 90) % 2) [width, height] = [height, width];
  // The nominal rate is exact, but for uneven video it can be far too high.
  const nominal = rate(stream.r_frame_rate);
  const average = rate(stream.avg_frame_rate);
  const fps = nominal && (!average || Math.abs(nominal - average) <= average / 20) ? nominal : average;
  return { width, height, fps: fps ?? 30 };
}

/** The 9:16 crop in the middle, for a clip that compute_reframe.py did not look at. */
export function centerCrop(width, height) {
  const w = Math.min(width, Math.floor((height * 9) / 16));
  const h = Math.min(height, Math.ceil((w * 16) / 9));
  return { x: Math.floor((width - w) / 2), y: Math.floor((height - h) / 2), w, h };
}

/** The words of a segment, on the clip's own clock. A cut word stays when more than half of it is heard. */
export function captionsFor(captions, start, end) {
  const from = start * 1000;
  const to = end * 1000;
  return captions
    .filter((c) => (c.startMs + c.endMs) / 2 >= from && (c.startMs + c.endMs) / 2 < to)
    .map((c) => ({
      text: c.text,
      startMs: Math.max(c.startMs, from) - from,
      endMs: Math.min(c.endMs, to) - from,
    }));
}

/**
 * Give the browser the clips of this run over http, because Remotion does not take file paths.
 * `clips` maps a name to a file. Any other name is not found, whatever it says.
 * Remotion loads each file whole, so there is no support for ranges.
 */
export async function serveClips(clips) {
  const server = http.createServer((req, res) => {
    const file = clips.get(req.url.slice(1));
    if (!file || !["GET", "HEAD"].includes(req.method)) {
      res.writeHead(404).end("Not found");
      return;
    }
    fs.stat(file, (err, info) => {
      if (err) {
        res.writeHead(404).end("Not found");
        return;
      }
      res.writeHead(200, { "Content-Type": "video/mp4", "Content-Length": info.size });
      if (req.method === "HEAD") res.end();
      else fs.createReadStream(file).on("error", () => res.destroy()).pipe(res);
    });
  });
  await new Promise((resolve, reject) => server.once("error", reject).listen(0, "127.0.0.1", resolve));
  return { url: `http://127.0.0.1:${server.address().port}`, close: () => server.close() };
}
