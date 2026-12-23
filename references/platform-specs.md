# Platform limits, encoding and safe zones

The one place for these numbers. The code follows them; the last column or the text says where.
Dates are the day the source was read. The pages of Google answer scripts with a robot check, so
the YouTube lines were read by the audit of 2026-12-22: open them in a browser before a release.
`docs/facts.json` in the repository lists all sources with the day of the next check.

## Limits

| | YouTube Shorts | TikTok | Instagram Reels |
|---|---|---|---|
| Longest video | 3 minutes [1] | 10 minutes; everybody can post 3, some 5 or 10 [3] | 15 minutes; recommended to people who do not follow you up to 3 [4] [5] |
| Shortest video | none named | none named | 3 seconds [4] |
| Largest file | 256 GB [2] | 4 GB [3] | 300 MB [4] |
| Frame rate | the one it was recorded in [6] | 23 to 60 [3] | 23 to 60 [4] |
| Highest video bitrate | none named; advises 8 Mbps for 1080p at 24 to 30 frames [6] | none named | 25 Mbps [4] |

The TikTok and Instagram limits come from the pages for posting through their API. The apps can
differ.

What the skill makes of them (`check_segments.py`, `snap_boundaries.py`, `validate.sh`):

* A segment lasts 3 to 180 seconds, for all three platforms. 15 to 55 seconds is our default: our own
  choice, not a rule of a platform.
* A YouTube file outside 23 to 60 frames gets a warning, a TikTok or Instagram file fails.
* **YouTube, over 60 seconds:** "Any Short that is over one minute in duration with an active
  copyright claim of any type, including manual claims, will be blocked globally on YouTube." [1]
  Music in the background is enough for a claim. Without claimed content a longer Short is fine.
* **TikTok Creator Rewards** pays only for videos of one minute or longer [7]. These are the terms for
  the European Economic Area; other regions were not checked.

## Encoding

What `export.sh` writes. All of it is our own choice within the limits above.

| | YouTube | TikTok | Instagram |
|---|---|---|---|
| File name | `short_01_yt.mp4` | `short_01_tt.mp4` | `short_01_ig.mp4` |
| Picture | 1080x1920, H.264 High, level 4.2, yuv420p | the same | the same |
| Rate control | 12 Mbps, at most 14 (buffer 24M) | quality 18, at most 10 Mbps (buffer 20M) | as TikTok |
| Sound | AAC 192 kbps, 48 kHz | AAC 128 kbps, 44.1 kHz | as TikTok |
| Loudness | `loudnorm=I=-14:TP=-1:LRA=11` | the same | the same |

* **Encoder:** `h264_nvenc -preset p5 -tune hq -rc vbr` when a test on the NVIDIA card works, else
  `libx264 -preset slow`. "Quality 18" is `-cq 18` on the card and `-crf 18` on the processor. If the
  card fails on a file, the processor encodes that file.
* **Loudness:** one pass that aims at -14 LUFS. The result can be a few dB off.
* **Frame rate:** that of the video, up to 60. A video with fewer than 23 frames per second becomes 30.
* **Color:** BT.709. HDR video becomes normal SDR.
* **MP4** with the index at the start (`+faststart`).

## Safe zones

The apps cover the edges of a short with buttons and text. The platforms give numbers only for **ads**,
which carry a button that a normal post does not have. At 1080x1920:

| Edge | Google, vertical video ad [8] | Meta, Reels ad [9] | What this skill keeps free |
|---|---|---|---|
| Top | 288 px | 14 percent, 269 px | All of it |
| Bottom | 672 px | 35 percent, 672 px | A part: captions stand lower than an ad allows |
| Right | 192 px | 6 percent, 65 px | A part, as wide as on the left |
| Left | 48 px | 6 percent, 65 px | All of it |

What the skill keeps free is our own choice. Its exact positions are in `remotion/src/styles/safeZone.ts` and
nowhere else. We found no numbers for normal posts, and none from TikTok. **For an ad,** captions sit too
low: say so, and that there is no option for it.

The progress bar is at the bottom edge, where the apps may cover it.

## Sources

| | Page | Read |
|---|---|---|
| 1 | https://support.google.com/youtube/answer/15424877 | 2026-12-22, by the audit |
| 2 | https://support.google.com/youtube/answer/71673 | 2026-12-22, by the audit |
| 3 | https://developers.tiktok.com/doc/content-posting-api-media-requirements (dated 2026-12-16) | 2026-12-22 |
| 4 | https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/media (dated 2026-09-28) | 2026-12-22 |
| 5 | https://creators.instagram.com/faq | 2026-12-22 |
| 6 | https://support.google.com/youtube/answer/1722171 | 2026-12-22, by the audit |
| 7 | https://www.tiktok.com/legal/page/global/tiktok-creator-rewards-program-eea/en (dated April 2025) | 2026-12-22 |
| 8 | https://support.google.com/google-ads/answer/9128498 | 2026-12-22, by the audit |
| 9 | https://www.facebook.com/business/ads-guide/update/video/instagram-reels and https://developers.facebook.com/documentation/ads-commerce/marketing-api/creative/reels-ads | 2026-12-22 |
