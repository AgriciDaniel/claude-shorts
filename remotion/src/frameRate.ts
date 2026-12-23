/**
 * The frame rate of the short: that of the source, within the 23 to 60 that TikTok
 * and Instagram accept. A slower source gets 30, where each picture is simply shown longer.
 */
export const outputFps = (source?: number): number => {
  if (!source || !Number.isFinite(source) || source < 23) return 30;
  return Math.min(source, 60);
};
