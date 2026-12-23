/**
 * QR codes (ISO/IEC 18004), as far as this page needs them: up to 213 bytes of text, with error correction M, which
 * still reads with 15% of the code damaged.
 */

const SPARE = [10, 16, 26, 18, 24, 16, 18, 22, 22, 26]; // error correction bytes of a block, for versions 1 to 10
const BLOCKS = [1, 1, 1, 2, 2, 4, 4, 4, 5, 5]; // blocks that the bytes are divided into

/** The error correction bytes of a block: the rest of its division by a polynomial over GF(256). */
function correction(block: number[], length: number): number[] {
  const times = (a: number, b: number) => {
    let product = 0;
    for (let bit = 7; bit >= 0; bit--) product = (product << 1) ^ ((product >> 7) * 0x11d) ^ (((b >> bit) & 1) * a);
    return product;
  };
  const divisor = [...Array(length - 1).fill(0), 1];
  for (let i = 0, root = 1; i < length; i++, root = times(root, 2))
    for (let j = 0; j < length; j++) divisor[j] = times(divisor[j], root) ^ (divisor[j + 1] ?? 0);
  const rest: number[] = Array(length).fill(0);
  for (const byte of block) {
    const factor = byte ^ rest.shift()!;
    rest.push(0);
    divisor.forEach((one, i) => (rest[i] ^= times(one, factor)));
  }
  return rest;
}

const MASKS: ((x: number, y: number) => number)[] = [
  (x, y) => (x + y) % 2,
  (_, y) => y % 2,
  (x) => x % 3,
  (x, y) => (x + y) % 3,
  (x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2,
  (x, y) => ((x * y) % 2) + ((x * y) % 3),
  (x, y) => (((x * y) % 2) + ((x * y) % 3)) % 2,
  (x, y) => (((x + y) % 2) + ((x * y) % 3)) % 2,
];

/** How hard a code is to read: the fewer points the better (section 7.8.3). */
function penalty(dark: boolean[][]): number {
  const size = dark.length;
  let points = 0,
    count = 0;
  for (const lines of [dark, dark.map((_, x) => dark.map((row) => row[x]))]) {
    for (const line of lines) {
      const text = line.map(Number).join("");
      for (const run of text.match(/0{5,}|1{5,}/g) ?? []) points += run.length - 2;
      for (let i = 0; i + 11 <= size; i++)
        if (["10111010000", "00001011101"].includes(text.slice(i, i + 11))) points += 40; // looks like a corner
    }
  }
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const one = dark[y][x];
      count += Number(one);
      if (y && x && one === dark[y - 1][x] && one === dark[y][x - 1] && one === dark[y - 1][x - 1]) points += 3;
    }
  }
  return points + 10 * Math.floor(Math.abs((count * 20) / (size * size) - 10));
}

