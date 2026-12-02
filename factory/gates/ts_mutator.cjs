// The factory's own mutator for TypeScript and JavaScript (G7, plan 9.3), the counterpart of
// mutator.py. It parses with the target repository's own `typescript` package (resolved from the
// working directory) and mutates only nodes that start on a line the reference patch adds.
//
// stdin: [{path, source, lines}]; stdout: [{path, line, col, family, original, mutated, stub,
// source}], one whole mutated file per mutant. Families as in mutator.py: comparison flips,
// boundary shifts, boolean negation, constant swaps, return replacement, statement deletion,
// exception swaps. stub: a return replaced by `undefined` or a statement deleted inside a
// function body, never a deleted variable declaration (that removes a binding: a crash, not a
// stub).
"use strict";
const ts = require(require.resolve("typescript", { paths: [process.cwd()] }));

const K = ts.SyntaxKind;
const FLIP = {
  [K.EqualsEqualsEqualsToken]: "!==",
  [K.ExclamationEqualsEqualsToken]: "===",
  [K.EqualsEqualsToken]: "!=",
  [K.ExclamationEqualsToken]: "==",
  [K.LessThanToken]: ">=",
  [K.GreaterThanEqualsToken]: "<",
  [K.GreaterThanToken]: "<=",
  [K.LessThanEqualsToken]: ">",
};
const BOUNDARY = {
  [K.LessThanToken]: "<=",
  [K.LessThanEqualsToken]: "<",
  [K.GreaterThanToken]: ">=",
  [K.GreaterThanEqualsToken]: ">",
};
const BOOL = { [K.AmpersandAmpersandToken]: "||", [K.BarBarToken]: "&&" };

function insideFunction(node) {
  for (let p = node.parent; p; p = p.parent) if (ts.isFunctionLike(p)) return true;
  return false;
}

function insideType(node) {
  for (let p = node.parent; p; p = p.parent) if (ts.isTypeNode(p)) return true;
  return false;
}

function mutate({ path, source, lines }) {
  const sf = ts.createSourceFile(path, source, ts.ScriptTarget.Latest, true);
  const added = new Set(lines);
  const out = [];
  const lineOf = (pos) => sf.getLineAndCharacterOfPosition(pos).line + 1;

  function add(node, family, start, end, text, stub = false) {
    const original = source.slice(start, end);
    if (original === text) return;
    const where = sf.getLineAndCharacterOfPosition(node.getStart(sf));
    out.push({
      path,
      line: where.line + 1,
      col: where.character,
      family,
      original,
      mutated: text,
      stub,
      source: source.slice(0, start) + text + source.slice(end),
    });
  }

  function visit(node) {
    if (added.has(lineOf(node.getStart(sf))) && !insideType(node)) {
      const start = node.getStart(sf);
      if (ts.isBinaryExpression(node)) {
        const op = node.operatorToken;
        const [s, e] = [op.getStart(sf), op.end];
        if (FLIP[op.kind]) add(node, "comparison_flip", s, e, FLIP[op.kind]);
        if (BOUNDARY[op.kind]) add(node, "boundary_shift", s, e, BOUNDARY[op.kind]);
        if (BOOL[op.kind]) add(node, "boolean_negation", s, e, BOOL[op.kind]);
      }
      if (ts.isPrefixUnaryExpression(node) && node.operator === K.ExclamationToken) {
        add(node, "boolean_negation", start, node.end, node.operand.getText(sf));
      }
      if (
        ts.isIfStatement(node) ||
        ts.isWhileStatement(node) ||
        ts.isDoStatement(node) ||
        ts.isConditionalExpression(node)
      ) {
        const c = ts.isConditionalExpression(node) ? node.condition : node.expression;
        add(node, "boolean_negation", c.getStart(sf), c.end, `!(${c.getText(sf)})`);
      }
      if (node.kind === K.TrueKeyword) add(node, "constant_swap", start, node.end, "false");
      if (node.kind === K.FalseKeyword) add(node, "constant_swap", start, node.end, "true");
      if (ts.isNumericLiteral(node)) {
        add(node, "constant_swap", start, node.end, String(Number(node.text) + 1));
      }
      if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
        if (!ts.isImportDeclaration(node.parent) && !ts.isExportDeclaration(node.parent)) {
          add(node, "constant_swap", start, node.end, node.text ? '""' : '"x"');
        }
      }
      if (ts.isReturnStatement(node) && node.expression) {
        add(node, "return_replacement", start, node.end, "return undefined;", insideFunction(node));
      }
      if (
        ts.isExpressionStatement(node) ||
        ts.isReturnStatement(node) ||
        ts.isThrowStatement(node) ||
        ts.isVariableStatement(node)
      ) {
        const stub = insideFunction(node) && !ts.isVariableStatement(node);
        add(node, "statement_deletion", start, node.end, ";", stub);
      }
      if (ts.isThrowStatement(node) && ts.isNewExpression(node.expression)) {
        const callee = node.expression.expression;
        if (callee.getText(sf) !== "Error") {
          add(node, "exception_swap", callee.getStart(sf), callee.end, "Error");
        }
      }
    }
    ts.forEachChild(node, visit);
  }
  visit(sf);
  return out;
}

const input = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(input.flatMap(mutate)));
