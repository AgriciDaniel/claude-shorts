/**
 * Where text may stand in the 1080x1920 picture. The one place for these numbers.
 *
 * The apps cover the edges of a short with their own buttons and texts:
 * - Google, vertical video: 288 px at the top, 672 bottom, 192 right, 48 left.
 *   https://support.google.com/google-ads/answer/9128498
 * - Meta, Reels: 14 percent at the top (269 px), 35 percent bottom (672 px),
 *   6 percent at each side (65 px).
 *   https://developers.facebook.com/documentation/ads-commerce/marketing-api/creative/reels-ads
 * Both are figures for ads, which carry a button that a normal post does not have.
 * So the top is kept in full, and the bottom and the right side in part.
 */
export const FRAME_WIDTH = 1080;
export const FRAME_HEIGHT = 1920;

/** The hook text begins here, just below Google's 288 px. */
export const HOOK_TOP = 290;

/** Captions end this far above the bottom edge: less than the 672 px for ads, more than a normal post covers. */
export const CAPTION_BOTTOM = 480;

/**
 * Free space left and right of all text. The same on both sides keeps text centred.
 * The pop-in makes text up to 23 percent wider for a moment; it stays in the picture then.
 */
export const TEXT_SIDE = 130;
export const TEXT_WIDTH = FRAME_WIDTH - 2 * TEXT_SIDE;

/** A picture that does not fill the height (a screen recording) begins here. */
export const FRAMED_TOP = 200;