/** The code of a text: rows of squares, true for dark ones, without the light margin of 4 that a code needs. */
export function qrSquares(text: string): boolean[][] {
  const data = [...new TextEncoder().encode(text)];

  // the smallest version that holds the text: 4 bits for "bytes follow", 8 or 16 for their number, and the bytes
  let version = 0,
    size = 0,
    total = 0,
    room = 0;
  do {
    if (++version > SPARE.length) throw new RangeError("too long for a QR code");
    size = 17 + 4 * version;
    const centres = Math.floor(version / 7) + 2; // alignment patterns in a row
    const fixed = version > 1 ? 25 * (centres ** 2 - 3) - 10 * (centres - 2) : 0;
    total = (size ** 2 - 3 * 64 - 2 * 15 - 1 - 2 * (size - 16) - fixed - (version > 6 ? 36 : 0)) >> 3;
    room = total - SPARE[version - 1] * BLOCKS[version - 1];
  } while (data.length + (version > 9 ? 3 : 2) > room);
  const wide = version > 9;
  const bits = [
    4,
    ...(wide ? [data.length >> 12, (data.length >> 8) & 15] : []),
    (data.length >> 4) & 15,
    data.length & 15,
  ]
    .concat(
      data.flatMap((byte) => [byte >> 4, byte & 15]),
      0,
    ) // in halves of bytes, with the 4 bits that end it
    .slice(0, room * 2);
  const bytes = Array.from({ length: bits.length >> 1 }, (_, i) => (bits[2 * i] << 4) | bits[2 * i + 1]);
  while (bytes.length < room) bytes.push(bytes.length % 2 === (bits.length >> 1) % 2 ? 0xec : 0x11);

  // in blocks, each with its error correction, and then a byte of every block in turn; the last blocks are longer by one
  const blocks = BLOCKS[version - 1],
    short = Math.floor(room / blocks);
  const parts: number[][] = [];
  for (let i = 0, at = 0; i < blocks; i++) {
    const length = short + Number(i >= blocks - (room % blocks));
    parts.push(bytes.slice(at, (at += length)));
  }
  const spares = parts.map((part) => correction(part, SPARE[version - 1]));
  const stream = [parts, spares].flatMap((set) =>
    Array.from({ length: Math.max(...set.map((one) => one.length)) }, (_, i) =>
      set.filter((one) => i < one.length).map((one) => one[i]),
    ).flat(),
  );

  // the patterns that every code of this size has; undefined marks the places for the text
  const squares: (boolean | undefined)[][] = Array.from({ length: size }, () => Array(size).fill(undefined));
  const put = (x: number, y: number, dark: boolean) => {
    if (x >= 0 && y >= 0 && x < size && y < size) squares[y][x] = dark;
  };
  const rings = (x: number, y: number, radius: number, light: number[]) => {
    for (let dy = -radius; dy <= radius; dy++)
      for (let dx = -radius; dx <= radius; dx++)
        put(x + dx, y + dy, !light.includes(Math.max(Math.abs(dx), Math.abs(dy))));
  };
  for (let i = 0; i < size; i++)
    for (const [x, y] of [
      [6, i],
      [i, 6],
    ])
      put(x, y, i % 2 === 0);
  for (const [x, y] of [
    [3, 3],
    [size - 4, 3],
    [3, size - 4],
  ])
    rings(x, y, 4, [2, 4]);
  if (version > 1) {
    const middle = (size - 1) / 2;
    const places = version > 6 ? [6, middle, size - 7] : [6, size - 7];
    for (const x of places)
      for (const y of places) if (squares[y][x] === undefined || (x === middle) !== (y === middle)) rings(x, y, 2, [1]);
  }
  if (version > 6) {
    let rest = version;
    for (let i = 0; i < 12; i++) rest = (rest << 1) ^ ((rest >> 11) * 0x1f25);
    for (let i = 0; i < 18; i++) {
      const dark = ((((version << 12) | rest) >> i) & 1) === 1,
        [a, b] = [size - 11 + (i % 3), Math.floor(i / 3)];
      put(a, b, dark);
      put(b, a, dark);
    }
  }
  const format = (mask: number) => {
    let rest = mask; // error correction M is 00
    for (let i = 0; i < 10; i++) rest = (rest << 1) ^ ((rest >> 9) * 0x537);
    const code = ((mask << 10) | rest) ^ 0x5412;
    for (let i = 0; i < 15; i++) {
      const dark = ((code >> i) & 1) === 1;
      put(8, i < 6 ? i : i < 8 ? i + 1 : size - 15 + i, dark);
      put(i < 8 ? size - 1 - i : i < 9 ? 7 : 14 - i, 8, dark);
    }
    put(8, size - 8, true);
  };
  format(0); // takes its places

  // the text, in columns of two from the right, up and down in turn
  const places: [number, number][] = [];
  for (let right = size - 1, up = true; right > 0; right -= 2, up = !up) {
    if (right === 6) right = 5;
    for (let i = 0; i < size; i++)
      for (const x of [right, right - 1]) {
        const y = up ? size - 1 - i : i;
        if (squares[y][x] === undefined) places.push([x, y]);
      }
  }
  const variants = MASKS.map((mask, number) => {
    format(number);
    places.forEach(([x, y], i) => {
      const dark = ((stream[i >> 3] ?? 0) >> (7 - (i % 8))) & 1;
      squares[y][x] = (dark === 1) !== (mask(x, y) === 0);
    });
    return squares.map((row) => row.map(Boolean));
  });
  const points = variants.map(penalty);
  return variants[points.indexOf(Math.min(...points))];
}

/** A picture of the code, drawn as one shape; there is no image file that a security header would have to allow. */
export function qrPicture(text: string, what: string): SVGSVGElement {
  const squares = qrSquares(text),
    size = squares.length + 8;
  const make = (tag: string, attributes: Record<string, string>) => {
    const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
    return element;
  };
  const shape = squares.flatMap((row, y) => row.map((dark, x) => (dark ? `M${x + 4} ${y + 4}h1v1h-1z` : ""))).join("");
  const side = String(4 * size); // whole pixels for every square
  const picture = make("svg", {
    ...{ viewBox: `0 0 ${size} ${size}`, width: side, height: side },
    ...{ role: "img", "aria-label": what, class: "qr" },
  });
  picture.append(
    make("rect", { width: String(size), height: String(size), fill: "#fff" }),
    make("path", { d: shape, fill: "#000", "shape-rendering": "crispEdges" }),
  );
  return picture as SVGSVGElement;
}
