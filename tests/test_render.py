"""render.mjs: caption pages, safe zones, frame rate, the clip server and honest results.

The page logic runs in Node with a pretend text width. RenderRun makes one real run
folder with short clips and renders it once. Needs node, ffmpeg, ffprobe and an
installed remotion/node_modules.
Run: python3 -m unittest discover -s tests -v
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
REMOTION = ROOT / "remotion"
RENDER = REMOTION / "render.mjs"
sys.path.insert(0, str(ROOT / "scripts"))
import shorts_run  # noqa: E402

READY = (REMOTION / "node_modules").is_dir() and all(map(shutil.which, ("node", "ffmpeg", "ffprobe", "bash")))
needs_tools = unittest.skipUnless(READY, "needs node, ffmpeg, ffprobe, bash and remotion/node_modules")
WIDTH, HEIGHT = 1080, 1920


def run(*args, cwd=None, check=True, env=None):
    done = subprocess.run([*map(str, args)], cwd=cwd, env={**os.environ, **(env or {})}, capture_output=True,
                          stdin=subprocess.DEVNULL, timeout=150)
    if check and done.returncode:
        raise AssertionError(f"{args[0]} failed: {done.stderr.decode()[-800:]}")
    return done


# py.sh needs an environment with python3; the one that runs the tests will do.
RENDER_ENV = {"SHORTS_VENV": sys.prefix, "SHORTS_NO_BUNDLE_CACHE": "1"}


def render(*args, env=None, **more):
    return run("node", RENDER, *args, check=False, env={**RENDER_ENV, **(env or {})}, **more)


def bundle_cache():
    folder = REMOTION / "node_modules/.cache"
    return {str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in folder.rglob("*")}


def temp_folder(case):
    folder = tempfile.TemporaryDirectory()
    case.addClassCleanup(folder.cleanup)
    return Path(folder.name)


def words(texts, step=200, begin=0):
    return [{"text": t, "startMs": begin + i * step, "endMs": begin + (i + 1) * step - 20} for i, t in enumerate(texts)]


@needs_tools
class Pages(unittest.TestCase):
    """toPages() with 40 pixels for each letter, so a line holds 20 letters."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_folder(cls)
        (cls.tmp / "all.ts").write_text(
            f"export * from {json.dumps(str(REMOTION / 'src/hooks/useCaptionPages'))};\n"
            f"export * from {json.dumps(str(REMOTION / 'src/frameRate'))};\n")
        run(REMOTION / "node_modules/.bin/esbuild", cls.tmp / "all.ts", "--bundle", "--platform=node", "--format=cjs",
            f"--outfile={cls.tmp / 'all.cjs'}", cwd=REMOTION)

    def js(self, code, data=None):
        done = run("node", "-e", f"const m = require({json.dumps(str(self.tmp / 'all.cjs'))});"
                   f"const data = {json.dumps(data)}; console.log(JSON.stringify({code}))")
        return json.loads(done.stdout)

    def pages(self, captions, combine=800):
        return self.js("m.toPages(data, {combineMs: %d, fontSize: 72, upperCase: false}, (t) => t.length * 40)"
                       ".map((p) => ({...p, text: p.lines.map(m.lineText)}))" % combine, captions)

    def text(self, captions, **more):
        return [page["text"] for page in self.pages(captions, **more)]

    def test_lost_spaces_give_the_same_pages(self):
        texts = "we tested this idea for six months and nobody saw it coming".split()
        with_spaces = self.pages(words([" " + t for t in texts]))
        self.assertEqual(self.pages(words(texts)), with_spaces)
        self.assertGreater(len(with_spaces), 2)

    def test_second_halves_stay_with_their_word(self):
        self.assertEqual(self.text(words([" Uh", "-huh", " 50", "%"])), [["Uh-huh 50%"]])

    def test_japanese_has_short_pages_without_gaps(self):
        pages = self.text(words("今日はみなさんに新しい動画の作り方を", step=130))
        self.assertGreater(len(pages), 1)
        self.assertEqual("".join("".join(p) for p in pages), "今日はみなさんに新しい動画の作り方を")
        self.assertEqual(self.text(words([" 今日", " は", " Remotion", " Studio"], step=100)), [["今日はRemotion Studio"]])

    def test_every_page_fits_in_two_lines(self):
        texts = [" because", " everybody", " wanted", " something", " completely", " different", " yesterday"]
        pages = self.pages(words(texts, step=60), combine=1500)
        self.assertEqual(" ".join(" ".join(p["text"]) for p in pages), "".join(texts).strip())
        for page in pages:
            self.assertLessEqual(len(page["lines"]), 2)
            for line in page["text"]:
                self.assertLessEqual(len(line) * 40 * page["fontSize"] / 72, 820)
        self.assertGreater(len(pages), 1)

    def test_one_long_word_gets_a_smaller_font(self):
        page, = self.pages(words([" " + "x" * 40]))
        self.assertEqual((len(page["lines"]), page["fontSize"]), (1, 36))

    def test_a_page_leaves_soon_after_its_last_word(self):
        first, second = self.pages([*words([" one", " two"]), *words([" three"], begin=4000)])
        self.assertEqual((first["endMs"], second["startMs"]), (380 + 300, 4000))

    def test_frame_rate_limits(self):
        rates = [24000 / 1001, 25, 30000 / 1001, 60, 120, 15, 0, None]
        self.assertEqual(self.js("data.map((r) => m.outputFps(r ?? undefined))", rates),
                         [24000 / 1001, 25, 30000 / 1001, 60, 60, 30, 30, 30])


