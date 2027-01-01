import { describe, expect, it } from 'vitest';
import { ruleSites } from '../../scripts/rule-sites.mjs';
import ts from 'typescript';

const tsParseDiagnostics = (source: string, filename: string) =>
  ts.createSourceFile(filename, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS).parseDiagnostics;


describe('ruleSites', () => {
  it('finds guard exits and all supported expression and statement mutations', () => {
    const source = [
      'if (ready) return;',
      'const choose = a ? b : c;',
      'const equal = a === b;',
      'const both = a && b;',
      'const fallback = a ?? b;',
      'throw new Error("bad");',
      'const sum = a + b;',
    ].join('\n');
    const sites = ruleSites(source, [1, 2, 3, 4, 5, 6, 7]);
    expect(sites.map(({ kind }) => kind)).toEqual([
      'guard_false', 'condition_flip', 'condition_flip', 'comparison', 'logical_swap', 'logical_drop',
      'nullish_left', 'throw_removed', 'arithmetic_swap',
    ]);
  });

  it('only mutates guards whose bodies exit and skips type and import mutations', () => {
    expect(ruleSites('if (ready) { return; }\nif (ready) act();', [1, 2]).map((site) => site.kind)).toEqual(['guard_false', 'condition_flip', 'condition_flip']);
    const source = 'import { x } from "x";\ntype T = A | B;\nconst value = left || right;';
    expect(ruleSites(source, [1, 2])).toEqual([]);
    expect(ruleSites(source, [3]).map((site) => site.kind)).toEqual(['logical_swap', 'logical_drop']);
  });

  it('uses UTF-16 offsets with CRLF, non-ASCII and astral characters', () => {
    const source = 'const title = "é😀";\r\nif (ok) return;';
    const [site] = ruleSites(source, [2]);
    expect(source.slice(site.start, site.end)).toBe('ok');
    expect(site.start).toBe(source.indexOf('ok)', source.indexOf('if')));
    expect(site.text).toBe('false');
  });


  it('parses TypeScript syntax in .ts mode and retains syntactically valid bare throw removals', () => {
    const generic = 'const identity = <T>(value: T) => value;';
    expect(ruleSites(generic, [1], 'fixture.ts')).toEqual([]);
    const source = 'if (ready) throw new Error("bad"); else recover();';
    const site = ruleSites(source, [1], 'fixture.ts').find((candidate) => candidate.kind === 'throw_removed')!;
    expect(site).toMatchObject({ kind: 'throw_removed', text: ';' });
    const mutated = source.slice(0, site.start) + site.text + source.slice(site.end);
    const parsed = tsParseDiagnostics(mutated, 'fixture.ts');
    expect(parsed).toEqual([]);
  });

  it('associates multiline operators with the changed operator line', () => {
    const sites = ruleSites('const valid = left\n  && right;', [2], 'fixture.ts');
    expect(sites.map((site) => [site.line, site.kind])).toEqual([[2, 'logical_swap'], [2, 'logical_drop']]);
  });

  it('classifies parse failures', () => {
    expect(() => ruleSites('const = ;', [1])).toThrowError(expect.objectContaining({ code: 'PARSE_ERROR' }));
  });

  it('runs on a source path containing spaces', async () => {
    const { mkdtemp, writeFile, rm } = await import('node:fs/promises');
    const { tmpdir } = await import('node:os');
    const { join, resolve } = await import('node:path');
    const { spawnSync } = await import('node:child_process');
    const dir = await mkdtemp(join(tmpdir(), 'rule sites '));
    const file = join(dir, 'source file.ts');
    try {
      await writeFile(file, 'if (ready) return;');
      const result = spawnSync(process.execPath, [
        resolve(process.cwd(), 'scripts/rule-sites.mjs'),
        file,
        '[1]',
      ], { encoding: 'utf8' });
      expect(result.status, result.stderr).toBe(0);
      expect(JSON.parse(result.stdout)[0]).toMatchObject({ line: 1, kind: 'guard_false', text: 'false' });
    } finally {
      await rm(dir, { recursive: true, force: true });
    }
  });
});
