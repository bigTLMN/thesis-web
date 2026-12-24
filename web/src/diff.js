const MAX_INLINE_TOKENS = 1200;
const TOKEN_RE = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]|[A-Za-z]+(?:'[A-Za-z]+)?|\d+(?:\.\d+)?|\s+|./g;
const CHUNK_RE = /[^。！？!?；;\n]+[。！？!?；;\n]?|[。！？!?；;\n]/g;

export function tokenizeForDiff(text) {
  const source = text == null ? "" : String(text);
  return source.match(TOKEN_RE) || [];
}

function splitChunks(text) {
  const source = text == null ? "" : String(text);
  if (!source) return [];
  return source.match(CHUNK_RE) || [source];
}

function mergeOps(ops) {
  const merged = [];
  for (const op of ops) {
    if (!op.text) continue;
    const last = merged[merged.length - 1];
    if (last && last.type === op.type) {
      last.text += op.text;
    } else {
      merged.push({ type: op.type, text: op.text });
    }
  }
  return merged;
}

function lcsDiff(aTokens, bTokens) {
  const n = aTokens.length;
  const m = bTokens.length;
  const dp = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
  for (let i = n - 1; i >= 0; i -= 1) {
    for (let j = m - 1; j >= 0; j -= 1) {
      dp[i][j] = aTokens[i] === bTokens[j]
        ? dp[i + 1][j + 1] + 1
        : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const ops = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (aTokens[i] === bTokens[j]) {
      ops.push({ type: "equal", text: aTokens[i] });
      i += 1;
      j += 1;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      ops.push({ type: "del", text: aTokens[i] });
      i += 1;
    } else {
      ops.push({ type: "ins", text: bTokens[j] });
      j += 1;
    }
  }
  while (i < n) {
    ops.push({ type: "del", text: aTokens[i] });
    i += 1;
  }
  while (j < m) {
    ops.push({ type: "ins", text: bTokens[j] });
    j += 1;
  }
  return mergeOps(ops);
}

export function computeInlineDiff(originalText, revisedText) {
  const original = originalText == null ? "" : String(originalText);
  const revised = revisedText == null ? "" : String(revisedText);
  if (original === revised) {
    return original ? [{ type: "equal", text: original }] : [];
  }
  if (!original) {
    return revised ? [{ type: "ins", text: revised }] : [];
  }
  if (!revised) {
    return [{ type: "del", text: original }];
  }

  const originalTokens = tokenizeForDiff(original);
  const revisedTokens = tokenizeForDiff(revised);
  if (originalTokens.length + revisedTokens.length > MAX_INLINE_TOKENS) {
    return lcsDiff(splitChunks(original), splitChunks(revised));
  }
  return lcsDiff(originalTokens, revisedTokens);
}

export { MAX_INLINE_TOKENS };