@needs_tools
class Clips(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_folder(cls)

    def js(self, code, *args):
        return json.loads(run("node", "--input-type=module", "-e",
                              f"import * as m from {json.dumps((REMOTION / 'clips.mjs').as_uri())};{code}", *args).stdout)

    def test_a_cut_word_stays_when_most_of_it_is_heard(self):
        captions = [{"text": t, "startMs": a, "endMs": b} for t, a, b in (
            (" before", 9000, 9900), (" early", 9900, 10400), (" gone", 9500, 10100), (" in", 10500, 10900),
            (" late", 11700, 12200), (" next", 11900, 12500))]
        self.assertEqual(self.js(f"console.log(JSON.stringify(m.captionsFor({json.dumps(captions)}, 10, 12)))"), [
            {"text": " early", "startMs": 0, "endMs": 400}, {"text": " in", "startMs": 500, "endMs": 900},
            {"text": " late", "startMs": 1700, "endMs": 2000}])

    def test_server_gives_out_only_the_clips_of_the_run(self):
        clip = self.tmp / "it's a clip.mp4"
        clip.write_bytes(b"12345")
        (self.tmp / "clip_02.mp4").write_bytes(b"other")
        got = self.js("""
            const s = await m.serveClips(new Map([["clip_01.mp4", process.argv[1]]]));
            const ask = async (name, method = "GET") => {
              const r = await fetch(`${s.url}/${name}`, { method });
              return [r.status, r.headers.get("content-length"), await r.text()];
            };
            const out = [s.url, await ask("clip_01.mp4"), await ask("clip_01.mp4", "HEAD"),
                         await ask("clip_02.mp4"), await ask(""), await ask("clip_01.mp4", "POST")];
            s.close();
            console.log(JSON.stringify(out));""", clip)
        self.assertTrue(got[0].startswith("http://127.0.0.1:"))
        self.assertEqual(got[1:3], [[200, "5", "12345"], [200, "5", ""]])
        self.assertEqual([answer[0] for answer in got[3:]], [404, 404, 404])

    def test_size_of_a_phone_clip(self):
        flat, phone = self.tmp / "flat.mp4", self.tmp / "phone.mp4"
        run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=white:s=640x360:r=25:d=0.4", flat)
        run("ffmpeg", "-v", "error", "-display_rotation", "90", "-i", flat, "-c", "copy", phone)
        probe = "console.log(JSON.stringify(await m.probeClip(process.argv[1])))"
        self.assertEqual(self.js(probe, flat), {"width": 640, "height": 360, "fps": 25})
        self.assertEqual(self.js(probe, phone), {"width": 360, "height": 640, "fps": 25})


@unittest.skipUnless(shutil.which("node"), "needs node")
class CommandLine(unittest.TestCase):
    def test_help(self):
        done = render("--help")
        self.assertEqual(done.returncode, 0)
        self.assertIn(b"--run DIR", done.stdout)

    def test_usage_errors(self):
        for args in (["--stlye", "bold"], ["--run"], ["--run", "x", "--style", "loud"], ["--style", "bold"], [],
                     ["--run", "x", "--clips-dir", "y"], ["extra"]):
            with self.subTest(args=args):
                done = render(*args)
                self.assertEqual((done.returncode, done.stdout), (2, b""))
                self.assertIn("--help", json.loads(done.stderr)["error"])

    @unittest.skipUnless(shutil.which("bash"), "needs bash")
    def test_a_folder_that_is_no_run_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            done = render("--run", folder, "--style", "bold")
        self.assertEqual(done.returncode, 1)
        self.assertIn("is not a run folder", json.loads(done.stderr)["error"])

    def test_nothing_that_is_there_already_is_replaced(self):
        """Without --run a file with that name can be the person's own. In a run it can only be the source."""
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder).resolve()
            (tmp / "s.json").write_text('{"segments": [{"id": 1, "start": 0, "end": 3}]}')
            (tmp / "c.json").write_text('{"captions": [], "clips": {}}')
            for name in ("short_01.mp4", "short_01.mp4.part.mp4"):
                out = tmp / f"out {name}"
                out.mkdir()
                (out / name).write_bytes(b"mine")
                done = render("--segments", tmp / "s.json", "--reframe", tmp / "c.json", "--captions", tmp / "c.json",
                              "--clips-dir", tmp, "--output-dir", out)
                self.assertEqual(done.returncode, 1)
                self.assertIn(b"is there already", done.stderr)
                self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, {name: b"mine"})

            video = tmp / "talk.mp4"
            video.write_bytes(b"the source")
            with mock.patch.dict(os.environ, {"SHORTS_TMP": str(tmp / "runs")}):
                job = shorts_run.new(video)
            os.link(video, job.rendered(1))
            shorts_run.write_json(job.path("snapped"), {"segments": [{"id": 1, "start": 0, "end": 3}]})
            for name in ("reframe", "transcript"):
                shorts_run.write_json(job.path(name), {"captions": [], "clips": {}})
            done = render("--run", job.dir, "--style", "bold")
            self.assertIn(b"is the source video", done.stderr)
            self.assertTrue((job.dir / "render/short_01.mp4").exists())


