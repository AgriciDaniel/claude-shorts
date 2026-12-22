# Caption styles

What the three styles look like. The numbers are those of `remotion/src/components/` and
`remotion/src/styles/theme.ts`. Where text may stand is in [platform-specs.md](platform-specs.md), under "Safe zones".

| | bold | bounce | clean |
|---|---|---|---|
| Fits | Business, teaching, motivation | Entertainment, reactions | Interviews, calm content |
| Font | Montserrat Bold, 72 px | Bangers, 84 px | Inter Bold, 56 px |
| Letters | CAPITALS | CAPITALS | As spoken |
| Words at once | Usually 2 or 3 | Usually 1 or 2 | Usually 3 to 5 |
| A page takes no new word after | 800 ms | 600 ms | 1500 ms |
| Color | White, the word being spoken yellow (#FFD700) | One color per page, six in turn | White, the word being spoken light gray (#E0E0E0) |
| Edge | Black outline, 3 px | Black outline, 4 px | Soft shadow |
| Comes in with | A pop: grows from nothing, a little too large, then settles | A bounce: 70, about 110, then 100 percent | A fade of 0.2 seconds |

The six colors of bounce: cyan #00FFFF, magenta #FF00FF, lime #00FF00, yellow #FFFF00, orange #FF6600,
pink #FF0066.

## For all three

* A page has at most two lines, in the middle. If the words do not fit, the font gets a little smaller, else
  the page is split. A single long word shrinks as far as it must.
* A page disappears 0.3 seconds after its last word, or when the next one comes. After a silence of 0.7
  seconds the next word starts a new page.
* Languages without spaces between words (Chinese, Japanese, Thai, Lao, Burmese) are grouped by word too.
* The three fonts cover Latin letters. For Greek and Cyrillic, bounce uses Montserrat or Inter. Japanese, Thai,
  Arabic and other scripts use a font of the computer. If such text shows as boxes, install the Noto fonts
  for that script, for example Noto Sans CJK, and render again.

## Hook text and progress bar

* The hook shows from 0.3 to 3.5 seconds, near the top. Line 1 is white, Montserrat, up to 48 px. Line 2 is
  blue (#00BFFF), Inter, up to 32 px. Longer text gets a smaller font and more rows, so keep hooks short: two full lines cover the forehead of a
  close face.
* A picture that does not fill the height, such as a screen recording, gets a dark plate behind the hook.
* The white progress bar is 4 px high, at the bottom edge. There is no option to turn it off.

The fonts are in `remotion/public/fonts/`, from Google Fonts, under the SIL Open Font License.
