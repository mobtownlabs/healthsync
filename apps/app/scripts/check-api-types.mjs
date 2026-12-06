// Fails when src/api/schema.ts is stale, that is, when apps/api/openapi.json changed and
// `npm run api:types` was not run afterwards. CI runs it.
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const dir = mkdtempSync(join(tmpdir(), 'healthsync-api-'));
const fresh = join(dir, 'schema.ts');
try {
  execFileSync('npx', ['openapi-typescript', '../api/openapi.json', '-o', fresh], {
    stdio: ['ignore', 'ignore', 'inherit'],
  });
  const committed = readFileSync('src/api/schema.ts', 'utf8');
  if (readFileSync(fresh, 'utf8') !== committed) {
    console.error(
      'src/api/schema.ts is out of date with apps/api/openapi.json. Run `npm run api:types` and commit the result.',
    );
    process.exit(1);
  }
  console.log('API types are up to date.');
} finally {
  rmSync(dir, { recursive: true, force: true });
}
