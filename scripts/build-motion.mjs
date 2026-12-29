/** Produce the small, self-contained browser dependency from the locked npm release. */
import { build } from 'esbuild';
import { createHash } from 'node:crypto';
import { readFile, writeFile, mkdir } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const version = '15.0.3';
const destination = resolve(root, `web/vendor/motion-${version}.js`);
const lock = JSON.parse(await readFile(resolve(root, 'package-lock.json'), 'utf8'));
const names = ['motion', 'framer-motion', 'motion-dom', 'motion-utils'];
const sources = [];
const notices = new Set();
for (const name of names) {
  const pinned = lock.packages[`node_modules/${name}`];
  const folder = resolve(root, 'node_modules', name);
  const installed = JSON.parse(await readFile(resolve(folder, 'package.json'), 'utf8'));
  if (!pinned || pinned.version !== installed.version || installed.license !== 'MIT' ||
      !pinned.integrity || !pinned.resolved?.startsWith('https://registry.npmjs.org/')) {
    throw new Error(`The installed ${name} must match the MIT-licensed lock file.`);
  }
  if (name === 'motion' && installed.version !== version) throw new Error('Motion version mismatch.');
  const notice = (await readFile(resolve(folder, 'LICENSE.md'), 'utf8')).trim();
  notices.add(notice);
  sources.push({ name, version: pinned.version, integrity: pinned.integrity, url: pinned.resolved, license: installed.license });
}
const banner = '/*! Motion — https://motion.dev — pinned browser spring and stagger generators.\n' +
  [...notices].join('\n\n') + '\n*/';
const result = await build({
  stdin: { contents: "export { spring, stagger } from 'motion';", sourcefile: 'motion-entry.mjs', resolveDir: root },
  absWorkingDir: root,
  bundle: true,
  platform: 'browser',
  format: 'esm',
  target: 'es2022',
  minify: true,
  write: false,
  metafile: true,
  sourcemap: false,
  legalComments: 'eof',
  define: { 'process.env.NODE_ENV': '"production"' },
  banner: { js: banner }
});
const content = result.outputFiles[0].contents;
const contributors = new Set();
for (const output of Object.values(result.metafile.outputs)) {
  for (const [file, info] of Object.entries(output.inputs)) {
    if (info.bytesInOutput === 0) continue;
    const match = file.replaceAll('\\', '/').match(/(?:^|\/)node_modules\/([^/]+)\//);
    if (match) {
      if (!names.includes(match[1])) throw new Error('Unexpected bundled dependency: ' + match[1]);
      contributors.add(match[1]);
    }
  }
}
const manifest = JSON.stringify({
  name: 'Motion',
  version,
  homepage: 'https://motion.dev/',
  repository: 'https://github.com/motiondivision/motion',
  exports: ['spring', 'stagger'],
  license: 'MIT',
  packages: sources.map(source => ({ ...source, bundled: contributors.has(source.name) })),
  bytes: content.length,
  sha256: createHash('sha256').update(content).digest('hex')
}, null, 2) + '\n';
const manifestPath = destination.replace(/\.js$/, '.json');
if (process.argv.includes('--check')) {
  if (!Buffer.from(content).equals(await readFile(destination)) ||
      manifest !== (await readFile(manifestPath, 'utf8')).replaceAll('\r\n', '\n')) {
    throw new Error('Pinned browser motion asset differs from its reproducible build.');
  }
} else {
  await mkdir(dirname(destination), { recursive: true });
  await writeFile(destination, content);
  await writeFile(manifestPath, manifest);
}
console.log(`Motion ${version}: ${content.length} bytes, ${gzipSync(content).length} gzip bytes; ${[...contributors].sort().join(', ')}`);
