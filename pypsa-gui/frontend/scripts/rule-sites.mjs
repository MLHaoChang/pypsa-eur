import ts from 'typescript';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

const comparison = new Map([
  [ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken],
  [ts.SyntaxKind.ExclamationEqualsEqualsToken, ts.SyntaxKind.EqualsEqualsEqualsToken],
  [ts.SyntaxKind.EqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken],
  [ts.SyntaxKind.ExclamationEqualsToken, ts.SyntaxKind.EqualsEqualsToken],
  [ts.SyntaxKind.LessThanToken, ts.SyntaxKind.GreaterThanEqualsToken],
  [ts.SyntaxKind.LessThanEqualsToken, ts.SyntaxKind.GreaterThanToken],
  [ts.SyntaxKind.GreaterThanToken, ts.SyntaxKind.LessThanEqualsToken],
  [ts.SyntaxKind.GreaterThanEqualsToken, ts.SyntaxKind.LessThanToken],
]);
const arithmetic = new Map([
  [ts.SyntaxKind.PlusToken, ts.SyntaxKind.MinusToken],
  [ts.SyntaxKind.MinusToken, ts.SyntaxKind.PlusToken],
  [ts.SyntaxKind.AsteriskToken, ts.SyntaxKind.SlashToken],
  [ts.SyntaxKind.SlashToken, ts.SyntaxKind.AsteriskToken],
]);
const tokenText = (kind) => ts.tokenToString(kind);

function exits(statement) {
  if (ts.isReturnStatement(statement) || ts.isThrowStatement(statement) ||
      ts.isBreakStatement(statement) || ts.isContinueStatement(statement)) return true;
  return ts.isBlock(statement) && statement.statements.length > 0 &&
    statement.statements.every(exits);
}

function inTypeOrImport(node) {
  for (let current = node; current; current = current.parent) {
    if (ts.isTypeNode(current) || ts.isImportDeclaration(current) || ts.isImportClause(current) ||
        ts.isImportSpecifier(current) || ts.isImportEqualsDeclaration(current) ||
        ts.isExportDeclaration(current) || ts.isExportSpecifier(current)) return true;
  }
  return false;
}

/** Return syntax-aware mutation sites for selected one-based source lines. */
export function ruleSites(source, changedLines, filename = 'rule-sites.ts') {
  const file = ts.createSourceFile(filename, source, ts.ScriptTarget.Latest, true, ts.getScriptKindFromFileName(filename));
  if (file.parseDiagnostics.length) {
    const diagnostic = file.parseDiagnostics[0];
    const error = new Error(ts.flattenDiagnosticMessageText(diagnostic.messageText, '\n'));
    error.code = 'PARSE_ERROR';
    error.offset = diagnostic.start ?? 0;
    throw error;
  }
  const wanted = new Set(changedLines);
  const sites = [];
  const add = (node, kind, text, spanNode = node, lineOverride) => {
    if (inTypeOrImport(node)) return;
    const start = spanNode.getStart(file);
    const end = spanNode.getEnd();
    const line = lineOverride ?? file.getLineAndCharacterOfPosition(start).line + 1;
    if (wanted.has(line)) sites.push({ line, kind, start, end, text });
  };
  const visit = (node) => {
    if (ts.isIfStatement(node)) {
      if (exits(node.thenStatement)) {
        const condition = node.expression;
        add(condition, 'guard_false', 'false');
      }
      add(node.expression, 'condition_flip', `!(${node.expression.getText(file)})`);
    }
    if (ts.isConditionalExpression(node)) {
      add(node, 'condition_flip', `!(${node.condition.getText(file)})${source.slice(node.condition.end, node.getEnd())}`);
    }
    if (ts.isBinaryExpression(node)) {
      const op = node.operatorToken.kind;
      if (comparison.has(op)) {
        const start = node.operatorToken.getStart(file);
        const end = node.operatorToken.getEnd();
        const tokenLine = file.getLineAndCharacterOfPosition(node.operatorToken.getStart(file)).line + 1;
        const expressionLine = file.getLineAndCharacterOfPosition(node.getStart(file)).line + 1;
        const line = wanted.has(tokenLine) ? tokenLine : expressionLine;
        if (wanted.has(line) && !inTypeOrImport(node)) sites.push({
          line, kind: 'comparison', start, end, text: tokenText(comparison.get(op)),
        });
      }
      if (op === ts.SyntaxKind.AmpersandAmpersandToken || op === ts.SyntaxKind.BarBarToken) {
        const tokenLine = file.getLineAndCharacterOfPosition(node.operatorToken.getStart(file)).line + 1;
        const expressionLine = file.getLineAndCharacterOfPosition(node.getStart(file)).line + 1;
        const siteLine = wanted.has(tokenLine) ? tokenLine : expressionLine;
        add(node, 'logical_swap', `${source.slice(node.getStart(file), node.operatorToken.getStart(file))}${op === ts.SyntaxKind.AmpersandAmpersandToken ? '||' : '&&'}${source.slice(node.operatorToken.end, node.getEnd())}`, node, siteLine);
        add(node, 'logical_drop', node.left.getText(file), node, siteLine);
      }
      if (op === ts.SyntaxKind.QuestionQuestionToken) {
        const tokenLine = file.getLineAndCharacterOfPosition(node.operatorToken.getStart(file)).line + 1;
        const expressionLine = file.getLineAndCharacterOfPosition(node.getStart(file)).line + 1;
        const siteLine = wanted.has(tokenLine) ? tokenLine : expressionLine;
        add(node, 'nullish_left', node.left.getText(file), node, siteLine);
      }
      if (arithmetic.has(op)) {
        const start = node.operatorToken.getStart(file);
        const end = node.operatorToken.getEnd();
        const tokenLine = file.getLineAndCharacterOfPosition(node.operatorToken.getStart(file)).line + 1;
        const expressionLine = file.getLineAndCharacterOfPosition(node.getStart(file)).line + 1;
        const line = wanted.has(tokenLine) ? tokenLine : expressionLine;
        if (wanted.has(line) && !inTypeOrImport(node)) sites.push({
          line, kind: 'arithmetic_swap', start, end, text: tokenText(arithmetic.get(op)),
        });
      }
    }
    if (ts.isThrowStatement(node)) add(node, 'throw_removed', ';', node);
    ts.forEachChild(node, visit);
  };
  visit(file);
  return sites.sort((a, b) => a.line - b.line || a.start - b.start);
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  try {
    if (process.argv.length !== 4) throw new Error('usage: rule-sites.mjs <source-file-path> <JSON array of changed one-based line numbers>');
    const sourcePath = process.argv[2];
    const lines = JSON.parse(process.argv[3]);
    if (!Array.isArray(lines) || lines.some((line) => !Number.isInteger(line) || line < 1)) {
      throw new Error('changed lines must be a JSON array of positive one-based integers');
    }
    const source = await readFile(sourcePath, 'utf8');
    process.stdout.write(`${JSON.stringify(ruleSites(source, lines, sourcePath))}\n`);
  } catch (error) {
    process.stderr.write(`${error.code === 'PARSE_ERROR' ? 'PARSE_ERROR: ' : ''}${error.message}\n`);
    process.exitCode = error.code === 'PARSE_ERROR' ? 2 : 1;
  }
}