@needs_tools
class RenderRun(unittest.TestCase):
    """One run: 1 text on black, 2 a phone clip, 3 a very narrow clip, 4 no clip, 5 no crop, 6 no video."""

    @classmethod
    def setUpClass(cls):
        tmp = temp_folder(cls)
        old = os.environ.get("SHORTS_TMP")
        os.environ["SHORTS_TMP"] = str(tmp / "runs")
        try:
            (tmp / "my video.mp4").write_bytes(b"not read here")
            cls.job = shorts_run.new(tmp / "my video.mp4", tmp / "out")
        finally:
            os.environ.pop("SHORTS_TMP") if old is None else os.environ.update(SHORTS_TMP=old)

        def clip(number, color, size, rate):
            run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color={color}:s={size}:r={rate}:d=2",
                "-pix_fmt", "yuv420p", "-y", cls.job.clip(number))
        clip(1, "black", "1920x1080", "30000/1001")
        clip(2, "white", "1920x1080", 25)
        flat = tmp / "flat.mp4"
        os.replace(cls.job.clip(2), flat)
        run("ffmpeg", "-v", "error", "-display_rotation", "90", "-i", flat, "-c", "copy", cls.job.clip(2))
        clip(3, "white", "720x1600", 120)
        clip(5, "white", "1920x1080", 30)
        cls.job.clip(6).write_bytes(b"this is not a video")
        # A render from before must not pass for the one that fails now.
        cls.job.rendered(4).write_bytes(b"old")

        length = {1: 2, 2: 0.4, 3: 0.4, 4: 0.4, 5: 0.4, 6: 0.4}
        shorts_run.write_json(cls.job.path("snapped"), {"style": "bold", "segments": [
            {"id": n, "start": 100 * n, "end": 100 * n + length[n],
             "hook_line1": "one small setting doubled our sales in a single week and nobody noticed it here" if n == 1 else "",
             "hook_line2": "https://www.example.com/averylongaddressthatnobodycouldbreakintotwolines12345" if n == 1 else ""}
            for n in length]})
        entry = lambda size, fps, x, y, w, h: {"source_resolution": size, "source_fps": fps, "crop": dict(x=x, y=y, w=w, h=h)}
        shorts_run.write_json(cls.job.path("reframe"), {"clips": {
            "clip_01.mp4": entry("1920x1080", 30000 / 1001, 1313, 0, 607, 1080),
            "clip_02.mp4": entry("1080x1920", 25, 0, 0, 1080, 1920),
            "clip_03.mp4": entry("720x1600", 120, 0, 320, 720, 1280),
            "clip_04.mp4": entry("1920x1080", 30, 0, 0, 607, 1080),
            "clip_06.mp4": entry("1920x1080", 30, 0, 0, 607, 1080)}})
        shorts_run.write_json(cls.job.path("transcript"), {"captions": [
            *words([" count", " the", " money", " every"], begin=100_000),
            *words([" internationalization"], step=700, begin=101_000)]})

        cls.folder = tmp / "project folder"
        cls.folder.mkdir()
        cls.temp = tmp / "temp"
        cls.temp.mkdir()
        before = bundle_cache()
        cls.done = render("--run", cls.job.dir, cwd=cls.folder, env={"TMPDIR": str(cls.temp)})
        cls.cache_changed = bundle_cache() != before
        cls.lines = [json.loads(line) for line in cls.done.stderr.splitlines()]

    def boxes(self, number, vf):
        """Left, top, right and bottom of what is brighter than half, for every frame."""
        raw = run("ffmpeg", "-v", "error", "-i", self.job.rendered(number), "-vf", f"{vf},format=gray", "-f", "rawvideo", "-").stdout
        width, height = WIDTH // 2, 950
        for at in range(0, len(raw), width * height):
            frame = raw[at:at + width * height]
            rows = [y for y in range(height) if max(frame[y * width:(y + 1) * width]) > 128]
            if rows:
                columns = [x for x in range(width) if max(frame[rows[0] * width + x:(rows[-1] + 1) * width:width]) > 128]
                yield columns[0] * 2, rows[0] * 2, columns[-1] * 2, rows[-1] * 2

    def test_result_counts_only_real_files(self):
        self.assertEqual(self.done.returncode, 1, self.done.stderr.decode())
        result = json.loads(self.done.stdout)
        self.assertEqual((result["segments_rendered"], result["segments_failed"], result["style"]), (3, 3, "bold"))
        self.assertEqual([r["segment"] for r in result["results"]], [1, 2, 3])
        reasons = {f["segment"]: f["error"] for f in result["failed"]}
        self.assertIn("extract_clips.py", reasons[4])
        self.assertIn("compute_reframe.py", reasons[5])
        self.assertIn("Cut the clip again", reasons[6])

    def test_only_finished_files_are_in_the_run(self):
        self.assertEqual(sorted(p.name for p in self.job.path("render").iterdir()),
                         ["short_01.mp4", "short_02.mp4", "short_03.mp4"])

    def test_the_users_folder_stays_empty(self):
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_nothing_is_left_in_the_temp_folder(self):
        left = [p.name for p in self.temp.iterdir() if p.name != "node-compile-cache"]
        self.assertEqual(left, [])

    def test_no_cache_is_written_into_the_repository(self):
        self.assertFalse(self.cache_changed, "the bundler wrote into remotion/node_modules/.cache")

    def test_a_stopped_render_leaves_nothing_in_the_temp_folder(self):
        # A run of its own, because this class looks at the files of the other one.
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder).resolve()
            (tmp / "v.mp4").write_bytes(b"x")
            with mock.patch.dict(os.environ, {"SHORTS_TMP": str(tmp / "runs")}):
                job = shorts_run.new(tmp / "v.mp4")
            shutil.copy(self.job.clip(1), job.clip(1))
            for name in ("reframe", "transcript"):
                shutil.copy(self.job.path(name), job.path(name))
            shorts_run.write_json(job.path("snapped"), {"style": "bold", "segments": [{"id": 1, "start": 100, "end": 102}]})
            temp = tmp / "temp"
            temp.mkdir()
            # A browser that still writes makes the first removal fail. That is a matter of
            # luck, so here it always fails.
            (tmp / "busy.mjs").write_text(
                'import fs from "node:fs";\nconst real = fs.rmSync;\nlet failed = false;\n'
                'fs.rmSync = (file, options) => {\n'
                '  if (failed || !/shorts-render-[^/]*$/.test(file)) return real(file, options);\n'
                '  failed = true;\n  throw Object.assign(new Error("Directory not empty"), { code: "ENOTEMPTY" });\n};\n')
            process = subprocess.Popen(["node", str(RENDER), "--run", str(job.dir)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                       env={**os.environ, **RENDER_ENV, "TMPDIR": str(temp),
                                            "NODE_OPTIONS": f"--import {(tmp / 'busy.mjs').as_uri()}"})
            for line in process.stderr:
                if json.loads(line).get("status") == "starting" and b'"render"' in line:
                    break
            self.assertTrue(list(temp.glob("shorts-render-*")))
            process.terminate()
            process.stderr.read()
            process.stderr.close()
            self.assertEqual(process.wait(30), 143)
            self.assertEqual(list(temp.glob("shorts-render-*")), [])
            self.assertEqual(list(job.path("render").iterdir()), [])

    def test_a_missing_cleaned_transcript_is_mentioned(self):
        self.assertTrue(any("transcript_cleaned.json" in line.get("note", "") for line in self.lines))

    def test_frame_rate_follows_the_source(self):
        rates = [run("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate", "-of", "csv=p=0",
                     self.job.rendered(n)).stdout.decode().strip() for n in (1, 2, 3)]
        self.assertEqual(rates, ["30000/1001", "25/1", "60/1"])

    def test_no_black_bar_on_portrait_clips(self):
        for number in (2, 3):
            raw = run("ffmpeg", "-v", "error", "-i", self.job.rendered(number), "-frames:v", "1", "-vf",
                      "crop=1080:1900:0:0,format=gray", "-f", "rawvideo", "-").stdout
            self.assertGreater(min(raw), 200, f"short_{number:02d}")

    def test_text_keeps_clear_of_the_edges_in_every_frame(self):
        # Half size is enough and four times faster. The last 20 pixels hold the progress bar.
        boxes = list(self.boxes(1, "crop=1080:1900:0:0,scale=540:950"))
        self.assertGreater(len(boxes), 40)
        self.assertGreater(min(b[0] for b in boxes), 25)
        self.assertLess(max(b[2] for b in boxes), WIDTH - 25)
        self.assertGreaterEqual(min(b[1] for b in boxes), 288)
        self.assertLessEqual(max(b[3] for b in boxes), HEIGHT - 450)
        # Settled text keeps the side margin of safeZone.ts.
        self.assertGreaterEqual(boxes[-1][0], 125)


if __name__ == "__main__":
    unittest.main()
