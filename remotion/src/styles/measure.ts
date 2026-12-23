/** Width in pixels of a text. */
export type Measure = (text: string) => number;

export interface Font {
  fontFamily: string;
  fontSize: number;
  fontWeight: number;
}

let canvas: CanvasRenderingContext2D | null = null;

/** The browser's own text width, so it also counts letters that come from a system font. */
export const measureWith = ({ fontFamily, fontSize, fontWeight }: Font): Measure => {
  canvas ??= document.createElement("canvas").getContext("2d");
  return (text) => {
    if (!canvas) return text.length * fontSize;
    canvas.font = `${fontWeight} ${fontSize}px ${fontFamily}`;
    return canvas.measureText(text).width;
  };
};
