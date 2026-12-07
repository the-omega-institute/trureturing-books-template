import assert from 'node:assert/strict';
import childProcess from 'node:child_process';
import { EventEmitter, once } from 'node:events';
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { syncBuiltinESMExports } from 'node:module';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { Readable } from 'node:stream';
import { mock } from 'node:test';

const root = mkdtempSync(path.join(tmpdir(), 'books-viz-hub-'));
try {
  process.env.TBOOK_ROOT = root;
  process.env.TBOOK_PYTHON = 'mock-hub-python';
  mkdirSync(path.join(root, 'books', 'catalogue'), { recursive: true });
  writeFileSync(path.join(root, 'books', 'catalogue', 'book.toml'), '');
  const html = '<p>目录' + '量'.repeat(360000) + '</p>';
  const output = Buffer.from(html);
  let status = 0;
  const renderer = mock.method(childProcess, 'spawn', (program, args, options) => {
    assert.equal(program, 'mock-hub-python');
    assert.equal(args[0], '-c');
    assert.equal(args[2], 'catalogue');
    assert.equal(options.cwd, root);
    const child = new EventEmitter();
    child.stdout = Readable.from([output.subarray(0, 4), output.subarray(4)]);
    child.stderr = Readable.from(status ? ['<renderer error>'] : []);
    queueMicrotask(() => child.emit('close', status, null));
    return child;
  });
  syncBuiltinESMExports();
  const { startServer } = await import('../node/viz-server.mjs');
  const { server, origin } = await startServer(0);
  try {
    const url = origin + '/site/catalogue/viz/';
    const page = await fetch(url);
    assert.equal(page.status, 200);
    assert.equal(await page.text(), html);
    status = 1;
    const failed = await fetch(url);
    assert.equal(failed.status, 500);
    const body = await failed.text();
    assert.match(body, /&lt;renderer error>/);
    assert.doesNotMatch(body, /<renderer error>/);
    assert.equal(renderer.mock.callCount(), 2);
  } finally {
    const closed = once(server, 'close');
    server.closeAllConnections();
    server.close();
    await closed;
  }
} finally {
  mock.restoreAll();
  syncBuiltinESMExports();
  rmSync(root, { recursive: true, force: true });
}
