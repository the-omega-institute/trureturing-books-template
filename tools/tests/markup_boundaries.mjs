import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { codeLines, fontSample } from '../node/slides-lib.mjs';

for (const row of readFileSync(0, 'utf8').trimEnd().split('\n')) {
  const [opener, line, closed] = row.split('\t');
  const text = [opener + ' example', line, '# After', '', '~~~', 'code', '~~~'].join('\n');
  assert.equal(codeLines(text)[4], closed === 'true', JSON.stringify([opener, line]));
}

// The protocol mock provides DOM text and a deliberately different HTML serialization.
async function checkSample(text, expected, failure) {
  const calls = [];
  const cdp = {
    async send(method, args) {
      calls.push(method);
      if (method === 'DOM.resolveNode') {
        assert.equal(args.nodeId, 19);
        return { object: { objectId: 'selected-element' } };
      }
      assert.equal(args.objectId, 'selected-element');
      if (method === 'Runtime.callFunctionOn') {
        assert.equal(args.returnByValue, true);
        if (failure) throw new Error('disconnected');
        const read = runInNewContext('(' + args.functionDeclaration + ')');
        return { result: { value: read.call({ textContent: text, outerHTML: '<p>different</p>' }) } };
      }
      assert.equal(method, 'Runtime.releaseObject');
      return {};
    },
  };
  if (failure) await assert.rejects(fontSample(cdp, 19), /disconnected/);
  else assert.equal(await fontSample(cdp, 19), expected);
  assert.deepEqual(calls, ['DOM.resolveNode', 'Runtime.callFunctionOn', 'Runtime.releaseObject']);
}

for (const pair of process.argv.slice(2)) {
  const [input, length] = pair.split(':').map(Number);
  const text = '<&>x'.repeat(Math.ceil(input / 4)).slice(0, input);
  await checkSample(' \t' + text + '\n ', text.slice(0, length), false);
}
await checkSample('x', '', true);
