import { useEffect, useState } from "react";
import { cancelRender, continueRender, delayRender, staticFile } from "remotion";

/**
 * Font declarations for caption styles.
 *
 * Fonts are loaded from public/fonts/ directory:
 * - Montserrat Bold (Bold style): Google Fonts, OFL
 * - Bangers (Bounce style): Google Fonts, OFL
 * - Inter Bold (Clean style): Google Fonts, OFL
 */
export const FONTS = {
  montserrat: {
    family: "Montserrat",
    src: staticFile("fonts/Montserrat-Bold.ttf"),
    weight: "800",
  },
  bangers: {
    family: "Bangers",
    src: staticFile("fonts/Bangers-Regular.ttf"),
    weight: "400",
  },
  inter: {
    family: "Inter",
    src: staticFile("fonts/Inter-Bold.ttf"),
    weight: "700",
  },
} as const;

/**
 * CSS @font-face declarations for all caption fonts.
 */
export const fontFaceCSS = Object.values(FONTS)
  .map(
    (f) => `
@font-face {
  font-family: '${f.family}';
  src: url('${f.src}') format('truetype');
  font-weight: ${f.weight};
  font-display: block;
}
`
  )
  .join("\n");

/**
 * What to use for each text. Bangers has only Latin letters, so Greek and Cyrillic
 * come from Montserrat and Inter. Other scripts, such as Japanese or Thai, come from
 * the computer's own sans-serif font.
 */
export const FONT_FAMILY = {
  montserrat: "'Montserrat', 'Inter', sans-serif",
  bangers: "'Bangers', 'Montserrat', 'Inter', sans-serif",
  inter: "'Inter', sans-serif",
} as const;

/**
 * True once the fonts can be measured. The render waits for that, because widths
 * taken from a substitute font would put the line breaks in the wrong place.
 */
export const useFontsReady = (): boolean => {
  const [ready, setReady] = useState(false);
  const [handle] = useState(() => delayRender("Loading the caption fonts"));
  useEffect(() => {
    Promise.all(Object.values(FONTS).map((f) => document.fonts.load(`${f.weight} 72px '${f.family}'`)))
      .then(() => setReady(true))
      .catch(cancelRender);
  }, []);
  useEffect(() => {
    if (ready) continueRender(handle);
  }, [ready, handle]);
  return ready;
};
