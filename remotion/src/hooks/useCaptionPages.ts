import { useMemo } from "react";
import { createTikTokStyleCaptions } from "@remotion/captions";
import { measureWith, type Font, type Measure } from "../styles/measure";
import { TEXT_WIDTH } from "../styles/safeZone";
import type { Caption } from "../types";

export interface CaptionToken {
  text: string;
  fromMs: number;
  toMs: number;
  /** Is there a space between this word and the one before it on the same line? */
  gap: boolean;
}

export interface CaptionPage {
  startMs: number;
  endMs: number;
  /** One or two lines that fit in the text width at this font size. */
  lines: CaptionToken[][];
  fontSize: number;
}

export interface PageOptions extends Font {
  /** A page takes no new word after this many milliseconds. */
  combineMs: number;
  upperCase: boolean;
}

/** A page stays this long after its last word, then the picture is free again. */
const HOLD_MS = 300;
/** After a silence this long, the next word starts its own page and does not show early. */
const PAUSE_MS = 700;
/** How far the font of a page with several words may shrink. */
const SMALLEST = 0.8;

// Chinese, Japanese, Thai, Lao and Burmese are written without spaces between words.
// The letters are those of scripts/clean_captions.py, plus their punctuation.
const NO_SPACE = "\\u0e00-\\u0eff\\u1000-\\u109f\\u3000-\\u30ff\\u3400-\\u9fff\\uff00-\\uffef";
const ENDS_NO_SPACE = new RegExp(`[${NO_SPACE}]$`);
export const STARTS_NO_SPACE = new RegExp(`^[${NO_SPACE}]`);

/**
 * One entry per word, without outer spaces. " Uh" and "-huh" become one word.
 * A transcript that lost all its spaces is still a list of words, so there only
 * the usual second halves ("'s", "-huh", "%") are joined to the word before.
 */
const toWords = (captions: Caption[], upperCase: boolean): Caption[] => {
  const spaced = captions.filter((c) => /^\s/.test(c.text)).length >= captions.length / 2;
  const words: Caption[] = [];
  for (const { text, startMs, endMs } of captions) {
    const word = upperCase ? text.trim().toUpperCase() : text.trim();
    if (word === "") continue;
    const last = words[words.length - 1];
    const secondHalf = spaced ? !/^\s/.test(text) && !STARTS_NO_SPACE.test(word) : /^[-'’%]/.test(text);
    if (last && secondHalf) {
      last.text += word;
      last.endMs = endMs;
    } else {
      words.push({ text: word, startMs, endMs });
    }
  }
  return words;
};

export const lineText = (line: CaptionToken[]): string =>
  line.map((token, i) => (i > 0 && token.gap ? " " : "") + token.text).join("");

/** The words on one line, else on the two lines whose widths differ least. Returns the wider width too. */
const toLines = (tokens: CaptionToken[], measure: Measure) => {
  const width = (line: CaptionToken[]) => measure(lineText(line));
  let best = { lines: [tokens], widest: width(tokens) };
  if (best.widest <= TEXT_WIDTH) return best;
  for (let i = 1; i < tokens.length; i++) {
    const lines = [tokens.slice(0, i), tokens.slice(i)];
    const widest = Math.max(...lines.map(width));
    if (widest < best.widest) best = { lines, widest };
  }
  return best;
};

/**
 * Make a page fit: with a slightly smaller font, else as two pages. Only a single
 * long word shrinks as far as it needs to.
 */
const fit = (
  tokens: CaptionToken[],
  fontSize: number,
  measure: Measure
): Pick<CaptionPage, "lines" | "fontSize">[] => {
  const { lines, widest } = toLines(tokens, measure);
  const room = Math.min(1, TEXT_WIDTH / widest);
  if (room >= SMALLEST || tokens.length === 1) return [{ lines, fontSize: Math.floor(fontSize * room) }];
  const half = Math.ceil(tokens.length / 2);
  return [...fit(tokens.slice(0, half), fontSize, measure), ...fit(tokens.slice(half), fontSize, measure)];
};

export const toPages = (captions: Caption[], options: PageOptions, measure: Measure): CaptionPage[] => {
  const words = toWords(captions, options.upperCase);
  if (words.length === 0) return [];

  const { pages } = createTikTokStyleCaptions({
    // Remotion starts a new page only at a leading space. Without it, all words share one page.
    captions: words.map((w) => ({ ...w, text: ` ${w.text}`, timestampMs: null, confidence: null })),
    combineTokensWithinMilliseconds: options.combineMs,
    breakOnSilenceAfterMilliseconds: PAUSE_MS,
  });

  const fitted = pages.flatMap((page) => {
    const tokens = page.tokens.map((token) => ({ ...token, text: token.text.trim() }));
    return fit(
      tokens.map((token, i) => ({
        text: token.text,
        fromMs: token.fromMs,
        toMs: token.toMs,
        gap: i > 0 && !ENDS_NO_SPACE.test(tokens[i - 1].text) && !STARTS_NO_SPACE.test(token.text),
      })),
      options.fontSize,
      measure
    );
  });

  return fitted.map((page, i) => {
    const next = fitted[i + 1];
    const lastLine = page.lines[page.lines.length - 1];
    const end = lastLine[lastLine.length - 1].toMs + HOLD_MS;
    return {
      ...page,
      startMs: page.lines[0][0].fromMs,
      endMs: next ? Math.min(end, next.lines[0][0].fromMs) : end,
    };
  });
};

/** The caption pages of a segment. The fonts must be loaded before the first call. */
export const useCaptionPages = (captions: Caption[], options: PageOptions): CaptionPage[] =>
  useMemo(() => toPages(captions, options, measureWith(options)), [captions, options]);
