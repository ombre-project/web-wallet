/**
 * Reads QR codes in the camera's pictures, for browsers that cannot do it themselves: the page starts this program in a
 * worker of its own when somebody scans a code. It gets pictures and answers with the text of the code in them, or "". Its
 * header lets it ask nobody anything (bin/make_site.mjs), and it knows nothing of a wallet.
 */
import decodeQR from "qr/decode.js";

const scope = self as unknown as {
  postMessage(text: string): void;
  onmessage: (event: { data: ImageBitmap }) => void;
};
const canvas = new OffscreenCanvas(1, 1);
const context = canvas.getContext("2d", { willReadFrequently: true })!;

// The reader wants a code that stands upright, more or less, and dislikes noise. So every picture is tried as it is, and
// in one other way in turn: turned, or larger, which smooths it. [size, degrees]
const WAYS = [
  [1, 45],
  [1.5, 0],
  [1, 22.5],
  [1.5, 45],
  [1, -22.5],
];
let turn = 0;

function look(picture: ImageBitmap, size: number, degrees: number): string {
  canvas.width = Math.round(picture.width * size);
  canvas.height = Math.round(picture.height * size);
  context.fillStyle = "#808080"; // beside a turned picture, where black would run into a code at the picture's edge
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.translate(canvas.width / 2, canvas.height / 2);
  context.rotate((degrees * Math.PI) / 180);
  context.scale(size, size);
  context.drawImage(picture, -picture.width / 2, -picture.height / 2);
  try {
    return decodeQR(context.getImageData(0, 0, canvas.width, canvas.height));
  } catch {
    return ""; // no code in it, or none that can be read
  }
}

scope.onmessage = ({ data: picture }) => {
  const [size, degrees] = WAYS[turn++ % WAYS.length];
  const text = look(picture, 1, 0) || look(picture, size, degrees);
  picture.close();
  scope.postMessage(text);
};
