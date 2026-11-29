/**
 * Shrinks the screenshots in docs/images in place: 8-bit palette PNG (libimagequant through
 * sharp), maximum zlib effort. UI screenshots have few colours, so text stays sharp.
 *
 *   node scripts/optimise-images.mjs [folder]
 */
import { readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import sharp from 'sharp';

const folder = resolve(import.meta.dirname, '..', process.argv[2] ?? '../docs/images');
let before = 0;
let after = 0;
for (const name of readdirSync(folder).filter((n) => n.endsWith('.png')).sort()) {
  const path = join(folder, name);
  const input = readFileSync(path);
  const output = await sharp(input)
    .png({ palette: true, quality: 90, effort: 10, compressionLevel: 9, colours: 256, dither: 0.6 })
    .toBuffer();
  const smaller = output.length < input.length;
  if (smaller) writeFileSync(path, output);
  before += input.length;
  after += smaller ? output.length : input.length;
  console.log(`${name.padEnd(52)} ${(input.length / 1024).toFixed(0).padStart(5)} KB -> ${((smaller ? output.length : input.length) / 1024).toFixed(0).padStart(5)} KB`);
}
const total = readdirSync(folder).reduce((sum, n) => sum + statSync(join(folder, n)).size, 0);
console.log(`total ${(before / 1048576).toFixed(2)} MB -> ${(after / 1048576).toFixed(2)} MB (folder: ${(total / 1048576).toFixed(2)} MB)`);
